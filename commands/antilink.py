import asyncio
import json
import os
import re
import shutil
import unicodedata
from pathlib import Path

name = "antilink"
category = "group"
description = "Delete links sent in the group"

group_only = True
admin_only = True        # group admins, plus the bot owner
bot_admin = True         # the bot must be a group admin

DEFAULT_LIMIT = 3          # ".antilink warn" without a number
MAX_LIMIT = 20

FILE = Path(__file__).resolve().parent.parent / "data" / "antilink.json"            # the mode of each group
WARN_FILE = FILE.with_name("antilink_warns.json")                                  # warnings of each person (saved)
TLDS = ("com|net|org|io|co|me|ly|gg|xyz|info|biz|app|dev|site|online|link|live|shop|store|club|top|vip|tv|cc|"
        "ng|uk|us|ca|in|de|fr|ru|cn|br|za|ke|gh|tk|ml|ga|cf|gq|fun|icu|cloud|page|click|win|pro|wiki|bet|casino")
LINK = re.compile(
    r"(?:https?://|ftp://|www\.|wa\.me/|t\.me/|chat\.whatsapp\.com/|bit\.ly/)\S*"
    rf"|\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:{TLDS})\b(?:/\S*)?", re.I)


def bump(key):
    """Adds one warning for this person, saves it, and returns the new count."""
    try:
        data = json.loads(WARN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = data.get(key, 0) + 1
    WARN_FILE.write_text(json.dumps(data), encoding="utf-8")
    return data[key]


def clear(key):
    try:
        data = json.loads(WARN_FILE.read_text(encoding="utf-8"))
        if data.pop(key, None) is not None:
            WARN_FILE.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError):
        pass


def name_of(mode):
    return "KICK" if mode == "kick" else f"{mode} WARNINGS" if isinstance(mode, int) else "DELETE"


def load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data), encoding="utf-8")


def has_link(text):
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Mn"))
    text = re.sub(r"\s*(?:\[\s*\.\s*\]|\(\s*\.\s*\)|\(dot\)|\[dot\])\s*", ".", text, flags=re.I)   # example (dot) com
    text = re.sub(r"(?<=\w)\s+\.\s+(?=\w)", ".", text)                                              # example . com
    return bool(LINK.search(text))


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


async def run(ctx):
    data = load()
    key = f"{ctx.session}:{ctx.jid}"
    words = [w.lower() for w in ctx.args]
    usage = "USE: ANTILINK DELETE / KICK / 3 (WARNINGS), OR ANTILINK OFF"
    if not words:
        mode = data.get(key)
        await ctx.reply("ANTILINK", [f"STATUS: {name_of(3 if mode == 'warn' else mode)}" if mode else "STATUS: OFF", usage])
        return
    if words[0] == "off":
        data.pop(key, None)
        save(data)
        await ctx.reply("ANTILINK DISABLED")
        return
    rest = words[1:] if words[0] == "on" else words
    mode = "delete"                                     # "antilink on" alone = delete
    if rest:
        first = rest[0]
        if first == "delete" or first == "kick":
            mode = first
        elif first == "warn":
            mode = DEFAULT_LIMIT
            if len(rest) > 1 and rest[1].isdigit():
                mode = int(rest[1])
        elif first.isdigit():
            mode = int(first)
        else:
            await ctx.reply("ANTILINK", [usage])
            return
    if isinstance(mode, int) and not 1 <= mode <= MAX_LIMIT:
        await ctx.reply("ANTILINK", [f"USE A NUMBER FROM 1 TO {MAX_LIMIT}"])
        return
    data[key] = mode
    save(data)
    await ctx.reply("ANTILINK ENABLED", [f"MODE: {name_of(mode)}"])


OCR_GATES = {}            # one gate per linked number: one bot's pictures never make another bot wait


async def ocr_has_link(ctx):
    gate = OCR_GATES.setdefault(ctx.session, asyncio.Semaphore(2))
    async with gate:
        return await _ocr(ctx)


async def _ocr(ctx):
    """Read the text inside a picture (needs:  pkg install tesseract) and look for a link in it."""
    if not shutil.which("tesseract"):
        return False
    try:
        res = await ctx.request({"type": "media", "quoted": ctx.msg_id})
    except Exception:
        return False
    path = res.get("data") if res.get("ok") else None
    if not path:
        return False
    try:
        proc = await asyncio.create_subprocess_exec("tesseract", path, "stdout", "--psm", "11",
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 25)
        return has_link(out.decode("utf-8", "ignore"))
    except Exception:
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def passive(ctx):
    in_text = has_link(ctx.body)
    in_image = not in_text and bool(ctx.ev.get("hasImage"))      # pictures are read (OCR) after the permission checks
    if not ctx.is_group or not (in_text or in_image):
        return
    mode = load().get(f"{ctx.session}:{ctx.jid}")
    if not mode:
        return
    meta = await ctx.group_meta()
    if not meta:
        return
    sender_ids = {digits(ctx.sender), digits(ctx.sender_alt)} - {""}
    sender_is_admin = bot_is_admin = False
    for p in meta.get("participants", []):
        if p.get("admin") not in ("admin", "superadmin"):
            continue
        ids = {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""}
        sender_is_admin = sender_is_admin or bool(ids & sender_ids)
        bot_is_admin = bot_is_admin or bool(ids & ctx.sess.me_ids)
    if not bot_is_admin:
        return                                          # cannot delete without being admin
    if sender_is_admin:
        return                                          # admins' links are never touched
    if in_image and not await ocr_has_link(ctx):
        return
    try:
        await ctx.delete_message()
    except Exception:
        return
    who = ctx.sender.split("@")[0].split(":")[0]
    lines = [f"*🚫 @{who} 𝙻𝙸𝙽𝙺𝚂 𝙰𝚁𝙴 𝙽𝙾𝚃 𝙰𝙻𝙻𝙾𝚆𝙴𝙳 𝙸𝙽 𝚃𝙷𝙸𝚂 𝙶𝚁𝙾𝚄𝙿.*"]
    kick = mode == "kick"
    if mode == "warn":
        mode = DEFAULT_LIMIT                           # saved by an older version
    if isinstance(mode, int):
        wkey = f"{ctx.session}:{ctx.jid}:{digits(ctx.sender)}"
        count = bump(wkey)
        if count >= mode:
            clear(wkey)                                # the limit is reached: remove, and start again if they return
            kick = True
        else:
            lines.append(f"*— 𝚆𝙰𝚁𝙽𝙸𝙽𝙶 {count}/{mode}.*")
    if kick:
        try:
            await ctx.action("groupParticipantsUpdate", ctx.jid, [ctx.sender], "remove")
            lines.append("*— 𝚄𝚂𝙴𝚁 𝙺𝙸𝙲𝙺𝙴𝙳.*")          # only said when WhatsApp really removed them
        except Exception:
            pass
    await ctx.send("\n".join(lines), mentions=[ctx.sender])
