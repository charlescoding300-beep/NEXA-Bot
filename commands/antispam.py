import json
import re
import time
from collections import deque
from pathlib import Path

name = "antispam"
category = "group"
description = "Stop people who flood the group with messages"

group_only = True
admin_only = True        # group admins, plus the bot owner
bot_admin = True         # the bot must be a group admin

LIMIT = 6                # this many messages ...
WINDOW = 8               # ... inside this many seconds is spam
PUNISH = 12              # after a flood, every message for this many seconds is deleted
DEFAULT_WARNS = 3
MAX_WARNS = 20

FILE = Path(__file__).resolve().parent.parent / "data" / "antispam.json"          # the mode of each group
WARN_FILE = FILE.with_name("antispam_warns.json")                                # warnings of each person (saved)

RECENT = {}              # "bot:group:person" -> deque of (time, message id); memory only
BLOCKED = {}             # "bot:group:person" -> time until which every message is deleted


def load(path=FILE):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data, path=FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def bump(key):
    data = load(WARN_FILE)
    data[key] = data.get(key, 0) + 1
    save(data, WARN_FILE)
    return data[key]


def clear(key):
    data = load(WARN_FILE)
    if data.pop(key, None) is not None:
        save(data, WARN_FILE)


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


def label(mode):
    return "KICK" if mode == "kick" else f"{mode} WARNINGS" if isinstance(mode, int) else "DELETE"


async def run(ctx):
    data = load()
    key = f"{ctx.session}:{ctx.jid}"
    words = [w.lower() for w in ctx.args]
    usage = "USE: ANTISPAM DELETE / KICK / 3 (WARNINGS), OR ANTISPAM OFF"
    if not words:
        mode = data.get(key)
        await ctx.reply("ANTISPAM", [f"STATUS: {label(mode)}" if mode else "STATUS: OFF", usage])
        return
    if words[0] == "off":
        data.pop(key, None)
        save(data)
        await ctx.reply("ANTISPAM DISABLED")
        return
    rest = words[1:] if words[0] == "on" else words
    mode = "delete"
    if rest:
        first = rest[0]
        if first in ("delete", "kick"):
            mode = first
        elif first == "warn":
            mode = int(rest[1]) if len(rest) > 1 and rest[1].isdigit() else DEFAULT_WARNS
        elif first.isdigit():
            mode = int(first)
        else:
            await ctx.reply("ANTISPAM", [usage])
            return
    if isinstance(mode, int) and not 1 <= mode <= MAX_WARNS:
        await ctx.reply("ANTISPAM", [f"USE A NUMBER FROM 1 TO {MAX_WARNS}"])
        return
    data[key] = mode
    save(data)
    await ctx.reply("ANTISPAM ENABLED", [f"MODE: {label(mode)}"])


def prune(now):
    """Keeps memory small: forget people who have been quiet for a while."""
    for k in [k for k, q in RECENT.items() if not q or now - q[-1][0] > 60]:
        RECENT.pop(k, None)
    for k in [k for k, t in BLOCKED.items() if t < now]:
        BLOCKED.pop(k, None)


async def passive(ctx):
    if not ctx.is_group or ctx.from_me or ctx.is_owner:
        return
    mode = load().get(f"{ctx.session}:{ctx.jid}")
    if not mode:
        return
    now = time.monotonic()
    who = f"{ctx.session}:{ctx.jid}:{digits(ctx.sender)}"
    queue = RECENT.setdefault(who, deque())
    queue.append((now, ctx.msg_id))
    while queue and now - queue[0][0] > WINDOW:
        queue.popleft()
    if len(RECENT) > 3000:
        prune(now)

    blocked = BLOCKED.get(who, 0) > now
    if not blocked and len(queue) < LIMIT:
        return                                          # normal chatting: nothing else is checked

    meta = await ctx.group_meta()                       # only now do we look at who is an admin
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
    if not bot_is_admin or sender_is_admin:
        queue.clear()
        return

    if blocked:                                         # already warned: just remove what they keep sending
        try:
            await ctx.delete_message()
        except Exception:
            pass
        return

    BLOCKED[who] = now + PUNISH
    ids = [mid for _, mid in queue if mid]
    queue.clear()
    for mid in ids:                                     # the whole burst goes
        try:
            await ctx.delete_message(mid)
        except Exception:
            pass

    handle = ctx.sender.split("@")[0].split(":")[0]
    lines = [f"*🚫 @{handle} 𝚂𝙿𝙰𝙼𝙼𝙸𝙽𝙶 𝙸𝚂 𝙽𝙾𝚃 𝙰𝙻𝙻𝙾𝚆𝙴𝙳 𝙷𝙴𝚁𝙴.*"]
    kick = mode == "kick"
    if isinstance(mode, int):
        wkey = f"{ctx.session}:{ctx.jid}:{digits(ctx.sender)}"
        count = bump(wkey)
        if count >= mode:
            clear(wkey)
            kick = True
        else:
            lines.append(f"*— 𝚆𝙰𝚁𝙽𝙸𝙽𝙶 {count}/{mode}.*")
    if kick:
        try:
            await ctx.action("groupParticipantsUpdate", ctx.jid, [ctx.sender], "remove")
            lines.append("*— 𝚄𝚂𝙴𝚁 𝙺𝙸𝙲𝙺𝙴𝙳.*")
        except Exception:
            pass
    await ctx.send("\n".join(lines), mentions=[ctx.sender])
