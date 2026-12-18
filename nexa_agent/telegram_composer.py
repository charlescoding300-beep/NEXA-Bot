import asyncio
import mimetypes
import os
import re
import sqlite3
import time
from pathlib import Path


class NexaComposer:
    PAGE_SIZE = 8

    def __init__(self, *, core, http, call, show, toast, Card, btn, mine, is_admin, root, token):
        self.core = core
        self.http = http
        self.call = call
        self.show = show
        self.toast = toast
        self.Card = Card
        self.btn = btn
        self.mine = mine
        self.is_admin = is_admin
        self.root = Path(root)
        self.token = token
        self.api = os.getenv("TELEGRAM_API", "https://api.telegram.org").rstrip("/")
        self.upload_dir = self.root / "data" / "nexa_uploads"
        self.pending = {}

    def _connected(self):
        return [
            str(number)
            for number, sess in sorted(self.core.sess.items())
            if str(getattr(sess, "state", "")).lower() == "connected"
        ]

    def _approved(self):
        db = self.root / "nexa_agent" / "data" / "agent.db"
        if not db.exists():
            return []
        try:
            with sqlite3.connect(str(db)) as conn:
                rows = conn.execute(
                    "SELECT number FROM approved_recipients WHERE approved = 1 ORDER BY number"
                ).fetchall()
            return list(dict.fromkeys(re.sub(r"\D", "", str(row[0])) for row in rows if row[0]))
        except (sqlite3.Error, OSError):
            return []

    def _add_approved(self, number):
        db = self.root / "nexa_agent" / "data" / "agent.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS approved_recipients "
                "(number TEXT PRIMARY KEY, approved INTEGER NOT NULL DEFAULT 1)"
            )
            conn.execute(
                "INSERT INTO approved_recipients(number, approved) VALUES(?, 1) "
                "ON CONFLICT(number) DO UPDATE SET approved = 1",
                (number,),
            )
            conn.commit()

    def _new_state(self, uid, mode, accounts):
        self.pending[str(uid)] = {
            "mode": mode,
            "accounts": list(dict.fromkeys(str(x) for x in accounts)),
            "destination": None,
            "step": "destination",
            "items": [],
            "selected": set(),
            "page": 0,
            "parts": [],
            "content": None,
            "created": time.time(),
        }
        return self.pending[str(uid)]

    async def dashboard_action(self, action, chat, uid, mid):
        uid = str(uid)

        if action == "accounts":
            accounts = self._connected()
            if not accounts:
                return await self.show(
                    chat,
                    self.Card("All Accounts", "No connected WhatsApp accounts are available.", icon="⚠️"),
                    None,
                    mid,
                )
            self._new_state(uid, "all", accounts)
            return await self._destination_menu(chat, uid, mid)

        connected = set(self._connected())
        numbers = [str(n) for n in self.mine(uid) if str(n) in connected]
        numbers = list(dict.fromkeys(numbers))

        if not numbers:
            return await self.show(
                chat,
                self.Card("Personal", "No connected WhatsApp accounts are linked to your Telegram profile.", icon="⚠️"),
                None,
                mid,
            )

        state = self._new_state(uid, "choose_personal", [])
        state["items"] = [{"label": f"+{n}", "number": n} for n in numbers]
        state["step"] = "pick_account"
        state["page"] = 0
        return await self._render_accounts(chat, uid, mid)

    async def _destination_menu(self, chat, uid, mid):
        state = self.pending.get(str(uid))
        if not state:
            return

        buttons = [
            [
                self.btn("🟢 Personal Status", "nexa:flow:dest:status"),
                self.btn("📣 GC Status / Group Post", "nexa:flow:dest:gc"),
            ],
            [
                self.btn("💬 Direct Messages", "nexa:flow:dest:dm"),
                self.btn("👥 Group Chats", "nexa:flow:dest:groups"),
            ],
            [self.btn("❌ Cancel", "nexa:flow:cancel")],
        ]

        scope = "All connected accounts" if state["mode"] == "all" else "One selected account"
        account_lines = "\n".join(f"• +{n}" for n in state["accounts"])
        desc = (
            f"Scope: {scope}\n"
            f"Connected accounts ({len(state['accounts'])}):\n"
            f"{account_lines}\n\n"
            "Choose where the content should go. Every destination requires a preview and confirmation."
        )
        return await self.show(
            chat,
            self.Card("Choose Destination", desc, icon="🤖"),
            buttons,
            mid,
        )

    async def _render_accounts(self, chat, uid, mid):
        state = self.pending[str(uid)]
        page = state["page"]
        items = state["items"]
        start = page * self.PAGE_SIZE

        buttons = [
            [self.btn(item["label"], f"nexa:flow:account:{item['number']}")]
            for item in items[start:start + self.PAGE_SIZE]
        ]

        nav = []
        if page > 0:
            nav.append(self.btn("⬅️ Previous", f"nexa:flow:accounts_page:{page - 1}"))
        if start + self.PAGE_SIZE < len(items):
            nav.append(self.btn("Next ➡️", f"nexa:flow:accounts_page:{page + 1}"))
        if nav:
            buttons.append(nav)

        buttons.append([self.btn("⬅️ Agent Home", "nexa:home")])

        card = self.Card(
            "Personal Accounts",
            f"Choose one account. {len(items)} connected accounts found. Page {page + 1}.",
            icon="👤",
        )
        return await self.show(chat, card, buttons, mid)

    async def _fetch_chats(self, accounts):
        found = []
        errors = []

        for number in accounts:
            try:
                result = await self.core.request(
                    {"type": "chat_list", "session": number},
                    timeout=30,
                )
                if not result or not result.get("ok"):
                    errors.append(number)
                    continue

                for item in result.get("data") or []:
                    jid = str(item.get("jid") or item.get("id") or "")
                    if not (
                        jid.endswith("@s.whatsapp.net")
                        or jid.endswith("@lid")
                    ):
                        continue

                    name = (
                        item.get("name")
                        or item.get("subject")
                        or item.get("pushName")
                        or jid.split("@", 1)[0]
                    )

                    found.append({
                        "label": f"{name} · +{number}",
                        "jid": jid,
                        "session": str(number),
                        "kind": "dm",
                    })
            except Exception:
                errors.append(number)

        return found, errors

    async def _fetch_groups(self, accounts):
        found = []
        errors = []

        for number in accounts:
            try:
                result = await self.core.request(
                    {"type": "group_list", "session": number},
                    timeout=30,
                )
                if not result or not result.get("ok"):
                    errors.append(number)
                    continue

                for group in result.get("data") or []:
                    jid = str(group.get("jid") or group.get("id") or "")
                    if not jid.endswith("@g.us"):
                        continue

                    subject = str(group.get("subject") or "WhatsApp group")
                    found.append({
                        "label": f"+{number} · {subject}",
                        "jid": jid,
                        "session": number,
                        "kind": "group",
                    })
            except Exception:
                errors.append(number)

        return found, errors

    async def _render_targets(self, chat, uid, mid):
        state = self.pending[str(uid)]
        items = state["items"]
        selected = state["selected"]
        page = state["page"]
        start = page * self.PAGE_SIZE

        buttons = []
        for index in range(start, min(start + self.PAGE_SIZE, len(items))):
            item = items[index]
            mark = "✅" if index in selected else "▫️"
            label = item["label"]
            if len(label) > 45:
                label = label[:42] + "…"
            buttons.append([
                self.btn(f"{mark} {label}", f"nexa:flow:toggle:{index}")
            ])

        nav = []
        if page > 0:
            nav.append(self.btn("⬅️ Previous", f"nexa:flow:targets_page:{page - 1}"))
        if start + self.PAGE_SIZE < len(items):
            nav.append(self.btn("Next ➡️", f"nexa:flow:targets_page:{page + 1}"))
        if nav:
            buttons.append(nav)

        buttons.append([
            self.btn(
                f"Continue ({len(selected)} selected)",
                "nexa:flow:targets_done",
                style="success",
            ),
            self.btn("Cancel", "nexa:flow:cancel", style="danger"),
        ])

        title = (
            "Choose Direct Message Chats"
            if state["destination"] == "dm"
            else "Choose Group Chats"
        )
        desc = (
            f"Select the intended recipients or groups. "
            f"{len(items)} available · {len(selected)} selected · Page {page + 1}."
        )
        return await self.show(
            chat,
            self.Card(title, desc, icon="🎯"),
            buttons,
            mid,
        )

    async def _ask_content(self, chat, uid, mid):
        state = self.pending[str(uid)]
        state["step"] = "content"
        state["parts"] = []
        state["content"] = None

        supported = (
            "Text, links, photos, videos, audio/voice notes, documents and WebP stickers."
        )
        if state["destination"] == "status":
            supported = (
                "Text, links, photos, videos and audio/voice notes. "
                "Documents and standalone stickers are not supported in this Status workflow."
            )

        card = self.Card(
            "Send Your Content",
            "Send the content you want Nexa to publish.\n\n"
            "For long text, send multiple Telegram messages and then tap Finish Text.\n"
            f"Supported here: {supported}",
            icon="📝",
        )
        return await self.show(
            chat,
            card,
            [
                [self.btn("✅ Finish Text", "nexa:flow:finish")],
                [self.btn("❌ Cancel", "nexa:flow:cancel")],
            ],
            mid,
        )

    async def _download_media(self, msg):
        kind = None
        file_id = None
        file_name = None
        mime = None
        ptt = False

        if msg.get("photo"):
            kind = "image"
            file_id = msg["photo"][-1]["file_id"]
            mime, file_name = "image/jpeg", "photo.jpg"

        elif msg.get("document"):
            doc = msg["document"]
            file_id = doc.get("file_id")
            file_name = doc.get("file_name") or "document"
            mime = (
                doc.get("mime_type")
                or mimetypes.guess_type(file_name)[0]
                or "application/octet-stream"
            )
            kind = "sticker" if mime == "image/webp" else "document"

        elif msg.get("video"):
            item = msg["video"]
            kind, file_id = "video", item.get("file_id")
            mime = item.get("mime_type") or "video/mp4"
            file_name = "video.mp4"

        elif msg.get("animation"):
            item = msg["animation"]
            kind, file_id = "video", item.get("file_id")
            mime = item.get("mime_type") or "video/mp4"
            file_name = "animation.mp4"

        elif msg.get("audio"):
            item = msg["audio"]
            kind, file_id = "audio", item.get("file_id")
            mime = item.get("mime_type") or "audio/mpeg"
            file_name = item.get("file_name") or "audio"

        elif msg.get("voice"):
            item = msg["voice"]
            kind, file_id = "audio", item.get("file_id")
            mime = item.get("mime_type") or "audio/ogg"
            file_name = "voice.ogg"
            ptt = True

        elif msg.get("sticker"):
            item = msg["sticker"]
            kind, file_id = "sticker", item.get("file_id")
            mime, file_name = "image/webp", "sticker.webp"

        else:
            return None

        if not file_id:
            raise RuntimeError("Telegram did not provide a file identifier.")

        info = await self.call("getFile", file_id=file_id)
        if not info.get("ok"):
            raise RuntimeError(
                info.get("description") or "Telegram could not prepare this file."
            )

        file_path = (info.get("result") or {}).get("file_path")
        if not file_path:
            raise RuntimeError("Telegram did not return a downloadable file path.")

        self.upload_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file_name).suffix or Path(file_path).suffix or ".bin"
        local = self.upload_dir / (
            f"nexa_{int(time.time() * 1000)}_{os.getpid()}{suffix}"
        )
        url = f"{self.api}/file/bot{self.token}/{file_path}"

        async with self.http.get(url) as response:
            if response.status != 200:
                raise RuntimeError(
                    f"Telegram file download failed with HTTP {response.status}."
                )
            data = await response.read()

        local.write_bytes(data)
        return {
            "kind": kind,
            "path": str(local),
            "mime": mime,
            "filename": file_name,
            "ptt": ptt,
            "caption": str(msg.get("caption") or ""),
        }

    async def handle_message(self, msg):
        frm = msg.get("from") or {}
        uid = str(frm.get("id") or "")

        if not uid or not self.is_admin(uid):
            return False
        if (msg.get("chat") or {}).get("type") != "private":
            return False

        state = self.pending.get(uid)
        if not state:
            return False

        chat = (msg.get("chat") or {}).get("id")
        text = msg.get("text")

        if state.get("step") == "add_recipient":
            number = re.sub(r"\D", "", str(text or ""))
            if not 8 <= len(number) <= 15:
                await self.show(
                    chat,
                    self.Card(
                        "Invalid Number",
                        "Send the full WhatsApp number with country code, digits only.",
                        icon="⚠️",
                    ),
                    [[self.btn("Cancel", "nexa:flow:cancel")]],
                )
                return True

            try:
                self._add_approved(number)
            except sqlite3.Error as exc:
                await self.show(
                    chat,
                    self.Card("Could Not Save Recipient", str(exc), icon="⚠️"),
                    [[self.btn("Cancel", "nexa:flow:cancel")]],
                )
                return True

            if state.get("destination") == "status":
                await self.show(
                    chat,
                    self.Card(
                        "Approved Contact Added",
                        f"+{number} was added to the Status audience.",
                        icon="✅",
                    ),
                    None,
                )
                await self._ask_content(chat, uid, None)
            else:
                state["items"], state["chat_errors"] = await self._fetch_chats(state["accounts"])
                state["selected"] = set()
                state["page"] = 0
                await self.show(
                    chat,
                    self.Card(
                        "Approved Contact Added",
                        f"+{number} was added. Select it from the recipient list.",
                        icon="✅",
                    ),
                    None,
                )
                await self._render_targets(chat, uid, None)
            return True

        if state.get("step") != "content":
            return False

        try:
            media = await self._download_media(msg)
        except Exception as exc:
            await self.show(
                chat,
                self.Card("Media Could Not Be Loaded", str(exc), icon="⚠️"),
                [[self.btn("⬅️ Cancel", "nexa:flow:cancel")]],
            )
            return True

        if media:
            if (
                state["destination"] == "status"
                and media["kind"] not in ("image", "video", "audio")
            ):
                Path(media["path"]).unlink(missing_ok=True)
                await self.show(
                    chat,
                    self.Card(
                        "Unsupported Status Content",
                        "WhatsApp Status supports text, image, video and audio in this workflow. "
                        "Documents and stickers cannot be used here.",
                        icon="⚠️",
                    ),
                    [
                        [self.btn("Try Again", "nexa:flow:retry_content")],
                        [self.btn("Cancel", "nexa:flow:cancel")],
                    ],
                )
                return True

            state["content"] = media
            state["content"]["caption"] = "\n".join(
                x for x in ("\n".join(state["parts"]), media.get("caption")) if x
            )
            preview = (
                f"Media type: {media['kind']}\n"
                f"File: {media['filename']}"
            )
            await self.show(
                chat,
                self.Card(
                    "Content Received",
                    preview + "\n\nTap Finish to preview the campaign.",
                    icon="✅",
                ),
                [
                    [self.btn("✅ Finish", "nexa:flow:finish")],
                    [self.btn("❌ Cancel", "nexa:flow:cancel")],
                ],
            )
            return True

        if text is not None and text.strip():
            state["parts"].append(text)
            await self.show(
                chat,
                self.Card(
                    "Text Added",
                    f"Text parts received: {len(state['parts'])}. "
                    "Keep sending more text or finish when ready.",
                    icon="📝",
                ),
                [
                    [self.btn("✅ Finish Text", "nexa:flow:finish")],
                    [self.btn("❌ Cancel", "nexa:flow:cancel")],
                ],
            )
            return True

        return False

    def _content_for_request(self, state):
        content = state["content"]

        if content and content.get("kind") in (
            "image", "video", "audio", "document", "sticker"
        ):
            return {
                "media_path": content["path"],
                "media_kind": content["kind"],
                "mimetype": content.get("mime"),
                "filename": content.get("filename"),
                "caption": content.get("caption") or "",
                "ptt": bool(content.get("ptt")),
            }

        return {"content": {"text": "\n".join(state["parts"])}}

    async def _preview(self, chat, uid, mid):
        state = self.pending[str(uid)]

        if not state.get("content") and not state.get("parts"):
            return await self.show(
                chat,
                self.Card("No Content", "Send content before continuing.", icon="⚠️"),
                [[self.btn("⬅️ Back", "nexa:flow:retry_content")]],
            )

        state["step"] = "confirm"

        if state["destination"] == "status":
            count = len(state["accounts"])
            target_text = f"Approved Status audience: {len(self._approved())} contacts"
        else:
            selected = [
                state["items"][i]
                for i in sorted(state["selected"])
                if i < len(state["items"])
            ]
            count = len(selected)
            target_text = (
                f"All participating groups: {len(selected)}"
                if state["destination"] == "gc_status"
                else f"Selected targets: {len(selected)}"
            )

        media = state.get("content") or {}
        is_media = media.get("kind") in (
            "image", "video", "audio", "document", "sticker"
        )

        summary = (
            f"Content: {media['kind']} file"
            if is_media
            else "Content: text / link"
        )
        summary += "\n"

        if not is_media:
            combined = "\n".join(state["parts"])
            summary += combined[:240] + ("…" if len(combined) > 240 else "")
        elif media.get("caption"):
            summary += media["caption"][:240]

        card = self.Card(
            "Confirm Nexa Campaign",
            f"Scope: {state['mode']}\n"
            f"Accounts: {len(state['accounts'])}\n"
            f"Destination: {state['destination']}\n"
            f"{target_text}\n"
            f"Driver submissions planned: {count}\n\n"
            f"{summary}\n\n"
            "Only confirm if these are the intended, approved destinations.",
            icon="🔎",
        )
        return await self.show(
            chat,
            card,
            [[
                self.btn("✅ Confirm and Submit", "nexa:flow:confirm", style="success"),
                self.btn("❌ Cancel", "nexa:flow:cancel", style="danger"),
            ]],
        )

    async def _send_one(self, account, jid, state, options=None):
        options = options or {}
        is_status = bool(options.get("broadcast"))

        payload = {
            "type": "status_send" if is_status else "send",
            "session": account,
            "jid": jid,
            "options": {} if is_status else options,
        }

        if is_status:
            payload["recipients"] = options.get("statusJidList") or []

        payload.update(self._content_for_request(state))

        result = await self.core.request(payload, timeout=90)
        if not result:
            raise RuntimeError("Baileys returned an empty response")
        if not result.get("ok"):
            raise RuntimeError(
                result.get("error") or "Baileys rejected the send request"
            )
        return True

    async def _confirm(self, chat, uid, mid):
        state = self.pending.get(str(uid))

        if not state or state.get("step") != "confirm":
            return await self.show(
                chat,
                self.Card(
                    "Campaign Not Ready",
                    "There is no campaign awaiting confirmation.",
                    icon="⚠️",
                ),
                None,
                mid,
            )

        approved = self._approved()

        if state["destination"] == "status" and not approved:
            return await self.show(
                chat,
                self.Card(
                    "No Status Audience",
                    "There are no approved Status contacts. Add people who have agreed to receive your updates.",
                    icon="⚠️",
                ),
                None,
                mid,
            )

        selected = [
            state["items"][i]
            for i in sorted(state["selected"])
            if 0 <= i < len(state["items"])
        ]

        if state["destination"] != "status" and not selected:
            return await self.show(
                chat,
                self.Card(
                    "No Targets Selected",
                    "Select at least one chat or group.",
                    icon="⚠️",
                ),
                None,
                mid,
            )

        sent = 0
        failed = 0
        errors = []

        async def submit(account, jid, label, options=None):
            nonlocal sent, failed

            try:
                await self._send_one(account, jid, state, options)
                sent += 1
            except Exception as exc:
                failed += 1
                errors.append(f"{label}: {str(exc)[:180]}")

            await asyncio.sleep(0.35)

        try:
            if state["destination"] == "status":
                options = {
                    "broadcast": True,
                    "statusJidList": [
                        f"{number}@s.whatsapp.net" for number in approved
                    ],
                }

                for account in state["accounts"]:
                    await submit(
                        account,
                        "status@broadcast",
                        f"Status from +{account}",
                        options,
                    )

            else:
                for target in selected:
                    account = target.get("session")
                    jid = target.get("jid")
                    label = target.get("label") or jid or "Selected target"

                    if not account or not jid:
                        failed += 1
                        errors.append(
                            f"{label}: missing linked account or chat JID"
                        )
                        continue

                    await submit(account, jid, label)

        finally:
            media = state.get("content") or {}
            if media.get("path"):
                Path(media["path"]).unlink(missing_ok=True)

            self.pending.pop(str(uid), None)

        report = (
            f"Baileys accepted: {sent}\n"
            f"Failed: {failed}\n\n"
            "Accepted means Baileys completed the send request. "
            "It does not confirm that recipients received or read the message."
        )

        if errors:
            report += "\n\nFailure details:\n"
            report += "\n".join(f"• {e}" for e in errors[:6])

            if len(errors) > 6:
                report += f"\n• And {len(errors) - 6} more errors."

        result_card = self.Card(
            "Nexa Submission Report",
            report,
            icon="📨" if failed == 0 else "⚠️",
        )

        return await self.show(
            chat,
            result_card,
            [[self.btn("⬅️ Agent Home", "nexa:home")]],
            mid,
        )

    async def handle_callback(self, cq, chat, uid, value, mid):
        uid = str(uid)
        parts = (value or "").split(":")
        action = parts[0] if parts else ""
        state = self.pending.get(uid)

        if action == "start_all":
            return await self.dashboard_action("accounts", chat, uid, mid)

        if action == "personal":
            return await self.dashboard_action("personal", chat, uid, mid)

        if action == "account":
            number = parts[1] if len(parts) > 1 else ""
            valid = [
                item["number"]
                for item in (state or {}).get("items", [])
            ]
            if not state or number not in valid:
                return await self.toast(cq["id"], "That account selection expired.", True)

            if str(getattr(self.core.sess.get(number), "state", "")).lower() != "connected":
                return await self.toast(cq["id"], "That WhatsApp account is not connected.", True)

            state["mode"] = "personal"
            state["accounts"] = [number]
            state["step"] = "destination"
            return await self._destination_menu(chat, uid, mid)

        if action == "accounts_page":
            if state:
                state["page"] = max(0, int(parts[1]))
                return await self._render_accounts(chat, uid, mid)

        if action == "dest":
            if not state:
                return await self.toast(
                    cq["id"],
                    "Start a new campaign from the Agent Home screen.",
                    True,
                )

            dest = parts[1] if len(parts) > 1 else ""
            state["selected"] = set()
            state["page"] = 0
            state["items"] = []
            state.pop("auto_targets", None)

            if dest == "status":
                state["destination"] = "status"
                if not self._approved():
                    return await self.show(
                        chat,
                        self.Card(
                            "No Approved Status Audience",
                            "Add a WhatsApp number belonging to someone who has agreed to receive your Status updates.",
                            icon="⚠️",
                        ),
                        [
                            [self.btn("➕ Add Approved Contact", "nexa:flow:add_recipient")],
                            [self.btn("⬅️ Destinations", "nexa:flow:retry_dest")],
                        ],
                        mid,
                    )
                return await self._ask_content(chat, uid, mid)

            if dest == "gc":
                state["destination"] = "gc_status"
                groups, errors = await self._fetch_groups(state["accounts"])

                if errors:
                    return await self.show(
                        chat,
                        self.Card(
                            "Group Loading Failed",
                            "Could not load groups for: "
                            + ", ".join(f"+{n}" for n in errors)
                            + ". Nothing was submitted. Check those accounts and retry.",
                            icon="⚠️",
                        ),
                        [[self.btn("⬅️ Destinations", "nexa:flow:retry_dest")]],
                        mid,
                    )

                if not groups:
                    return await self.show(
                        chat,
                        self.Card(
                            "No Groups Available",
                            "No participating WhatsApp groups were found.",
                            icon="⚠️",
                        ),
                        [[self.btn("⬅️ Destinations", "nexa:flow:retry_dest")]],
                        mid,
                    )

                state["items"] = groups
                state["selected"] = set(range(len(groups)))
                return await self._ask_content(chat, uid, mid)

            if dest == "dm":
                state["destination"] = "dm"
                state["items"], state["chat_errors"] = await self._fetch_chats(
                    state["accounts"]
                )

            elif dest == "groups":
                state["destination"] = "groups"
                state["items"], state["group_errors"] = await self._fetch_groups(
                    state["accounts"]
                )

            else:
                return await self.toast(
                    cq["id"], "Unknown destination.", True
                )

            if not state["items"]:
                if dest == "dm":
                    message = (
                        "No private chats are currently cached for the selected "
                        "accounts. Open WhatsApp and allow chat sync, then try again."
                    )
                    errors = state.get("chat_errors") or []
                else:
                    message = "No groups were found for the selected accounts."
                    errors = state.get("group_errors") or []

                if errors:
                    message += "\nCould not load accounts: " + ", ".join(
                        f"+{n}" for n in errors
                    )

                return await self.show(
                    chat,
                    self.Card("No Targets Available", message, icon="⚠️"),
                    [[self.btn("⬅️ Destinations", "nexa:flow:retry_dest")]],
                    mid,
                )

            return await self._render_targets(chat, uid, mid)

        if action == "add_recipient" and state:
            state["step"] = "add_recipient"
            return await self.show(
                chat,
                self.Card(
                    "Add Approved Contact",
                    "Enter a WhatsApp number with country code. Only add people who have agreed to receive messages or Status updates.",
                    icon="➕",
                ),
                [[self.btn("❌ Cancel", "nexa:flow:cancel")]],
                mid,
            )

        if action == "toggle" and state:
            index = int(parts[1])
            if 0 <= index < len(state["items"]):
                if index in state["selected"]:
                    state["selected"].remove(index)
                else:
                    state["selected"].add(index)
            return await self._render_targets(chat, uid, mid)

        if action == "targets_page" and state:
            state["page"] = max(0, int(parts[1]))
            return await self._render_targets(chat, uid, mid)

        if action == "targets_done" and state:
            if not state["selected"]:
                return await self.toast(
                    cq["id"], "Select at least one target first.", True
                )
            return await self._ask_content(chat, uid, mid)

        if action == "finish" and state:
            if state.get("content") is None and not state.get("parts"):
                return await self.toast(cq["id"], "Send some content first.", True)
            if state.get("content") is None:
                state["content"] = {"kind": "text"}
            return await self._preview(chat, uid, mid)

        if action == "confirm":
            return await self._confirm(chat, uid, mid)

        if action == "retry_content" and state:
            return await self._ask_content(chat, uid, mid)

        if action == "retry_dest" and state:
            return await self._destination_menu(chat, uid, mid)

        if action == "cancel":
            old = self.pending.pop(uid, None) or {}
            media = old.get("content") or {}
            if media.get("path"):
                Path(media["path"]).unlink(missing_ok=True)
            return await self.show(
                chat,
                self.Card("Campaign Cancelled", "No content was submitted.", icon="🛑"),
                [[self.btn("⬅️ Agent Home", "nexa:home")]],
                mid,
            )

        return await self.toast(cq["id"], "That Nexa action is no longer available.", True)
