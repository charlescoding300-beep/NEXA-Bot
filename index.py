import random
import asyncio
import importlib.util
import inspect
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import aiohttp
import websockets
from aiohttp import web

import config
from lib import baileysfix, monitor, net, ui
from lib.nexa_guard import NexaGuard
from lib.session import Session, digits

ROOT = Path(__file__).parent
COMMANDS_DIR = ROOT / "commands"
DRIVER_DIR = ROOT
SLOT_COUNT = 5000                      # number of slots
SLOT_CAPACITY = 10                 # places (linked numbers) in each slot
SLOTS_FILE = ROOT / "data" / "slots.json"
SMALL_CAPS = str.maketrans("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫꞯʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnopqqrstuvwyz")


def _uptime(sec):
    d, sec = divmod(int(sec), 86400)
    h, sec = divmod(sec, 3600)
    m, sec = divmod(sec, 60)
    return " ".join(p for p in (f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m", f"{sec}s") if p)


def cfg(name, default):
    v = getattr(config, name, default)
    return default if v is None else v


def load_env():
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def import_file(f):
    try:
        spec = importlib.util.spec_from_file_location(f"nexa_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:
        ui.err("Failed to load", [f.name, str(e)])


def import_dir(directory):
    for f in sorted(directory.rglob("*.py")):
        if not f.name.startswith("_"):
            mod = import_file(f)
            if mod:
                yield f, mod


ACCESS_FILE = ROOT / "data" / "access.json"


class Access:
    """Private / public mode and the sudo list of every linked number (saved)."""
    def __init__(self):
        try:
            self.data = json.loads(ACCESS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        try:
            ACCESS_FILE.parent.mkdir(parents=True, exist_ok=True)
            ACCESS_FILE.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError as e:
            ui.err("Could not save access", [str(e)])

    def set_mode(self, number, mode):
        self.data.setdefault(number, {})["mode"] = mode
        self.save()

    def is_private(self, sess):
        mode = self.data.get(sess.number, {}).get("mode") or sess.settings.get("mode")
        return mode == "private"

    def is_sudo(self, number, ids):
        ids = {i for i in ids if i}
        return any(ids & set(person) for person in self.data.get(number, {}).get("sudo", []))

    def add_sudo(self, number, ids):
        if self.is_sudo(number, ids):
            return False
        self.data.setdefault(number, {}).setdefault("sudo", []).append(sorted(ids))
        self.save()
        return True

    def del_sudo(self, number, ids):
        people = self.data.get(number, {}).get("sudo", [])
        keep = [person for person in people if not set(person) & set(ids)]
        if len(keep) == len(people):
            return False
        self.data[number]["sudo"] = keep
        self.save()
        return True

    async def person(self, ctx):
        """The replied-to person, the @tagged person, or a typed number. Returns (ids, jid)."""
        jids = ctx.targets()
        typed = "" if jids else re.sub(r"\D", "", ctx.text)
        if jids:
            jid, ids = jids[0], {digits(jids[0])}
        elif len(typed) >= 8:
            jid, ids = typed + "@s.whatsapp.net", {typed}
        else:
            return None, None
        if ctx.is_group:                                  # connect the phone number and the hidden id (lid)
            meta = await ctx.group_meta()
            for member in (meta or {}).get("participants", []):
                known = {digits(member.get(k)) for k in ("id", "lid", "phone")} - {""}
                if known & ids:
                    ids |= known
        return ids, jid


class Slots:
    """Which slot every linked number sits in. Saved, so it survives restarts."""
    def __init__(self):
        try:
            self.of = json.loads(SLOTS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.of = {}

    def counts(self):
        c = {i: 0 for i in range(1, SLOT_COUNT + 1)}
        for slot in self.of.values():
            if slot in c:
                c[slot] += 1
        return c

    def assign(self, number):
        """Fills slot 1 first, then slot 2, and so on. None means every slot is full."""
        if number in self.of:
            return self.of[number]
        slot = next((i for i, n in self.counts().items() if n < SLOT_CAPACITY), None)
        if slot:
            self.of[number] = slot
            self.save()
        return slot

    def release(self, number):
        if self.of.pop(number, None):
            self.save()

    def save(self):
        try:
            SLOTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SLOTS_FILE.write_text(json.dumps(self.of), encoding="utf-8")
        except OSError as e:
            ui.err("Could not save slots", [str(e)])

    def report(self, limit=20):
        used = [(i, n) for i, n in self.counts().items() if n]
        rows = [(f"Slot {i}", f"{n}/{SLOT_CAPACITY}") for i, n in used[:limit]]
        return rows, len(used), len(self.of), SLOT_COUNT, SLOT_CAPACITY

    def summary(self):
        return [f"Slot {i}: {n}/{SLOT_CAPACITY}" for i, n in self.counts().items()]


# ---------- the one reply design used by every command ----------
MONO = {ord(c): 0x1D670 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
STYLED = re.compile("[\U0001D400-\U0001D7FF─-╿]")     # fancy fonts or box drawings


def mono(text):
    """Capital typewriter letters. Links and @tags are left exactly as they are."""
    parts = re.split(r"(\s+)", str(text))
    return "".join(w if "://" in w or w.startswith(("@", "www.", "chat.whatsapp.com"))
                   else unicodedata.normalize("NFKC", w).upper().translate(MONO) for w in parts)


GIRL_FONT = {chr(65 + i): chr(0x1D468 + i) for i in range(26)}             # A-Z -> bold italic
GIRL_FONT.update({chr(97 + i): chr(0x1D482 + i) for i in range(26)})       # a-z -> bold italic
GIRL_FONT.update({chr(48 + i): chr(0x1D7CE + i) for i in range(10)})       # 0-9 -> bold (math bold digits)
GIRL_EMOJI = (
    "😊", "😍", "🥰", "😘", "🥹", "🥺", "🙈", "🙊",
    "😳", "☺️", "🤭", "😇", "😅", "🙃", "😋", "🥳",
    "😎", "🤩", "😏", "🫶", "🥲", "😤", "😴", "🫡",
    "😁", "😆", "🤗", "😜", "😝", "🥵", "🥶", "😢", "🫠",
    "❤️", "💛", "💚", "💙", "💜", "🩷", "🤍", "💖",
    "💗", "✨", "🎀", "🪷", "🦋", "🌷", "🌸",
)


SCRIPT_FONT = {}
SCRIPT_FONT.update({chr(65 + i): chr(0x1D4D0 + i) for i in range(26)})   # A-Z -> bold script
SCRIPT_FONT.update({chr(97 + i): chr(0x1D4EA + i) for i in range(26)})   # a-z -> bold script
SCRIPT_FONT.update({chr(48 + i): chr(0x1D7CE + i) for i in range(10)})   # 0-9 -> bold

FRAKTUR_FONT = {}
FRAKTUR_FONT.update({chr(65 + i): chr(0x1D56C + i) for i in range(26)})  # A-Z -> bold fraktur
FRAKTUR_FONT.update({chr(97 + i): chr(0x1D586 + i) for i in range(26)})  # a-z -> bold fraktur
FRAKTUR_FONT.update({chr(48 + i): chr(0x1D7CE + i) for i in range(10)})  # 0-9 -> bold

SANS_FONT = {}
SANS_FONT.update({chr(65 + i): chr(0x1D63C + i) for i in range(26)})     # A-Z -> sans bold italic
SANS_FONT.update({chr(97 + i): chr(0x1D656 + i) for i in range(26)})     # a-z -> sans bold italic
SANS_FONT.update({chr(48 + i): chr(0x1D7EC + i) for i in range(10)})     # 0-9 -> sans bold

FONT_FAMILIES = (SANS_FONT,)


def girly(text):
    font = random.choice(FONT_FAMILIES)
    return "".join(font.get(ch, ch) for ch in text)


def bold(line, lead):
    line = line.strip().strip("*").strip()
    dot = "." if line[-1:].isalpha() and "://" not in line.split()[-1] else ""
    return f"*{lead}{girly(line)}{dot}*"


PET_NAMES = ("babe", "love", "bestie", "hun", "dear", "sweetheart", "cutie", "darling",
             "baby", "my love", "love of my life", "honey", "boo boo bear", "bae")
BAD_EMOJI = ("💔", "😕", "🙈", "😔", "🥺", "😣")
OPENERS = {
    "ERROR": "oops",
    "DENIED": "nuh-uh",
    "BUSY": "hang on",
    "TIMEOUT": "that timed out",
    "FAIL": "that didn't work",
    "NOT ADMIN": "i need admin for that",
}


def design(title, lines=()):
    """One short, warm WhatsApp-bold line instead of a boxed/bulleted status card."""
    try:
        from voice import girlify
        out = girlify(title, lines)
        if out:
            return out
    except Exception:
        pass
    plain = unicodedata.normalize("NFKC", str(title)).strip()
    upper = plain.upper()
    bad_word = next((w for w in OPENERS if w in upper), None)

    head = OPENERS[bad_word] if bad_word else (plain.capitalize() if plain.isupper() else plain)
    emoji = random.choice(BAD_EMOJI if bad_word else GIRL_EMOJI)
    pet = random.choice(PET_NAMES)

    body = " — ".join(str(x).strip() for item in lines for x in str(item).split("\n") if x.strip())
    msg = f"{head}, {pet}" if not body else f"{head} {pet} — {body}"
    return f"{bold(msg, '')} {emoji}"


def auto_style(text):
    """Plain text gets the same soft style. Text that already has its own design (fancy fonts / bold) is left alone."""
    if not text or STYLED.search(text) or text.startswith("*"):
        return text
    return "\n".join(bold(x, "") if x.strip() else "" for x in text.split("\n"))


# =====================================================================================
# Ctx: what every command receives. Everything it sends is quoted automatically.
# =====================================================================================
class Ctx:
    def __init__(self, core, sess, ev, body, prefix, rest=""):
        self.core, self.sess, self.ev = core, sess, ev
        self.session = sess.number
        self.jid = ev["jid"]
        self.sender = ev.get("sender", self.jid)
        self.sender_alt = ev.get("senderAlt")
        self.msg_id = ev.get("id")
        self.from_me = bool(ev.get("fromMe"))
        self.is_group = bool(ev.get("isGroup"))
        self.prefix = prefix
        self.body = body                       # the full message text
        self.text = rest.strip()               # everything after the command (newlines kept)
        self.args = self.text.split()
        self.settings = sess.settings          # this bot's own settings
        self.http, self.net = core.http, net   # shared keep-alive HTTP + retry helpers
        self.is_owner = core.is_owner(sess, self.sender, self.sender_alt, self.from_me)
        self.is_admin = False                  # filled in for admin_only / bot_admin commands
        self.bot_admin = False
        self.mentioned = list(ev.get("mentioned") or [])    # people @tagged in the message
        self.quoted_sender = ev.get("quotedSender")          # author of the message being replied to
        self.quoted_text = ev.get("quotedText") or ""
        self.t0 = time.perf_counter()          # when this message reached the bot (for a speed reading)

    # Preserve routing metadata without inserting message decorations.
    def _out(self, payload):
        return {"session": self.session, "jid": self.jid, "quoted": self.msg_id, **payload}

    async def send(self, text, mentions=None):
        if mentions:                                   # real @tags: pass the people's ids
            return await self.core.send(self._out({"type": "send", "content": {"text": text, "mentions": list(mentions)}}))
        await self.core.send(self._out({"type": "send", "text": text}))

    async def reply(self, title, lines=(), mentions=None):
        text = design(title, lines)
        try:
            import voice
            mood = voice.LAST_MOOD
        except Exception:
            mood = None
        pic = None
        if mood:
            import random as _random
            from pathlib import Path as _P
            pics = sorted((_P(__file__).resolve().parent / "assets").glob(mood + "*.png"))
            if pics:
                pic = str(_random.choice(pics))
        if pic:
            await self.core.send(self._out({
                "type": "send",
                "media_path": pic,
                "media_kind": "image",
                "caption": text,
            }))
        else:
            await self.send(text, mentions=mentions)

    async def send_media(self, kind, url, caption=""):
        """kind: image | video | audio | document | sticker. Quoted like everything else."""
        content = {kind: {"url": url}}
        if caption:
            content["caption"] = caption
        await self.core.send(self._out({"type": "send", "content": content}))

    async def request(self, payload):
        return await self.core.request(self._out(payload))

    async def send_buttons(self, caption, buttons, image=None, footer=None):
        """A message with native WhatsApp buttons. buttons: [{"type": "url", "text": "OPEN", "url": "https://..."},
        {"type": "reply", "text": "PING", "id": ".ping"}]. image: a link or a local file path. True if WhatsApp accepted it."""
        data = {"caption": caption, "buttons": buttons}
        if footer:
            data["footer"] = footer
        if image:
            if str(image).startswith("http"):
                data["image"] = {"url": image}
            else:
                data["imagePath"] = str(image)
        try:
            res = await self.request({"type": "send", "buttons": data})
            return bool(res.get("ok"))
        except Exception:
            return False

    async def group_meta(self, fresh=False):
        return await self.core.group_meta(self.sess, self.jid, fresh)

    def targets(self):
        """Who the command is about: the @tagged people, else the author of the replied-to message."""
        out = list(dict.fromkeys(self.mentioned))
        if not out and self.quoted_sender:
            out = [self.quoted_sender]
        return out

    async def react(self, emoji):
        await self.core.send(self._out({"type": "react", "emoji": emoji}))

    async def delete_message(self, msg_id=None):
        await self.core.send(self._out({"type": "delete", "id": msg_id or self.msg_id}))

    async def action(self, method, *args):
        """Run an allowed WhatsApp group action (kick, promote, invite link...). Raises if WhatsApp refuses."""
        res = await self.core.request(self._out({"type": "action", "method": method, "args": list(args)}))
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or f"{method} failed")
        return res.get("data")


# =====================================================================================
class Core:
    def __init__(self):
        self.commands = {}
        self.guard = NexaGuard(ROOT / "data" / "nexa_guard.log")
        self.lookup = {}                # cleaned command word -> command (built once)
        self.slots = Slots()
        self.slot_capacity = SLOT_CAPACITY
        self.access = Access()
        self.passives = []
        self.sess = {}                  # number -> Session (each one fully private)
        self.ws = None
        self.fork = "none yet"
        self.forks = []                 # every Baileys fork the driver found
        self.http = None
        self.driver_proc = None
        self.started = time.time()
        self.known = set()              # numbers already counted as linked
        self.pairing = set()            # numbers waiting to be linked (to announce new joins)
        self.pair_waiters = {}
        self.notifiers = []             # gateways register here for join/leave alerts
        self.ping_n = 0
        self.req_n = 0
        self.req_waiters = {}
        self.loop_mon = monitor.LoopMonitor(cfg("LOOP_WARN_MS", 120))
        self.stop = asyncio.Event()
        self.exit_code = 0
        self._tasks = set()

    # ---------- helpers ----------
    def spawn(self, coro):
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        def done(task):
            self._tasks.discard(task)
            if not task.cancelled() and task.exception():
                ui.err("Task error", [repr(task.exception())])
        t.add_done_callback(done)
        return t

    @property
    def sessions(self):                 # number -> state text (used by gateways)
        return {n: s.state for n, s in self.sess.items()}

    def bots(self):
        return sum(1 for s in self.sess.values() if s.state == "connected")

    def get_session(self, number):
        s = self.sess.get(number)
        if not s:
            s = self.sess[number] = Session(
                number, {"prefix": config.PREFIX},
                quick=cfg("QUICK_LANE", 8), heavy=cfg("HEAVY_LANE", 2), queue_max=cfg("QUEUE_MAX", 200))
        return s

    def is_owner(self, sess, sender, alt, from_me):
        if from_me:
            return True
        ids = {digits(sender), digits(alt)} - {""}
        owners = {sess.number, *map(str, config.OWNERS), *map(str, sess.settings.get("owners", []))}
        return bool(ids & owners)

    # ---------- commands ----------
    def load_commands(self):
        self.commands.clear()
        self.passives = []
        for f, mod in import_dir(COMMANDS_DIR):
            if hasattr(mod, "passive") and inspect.iscoroutinefunction(mod.passive):
                self.passives.append(mod)
            if not hasattr(mod, "name"):
                continue
            if not inspect.iscoroutinefunction(getattr(mod, "run", None)):
                ui.warn("Command skipped", [f.name, "needs:  async def run(ctx)"])
                continue
            self.commands[mod.name] = mod
            for a in getattr(mod, "aliases", []):
                self.commands[a] = mod
        self.lookup = {self.clean(k): v for k, v in self.commands.items()}
        ui.ok("Commands loaded", ui.kv([("Commands", len({id(m) for m in self.commands.values()})),
                                        ("Passive hooks", len(self.passives))]))

    async def watch_commands(self):
        def snap():
            return {str(f): f.stat().st_mtime for f in COMMANDS_DIR.rglob("*.py")}
        last = snap()
        while True:
            await asyncio.sleep(2)
            try:
                cur = snap()
            except OSError:
                continue
            if cur != last:
                last = cur
                self.load_commands()
                ui.info("Hot reload", ["Commands reloaded after a file change"])

    def start_gateways(self):
        for gname in config.GATEWAYS:
            f = ROOT / f"{gname}.py"
            mod = import_file(f) if f.exists() else None
            if not mod or not hasattr(mod, "start") or not hasattr(mod, "enabled"):
                ui.warn("Gateway not loaded", [f"{gname}.py", "needs enabled() and async start(core)"])
            elif mod.enabled():
                self.spawn(mod.start(self))
            else:
                ui.warn("Gateway is off", [gname, "its settings are not in .env"])

    # ---------- talking to the driver ----------
    async def send(self, payload):
        if payload.get("type") in ("send", "edit"):
            payload = dict(payload)
            if payload.get("text"):
                payload["text"] = auto_style(payload["text"])
            if payload.get("content"):
                content = payload["content"] = dict(payload["content"])
                for key in ("text", "caption"):
                    if content.get(key):
                        content[key] = auto_style(content[key])
        if self.ws:
            await self.ws.send(json.dumps(payload))

    async def request(self, payload, timeout=15):
        if not self.ws:
            raise RuntimeError("driver is not connected")
        self.req_n += 1
        rid = self.req_n
        fut = asyncio.get_running_loop().create_future()
        self.req_waiters[rid] = fut
        try:
            await self.send({**payload, "req": rid})
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.req_waiters.pop(rid, None)

    async def request_pair(self, number, timeout=60, fork=None):
        if not self.ws:
            raise RuntimeError("driver is not connected yet, try again in a few seconds")
        if number in self.pair_waiters:
            raise RuntimeError("a pairing for this number is already in progress")
        new_place = number not in self.slots.of
        if not self.slots.assign(number):
            raise RuntimeError("all slots are full")
        fut = asyncio.get_running_loop().create_future()
        self.pair_waiters[number] = fut
        self.pairing.add(number)
        try:
            await self.send({"type": "pair", "number": number, "fork": fork})
            return await asyncio.wait_for(fut, timeout)
        except Exception:
            if new_place and number not in self.known:
                self.slots.release(number)          # linking failed: free the place
            raise
        finally:
            self.pair_waiters.pop(number, None)

    async def unpair(self, number):
        await self.send({"type": "unpair", "number": number})

    # ---------- group info: cached, shared in-flight fetch, never waits forever ----------
    async def group_meta(self, sess, jid, fresh=False):
        hit = sess.groups.get(jid)
        age = time.time() - hit[1] if hit else None
        ttl = cfg("GROUP_META_TTL", 60)
        if hit and age <= ttl:
            return hit[0]
        if hit and not fresh:                       # stale: answer now, refresh in background
            self._refresh_group(sess, jid)
            return hit[0]
        return await self._refresh_group(sess, jid)

    def _refresh_group(self, sess, jid):
        pending = sess.inflight.get(jid)
        if pending:
            return pending

        async def go():
            try:
                res = await self.request({"type": "group_meta", "session": sess.number, "jid": jid},
                                         timeout=cfg("GROUP_META_TIMEOUT", 8))
                if res.get("ok") and res.get("data"):
                    sess.groups[jid] = (res["data"], time.time())
                    return res["data"]
            except Exception as e:
                ui.warn("Group info", [jid, str(e)])
            return None

        fut = asyncio.ensure_future(go())
        sess.inflight[jid] = fut
        fut.add_done_callback(lambda _f: sess.inflight.pop(jid, None))
        return fut

    # ---------- THE FAST LANE ----------
    @staticmethod
    def clean(word):
        """MENU, meNu, .menu, styled fonts: all become 'menu'."""
        word = word.translate(SMALL_CAPS)
        word = unicodedata.normalize("NFKD", word)
        word = "".join(c for c in word if unicodedata.category(c) not in ("Mn", "Me", "Cf"))
        return re.sub(r"^[\W_]+|[\W_]+$", "", word.casefold())

    async def on_message(self, ev):
        sess = self.get_session(ev["session"])
        text = ev.get("text") or ""
        if os.environ.get("NEXA_DEBUG"):
            ui.info("DEBUG MESSAGE", [f"from_me={ev.get('fromMe')} group={ev.get('isGroup')}", f"text={text[:40]!r}"])
        if not text:
            for mod in self.passives:
                if getattr(mod, "wants_empty", False):
                    pctx = Ctx(self, sess, ev, text, sess.settings.get("prefix", config.PREFIX))
                    self.spawn(self.run_passive(mod, pctx))
            return
        prefix = sess.settings.get("prefix", config.PREFIX)
        body = text.lstrip()
        if body.startswith(prefix):
            body = body[len(prefix):]
            is_command_attempt = True
        elif prefix == "." or ev.get("fromMe"):
            is_command_attempt = True      # "." is the open prefix (works for everyone); the bot's own linked number is always exempt
        else:
            is_command_attempt = False     # a changed prefix must be typed by anyone else

        mod, rest = None, ""
        if is_command_attempt:
            m = re.match(r"\s*(?:[^\w\s]+\s+)?(\S+)\s*(.*)", body, re.S)
            mod = self.lookup.get(self.clean(m.group(1))) if m else None
            rest = m.group(2) if m else ""
            if m and not mod and rest:                   # "add sudo 234..." works like "addsudo 234..."
                m2 = re.match(r"(\S+)\s*(.*)", rest, re.S)
                mod = self.lookup.get(self.clean(m.group(1)) + self.clean(m2.group(1)))
                if mod:
                    rest = m2.group(2)

        if mod and sess.claim(ev.get("id")):
            ctx = Ctx(self, sess, ev, text, prefix, rest)
            if self.access.is_private(sess) and not ctx.is_owner and \
                    not self.access.is_sudo(sess.number, {digits(ctx.sender), digits(ctx.sender_alt)}):
                return                                   # private mode: only the owner and sudo users
            # dispatched immediately: nothing below can delay the command
            self.spawn(self.dispatch(sess, mod, ctx))
            return

        if self.passives:                             # passive work runs AFTER, never in front
            ctx = Ctx(self, sess, ev, text, prefix)
            for mod in self.passives:
                self.spawn(self.run_passive(mod, ctx))

    async def run_passive(self, mod, ctx):
        """Passive hooks have their own path: they can never use up the lanes that commands need."""
        try:
            await asyncio.wait_for(mod.passive(ctx), 30)
        except asyncio.TimeoutError:
            pass
        except Exception as e:
            ui.err("Passive failed", [getattr(mod, "name", "?"), repr(e)])

    async def dispatch(self, sess, mod, ctx):
        t_in = time.perf_counter()
        heavy = bool(getattr(mod, "heavy", False))
        timeout = getattr(mod, "timeout", cfg("HEAVY_TIMEOUT", 300) if heavy else cfg("COMMAND_TIMEOUT", 60))

        async def job():
            t0 = time.perf_counter()
            try:
                await mod.run(ctx)
                sent_at = ctx.ev.get("ts")
                rows = [("Bot", f"+{sess.number}"),
                        ("From", f"+{digits(ctx.sender)}" + ("  (in a group)" if ctx.is_group else ""))]
                if sent_at:
                    rows.append(("Lag", f"{max(0, time.time() - sent_at):.0f} s  (WhatsApp to bot)"))
                rows += [("Wait", f"{(t0 - t_in) * 1000:.0f} ms"),
                         ("Took", f"{(time.perf_counter() - t0) * 1000:.0f} ms")]
                ui.cmd(f"{ctx.prefix}{mod.name}", ui.kv(rows))
            except Exception as e:
                ui.err("Command failed", [f"{ctx.prefix}{mod.name}", f"Bot +{sess.number}", repr(e)])
                await ctx.reply("𝙴𝚁𝚁𝙾𝚁", [str(e)])

        async def dropped(reason):
            if reason == "queue_full":
                await ctx.reply("𝙱𝚄𝚂𝚈", ["Server is busy, try again in a moment."])
            else:
                await ctx.reply("𝚃𝙸𝙼𝙴𝙾𝚄𝚃", [f"{mod.name} took too long and was cancelled."])

        # Shared Nexa command guard: applies to dynamically loaded commands too.
        try:
            admitted, reason = self.guard.check(ctx, mod)
            if not admitted:
                await ctx.reply("RATE LIMITED", [reason])
                return
        except Exception as e:
            ui.err("Command guard failed", [f"{ctx.prefix}{mod.name}", repr(e)])
            await ctx.reply(
                "SECURITY CHECK FAILED",
                ["This command was stopped because the protection check failed."]
            )
            return

        # group info is checked BEFORE taking a lane, so waiting for it never holds up other commands
        try:
            if not await self.allowed(sess, mod, ctx):
                return
        except Exception as e:
            ui.err("Permission check failed", [f"{ctx.prefix}{mod.name}", repr(e)])
            await ctx.reply("ERROR", [str(e)])
            return
        await sess.executor.submit(job, heavy=heavy, timeout=timeout, on_drop=dropped, key=digits(ctx.sender))

    async def allowed(self, sess, mod, ctx):
        """owner_only / group_only / admin_only / bot_admin. Group info only when needed."""
        if getattr(mod, "owner_only", False) and not ctx.is_owner:
            await ctx.reply("ACCESS DENIED", ["You must be the bot owner."])
            return False
        admin_only, bot_admin = getattr(mod, "admin_only", False), getattr(mod, "bot_admin", False)
        if (getattr(mod, "group_only", False) or admin_only or bot_admin) and not ctx.is_group:
            await ctx.reply("ACCESS DENIED", ["This command is for groups only."])
            return False
        if ctx.is_group and (admin_only or bot_admin):
            meta = await self.group_meta(sess, ctx.jid)
            if not meta:
                await ctx.reply("𝙴𝚁𝚁𝙾𝚁", ["Could not verify group admins right now. Try again shortly."])
                return False
            sender_ids = {digits(ctx.sender), digits(ctx.sender_alt)} - {""}
            if ctx.from_me:
                sender_ids |= sess.me_ids
            for p in meta.get("participants", []):
                if p.get("admin") not in ("admin", "superadmin"):
                    continue
                ids = {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""}
                ctx.is_admin = ctx.is_admin or bool(ids & sender_ids)
                ctx.bot_admin = ctx.bot_admin or bool(ids & sess.me_ids)
            # the bot owner counts as admin for admin_only commands; the bot itself must really be admin
            if admin_only and not (ctx.is_admin or ctx.is_owner):
                await ctx.reply("ACCESS DENIED", ["You must be an admin."])
                return False
            if bot_admin and not ctx.bot_admin:
                await ctx.reply("BOT NOT ADMIN", ["Promote bot to continue"])
                return False
        return True

    # ---------- bot counting, health port, self-ping ----------
    def _announce_log(self, text):
        m = re.match(r"(NEW BOT LINKED|BOT REMOVED) (\d+) = (\d+) BOTS", text)
        if m:
            linked = m.group(1).startswith("NEW")
            (ui.ok if linked else ui.warn)("Bot linked" if linked else "Bot removed",
                                           ui.kv([("Number", f"+{m.group(2)}"), ("Bots online", m.group(3))]))
        elif not text.startswith("PAIRING ENDED"):         # that one was already shown by the pairing box
            ui.info("Notice", [text])

    async def announce(self, text):
        self._announce_log(text)
        for fn in self.notifiers:
            try:
                await fn(text)
            except Exception as e:
                ui.err("Notifier failed", [str(e)])

    def ram(self):
        py = monitor.rss_mb()
        node = monitor.rss_mb(self.driver_proc.pid) if self.driver_proc else 0.0
        return py, node

    def stats(self):
        py, node = self.ram()
        lines = [f"Bots: {self.bots()} connected / {len(self.sess)} total",
                 f"Places used: {len(self.slots.of)} of {SLOT_COUNT * SLOT_CAPACITY}",
                 f"Event-loop lag p99: {self.loop_mon.last['p99']}ms (max {self.loop_mon.last['max']}ms)",
                 f"RAM: python {py:.0f}MB + driver {node:.0f}MB"]
        for n, s in self.sess.items():
            lines.append(f"{n} [{s.state}] {s.executor.stats()}")
        return lines

    async def health(self, request):
        py, node = self.ram()                      # counts only, no phone numbers
        return web.json_response({"status": "ok", "bots": self.bots(), "driver": bool(self.ws),
                                  "uptime_s": int(time.time() - self.started),
                                  "loop_p99_ms": self.loop_mon.last["p99"],
                                  "ram_mb": round(py + node)})

    async def run_health(self):
        app = web.Application()
        app.router.add_get("/health", self.health)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await web.TCPSite(runner, config.HEALTH_HOST, config.HEALTH_PORT).start()
            ui.net("Health port", ui.kv([("Port", config.HEALTH_PORT), ("Page", "/health"), ("Self-ping", f"every {config.PING_MINUTES} min")]))
        except OSError as e:
            ui.warn("Health port", [f"Port {config.HEALTH_PORT} is not available", str(e)])

    async def pinger(self):
        await asyncio.sleep(10)
        url = f"http://127.0.0.1:{config.HEALTH_PORT}/health"
        while True:
            self.ping_n += 1
            try:
                async with self.http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                    data = await r.json()
                py, node = self.ram()
                ui.ping(f"Ping {self.ping_n}", ui.kv([("Bots online", data["bots"]), ("Uptime", _uptime(time.time() - self.started)),
                                                     ("RAM", f"{py + node:.0f} MB"), ("Loop lag p99", f"{self.loop_mon.last['p99']} ms"),
                                                     ("Next ping", f"in {config.PING_MINUTES} min")]))
            except Exception as e:
                ui.err(f"Ping {self.ping_n} failed", [str(e)])
            await asyncio.sleep(config.PING_MINUTES * 60)

    async def ram_guard(self):
        if not cfg("RAM_GUARD", True):
            return
        total = monitor.total_ram_mb()
        if not total:
            return
        reserve = cfg("MEM_RESERVE_MB", max(50, round(total * 0.12)))
        limit = cfg("MAX_RAM_MB", max(150, total - reserve))
        ui.sysmsg("Memory guard", ui.kv([("Host RAM", f"{total} MB"), ("Kept free", f"{reserve} MB"), ("Restart above", f"{limit} MB")]))
        while True:
            await asyncio.sleep(30)
            py, node = self.ram()
            if py + node > limit:
                ui.err("RAM too high", [f"{py + node:.0f} MB of {limit} MB", "Exiting for a clean restart"])
                self.exit_code = 1
                self.stop.set()
                return

    def health_pct(self):
        total = monitor.total_ram_mb()
        if not total:
            return 100
        reserve = cfg("MEM_RESERVE_MB", max(50, round(total * 0.12)))
        limit = cfg("MAX_RAM_MB", max(150, total - reserve))
        py, node = self.ram()
        used = py + node
        if limit <= 0:
            return 100
        return max(0, min(100, round(100 * (1 - used / limit))))

    # ---------- events from the Baileys driver ----------
    def _resolve(self, number, result=None, error=None):
        fut = self.pair_waiters.get(number)
        if fut and not fut.done():
            fut.set_exception(RuntimeError(error)) if error else fut.set_result(result)

    async def handler(self, ws):
        self.ws = ws
        try:
            await self._listen(ws)
        except websockets.ConnectionClosed:
            pass                                      # driver stopped or restarted: normal, not an error
        if self.ws is ws:
            self.ws = None
            for s in self.sess.values():              # until the driver is back nobody is really connected
                s.state = "reconnecting"

    async def _listen(self, ws):
        async for raw in ws:
            ev = json.loads(raw)
            t = ev.get("type")
            if t == "message":
                self.spawn(self.on_message(ev))
            elif t in ("sent", "res"):
                fut = self.req_waiters.get(ev["req"])
                if fut and not fut.done():
                    fut.set_result(ev)
            elif t == "group_changed":
                s = self.sess.get(ev["session"])
                if s:
                    s.groups.pop(ev["jid"], None)
            elif t == "driver_ready":
                self.fork = ev["active"]
                self.forks = list(ev["found"])
                ui.ok("Baileys engine", ui.kv([("In use", ev["active"]), ("Installed", ", ".join(ev["found"]) or "none")]))
            elif t == "pairing_code":
                ui.pair("Pairing code", ui.kv([("Number", f"+{ev['number']}"), ("Code", ev["code"])]))
                self._resolve(ev["number"], result=ev["code"])
            elif t == "pair_error":
                ui.warn("Pairing ended", [f"+{ev['number']}", ev["message"]])
                self.pairing.discard(ev["number"])
                if ev["number"] in self.pair_waiters:          # the person is still waiting for a code: tell them why
                    self._resolve(ev["number"], error=ev["message"])
                else:                                         # the code was already shown: tell them it ended
                    await self.announce(f"PAIRING ENDED {ev['number']} {ev['message']}")
            elif t == "status":
                await self.on_status(ev)
            elif t == "error":
                ui.err("Driver", [ev["message"]])
            elif t == "log":                               # the driver's own messages, printed in the same style
                ui.box(ev.get("kind", "info"), ev.get("title", "Driver"), ev.get("lines", []))


    async def on_status(self, ev):
        num, state = ev["session"], ev["state"]
        ui.box("ok" if state == "connected" else "warn" if state.startswith(("reconnecting", "logged out")) else "info",
               "Session", ui.kv([("Number", f"+{num}"), ("State", state)]))

        if state.startswith("logged out"):
            s = self.sess.pop(num, None)
            if s:
                s.settings.wipe()
            self.pairing.discard(num)
            self.slots.release(num)
            if num in self.known:
                self.known.discard(num)
                await self.announce(f"BOT REMOVED {num} = {self.bots()} BOTS")
            return
        s = self.get_session(num)
        s.state = state
        if ev.get("me"):
            s.me_ids = {digits(v) for v in ev["me"].values() if v} | {num}
        if state == "connected" and num not in self.known:
            self.known.add(num)                      # reconnects never re-announce
            slot = self.slots.assign(num)            # numbers linked earlier get a place too
            ui.info("Slot", [f"+{num} is in slot {slot}" if slot else f"+{num}: all slots are full"])
            if num in self.pairing:                  # a real new join, not a restart resume
                self.pairing.discard(num)
                await self.announce(f"NEW BOT LINKED {num} = {self.bots()} BOTS")

    # ---------- terminal (only when run in a real terminal) ----------
    async def terminal(self):
        loop = asyncio.get_running_loop()
        q = asyncio.Queue()
        def reader():                                # daemon thread: never blocks shutdown
            for line in sys.stdin:
                loop.call_soon_threadsafe(q.put_nowait, line.strip())
        threading.Thread(target=reader, daemon=True).start()
        ui.info("Terminal", ["Type a phone number to link a session", 'Type "reload" to reload the commands'])
        while True:
            line = await q.get()
            if line == "reload":
                self.load_commands()
                continue
            num = "".join(c for c in line if c.isdigit())
            if len(num) >= 8:
                try:
                    await self.request_pair(num)
                except Exception as e:
                    ui.err("Pairing failed", [str(e)])

    # ---------- driver process (restarted automatically if it ever crashes) ----------
    async def supervise_driver(self):
        loop = asyncio.get_running_loop()
        while not self.stop.is_set():
            try:
                self.driver_proc = await loop.run_in_executor(None, start_driver)
            except Exception as e:
                ui.err("Cannot start the driver", [str(e)])
                self.exit_code = 1
                self.stop.set()
                return
            while self.driver_proc.poll() is None and not self.stop.is_set():
                await asyncio.sleep(1)
            if self.stop.is_set():
                return
            ui.warn("Driver stopped", [f"Exit code {self.driver_proc.returncode}", "Restarting in 3 seconds"])
            await asyncio.sleep(3)


def start_driver():
    if not shutil.which("node"):
        raise RuntimeError("Node.js is required for the Baileys driver (Python can't run Baileys itself).")
    if not (DRIVER_DIR / "node_modules").exists():
        ui.sysmsg("First run", ["Installing the driver packages (npm install) ..."])
        subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=DRIVER_DIR, check=True)
    try:                                    # keep the Baileys 7 pairing fix in place (also after any npm install)
        for folder, what in baileysfix.apply(ROOT):
            if what != "already fixed":
                ui.ok("Pairing fix", [folder, what]) if folder != "-" else ui.warn("Pairing fix", [what])
    except RuntimeError as e:
        ui.warn("Pairing fix not applied", [str(e)])
    env = {**os.environ,
           "NEXA_CORE": f"ws://{config.CORE_HOST}:{config.CORE_PORT}",
           "NEXA_FORK": os.environ.get("NEXA_FORK") or "baileys-v7", "NEXA_SESSIONS": str(ROOT / "sessions"),
           # many sessions queue up behind libuv's default 4 threads
           "NODE_NO_WARNINGS": "1",
           "UV_THREADPOOL_SIZE": os.environ.get("UV_THREADPOOL_SIZE") or
                                 str(min(32, max(8, (os.cpu_count() or 2) * 2)))}
    return subprocess.Popen(["node", "driver.js"], cwd=DRIVER_DIR, env=env)


async def main():
    load_env()
    ui.banner(f"MULTI-SESSION WHATSAPP BOT  ·  by {config.COMPANY}", [f"Command prefix : {config.PREFIX}", "Starting up ..."])
    core = Core()
    core.load_commands()
    core.http = net.make_session()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, core.stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        async with websockets.serve(core.handler, config.CORE_HOST, config.CORE_PORT,
                                    max_size=2 ** 24, ping_interval=None, compression=None):
            for job in (core.run_health, core.pinger, core.loop_mon.run, core.ram_guard,
                        core.watch_commands, core.supervise_driver):
                core.spawn(job())
            core.start_gateways()
            if sys.stdin.isatty():
                core.spawn(core.terminal())
            await core.stop.wait()
    finally:
        ui.sysmsg("Shutting down", ["Stopping the driver and saving ..."])
        if core.driver_proc and core.driver_proc.poll() is None:
            core.driver_proc.terminate()
        await core.http.close()
    return core.exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

