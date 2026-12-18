import re
import time
from collections import deque

name = "add"
category = "group"
description = "Add a person: reply to their message, or type their number"
group_only = True
admin_only = True        # group admins, plus the bot owner
bot_admin = True         # the bot must be a group admin

# Safety. WhatsApp bans groups and numbers that add people too fast or too often.
# These limits are per linked number, so one busy bot never slows another.
GAP = 20                 # seconds between two adds
GAP_AFTER_FAIL = 60      # seconds to rest after WhatsApp refused an add
PER_HOUR = 10
PER_DAY = 40

HISTORY = {}             # bot number -> deque of times (seconds) of its adds
REST_UNTIL = {}          # bot number -> time before which it must not add again
clock = time.time

REFUSED = {
    "403": "THEIR PRIVACY SETTINGS BLOCK ADDS",
    "408": "THEY LEFT RECENTLY, TRY LATER",
    "409": "ALREADY IN THIS GROUP",
    "401": "THEY HAVE BLOCKED THIS NUMBER",
    "404": "THAT NUMBER IS NOT ON WHATSAPP",
}


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


def wait_text(seconds):
    seconds = int(seconds + 0.999)
    return f"{seconds // 60}M" if seconds >= 120 else f"{seconds}S"


def limit_left(session, now):
    """None when the bot may add now, otherwise how long it must wait (seconds)."""
    hist = HISTORY.setdefault(session, deque())
    while hist and now - hist[0] > 86400:
        hist.popleft()
    waits = [REST_UNTIL.get(session, 0) - now]
    if hist:
        waits.append(hist[-1] + GAP - now)
    hour = [t for t in hist if now - t < 3600]
    if len(hour) >= PER_HOUR:
        waits.append(hour[-PER_HOUR] + 3600 - now)
    if len(hist) >= PER_DAY:
        waits.append(hist[-PER_DAY] + 86400 - now)
    wait = max(waits)
    return wait if wait > 0 else None


def typed_number(text):
    """(digits, problem). One number only, with the country code."""
    found = re.findall(r"\+?\d[\d\s\-()]{6,}\d", text or "")
    if len(found) > 1:
        return None, "ADD ONE PERSON AT A TIME"
    if not found:
        return None, None
    raw = found[0]
    num = digits(raw)
    if num.startswith("00"):
        num = num[2:]
    elif num.startswith("0") and not raw.strip().startswith("+"):
        return None, "TYPE THE NUMBER WITH ITS COUNTRY CODE"
    if not 8 <= len(num) <= 15:
        return None, "THAT DOES NOT LOOK LIKE A PHONE NUMBER"
    return num, None


async def on_whatsapp(ctx, num):
    """Does the number have WhatsApp? True / False, or None when this bot cannot check it."""
    try:
        res = await ctx.action("onWhatsApp", num + "@s.whatsapp.net")
    except Exception:
        return None
    if isinstance(res, list) and res:
        return bool(res[0].get("exists"))
    return False if isinstance(res, list) else None


async def run(ctx):
    if len(set(ctx.mentioned)) > 1:
        await ctx.reply("ERROR", ["ADD ONE PERSON AT A TIME"])
        return
    jids = ctx.targets()                           # the replied-to person or the @tagged one
    num, problem = (None, None)
    if jids:
        jid = jids[0]
        ids = {digits(jid)}
        phone = jid if jid.endswith("@s.whatsapp.net") else None
    else:
        num, problem = typed_number(ctx.text)
        if problem:
            await ctx.reply("ERROR", [problem])
            return
        if not num:
            await ctx.reply("ERROR", ["REPLY TO A USER OR TYPE A NUMBER"])
            return
        jid = phone = num + "@s.whatsapp.net"
        ids = {num}

    if ids & ctx.sess.me_ids:
        await ctx.reply("ERROR", ["I AM ALREADY HERE"])
        return
    meta = await ctx.group_meta(fresh=True)
    for p in (meta or {}).get("participants", []):
        if {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""} & ids:
            await ctx.reply("ERROR", ["ALREADY IN THIS GROUP"])
            return

    now = clock()
    wait = limit_left(ctx.session, now)
    if wait:
        await ctx.reply("ERROR", [f"SAFETY LIMIT, TRY AGAIN IN {wait_text(wait)}"])
        return

    if phone:                                      # never ask WhatsApp to add a number that has no WhatsApp
        known = await on_whatsapp(ctx, digits(phone))
        if known is False:
            await ctx.reply("ERROR", ["THAT NUMBER IS NOT ON WHATSAPP"])
            return

    HISTORY[ctx.session].append(now)               # an attempt counts as soon as it reaches WhatsApp
    status, who = "", jid
    try:
        res = await ctx.action("groupParticipantsUpdate", ctx.jid, [jid], "add")
        if isinstance(res, list) and res:
            status = str(res[0].get("status") or "")
            who = res[0].get("jid") or jid
    except Exception:
        REST_UNTIL[ctx.session] = now + GAP_AFTER_FAIL
        await ctx.reply("ERROR", ["COULD NOT ADD, TRY AGAIN LATER"])
        return

    if status in ("", "200"):
        handle = who.split("@")[0].split(":")[0]
        await ctx.send(f"*@{handle} 𝙰𝙳𝙳𝙴𝙳 𝚂𝚄𝙲𝙲𝙴𝚂𝚂𝙵𝚄𝙻𝙻𝚈 ✅*", mentions=[who])
        return
    REST_UNTIL[ctx.session] = now + GAP_AFTER_FAIL
    await ctx.reply("ERROR", [REFUSED.get(status, f"WHATSAPP REFUSED, CODE {status}")])
