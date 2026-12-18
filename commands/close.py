import asyncio
import re

name = "close"
aliases = ["lock"]
category = "group"
description = "Only admins can send messages. Add a time to reopen by itself: close 10m"
group_only = True
admin_only = True
bot_admin = True

MIN_SECONDS = 1
MAX_SECONDS = 24 * 3600
UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_time(text):
    """Returns (seconds, problem). '10m', '1h30m', '45s', '2d'. A bare number means minutes."""
    t = re.sub(r"\s+", "", (text or "").lower())
    if not t:
        return None, None
    if t.isdigit():
        total = int(t) * 60
    elif re.fullmatch(r"(?:\d+[a-z]+)+", t):
        total = 0
        for n, u in re.findall(r"(\d+)([a-z]+)", t):
            if u[0] not in UNIT:
                return None, "BAD"
            total += int(n) * UNIT[u[0]]
    else:
        return None, "BAD"
    if total < MIN_SECONDS or total > MAX_SECONDS:
        return None, "RANGE"
    return total, None


def nice(seconds):
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    parts = [f"{h}H" if h else "", f"{m}M" if m else "", f"{s}S" if s else ""]
    return " ".join(p for p in parts if p)


def timers(ctx):
    return ctx.core.__dict__.setdefault("group_timers", {})


async def later(ctx, key, seconds, setting, title, lines):
    try:
        await asyncio.sleep(seconds)
        await ctx.action("groupSettingUpdate", ctx.jid, setting)
        await ctx.reply(title, lines)
    except asyncio.CancelledError:
        raise
    except Exception:
        try:
            await ctx.reply("OOPSIE 🎀", ["I TRIED BUT I COULDN'T DO IT BABE 💗", "MAKE SURE I'M STILL ADMIN 🌸"])
        except Exception:
            pass
    finally:
        t = timers(ctx)
        if t.get(key) is asyncio.current_task():
            t.pop(key, None)


async def run(ctx):
    seconds, problem = parse_time(ctx.text)
    if problem == "BAD":
        await ctx.reply("OOPSIE 🎀", ["I DON'T GET THAT TIME BABE 💗", "TRY 10M, 1H OR 1H30M 🌸"])
        return
    if problem == "RANGE":
        await ctx.reply("OOPSIE 🎀", ["PICK A TIME BETWEEN 1S AND 24H BABE 💗"])
        return
    try:
        await ctx.action("groupSettingUpdate", ctx.jid, "announcement")
    except Exception as e:
        await ctx.reply("ERROR", [str(e).upper()[:60] or "COULD NOT CLOSE"])
        return

    t = timers(ctx)
    key = (ctx.session, ctx.jid)
    old = t.pop(key, None)
    if old:
        old.cancel()

    await ctx.react("🎀")
    if seconds:
        t[key] = asyncio.create_task(later(
            ctx, key, seconds, "not_announcement",
            "GROUP OPENED 🌸", [f"TIME'S UP! IT WAS CLOSED FOR {nice(seconds)} 💖",
                                "EVERYONE CAN CHAT AGAIN 🌸"]))
        await ctx.reply("GROUP CLOSED 🎀", ["ONLY ADMINS CAN SEND, BABES 💗",
                                            f"⏳ TIME SET: {nice(seconds)} ({seconds} SECONDS) 💖",
                                            f"I'LL OPEN IT AGAIN IN {nice(seconds)} 🌸"])
    else:
        await ctx.reply("GROUP CLOSED 🎀", ["ONLY ADMINS CAN SEND, BABES 💗",
                                            "⏳ NO TIME SET, SO IT STAYS CLOSED 💗",
                                            "TO AUTO-OPEN, TYPE: close 10m 🌸"])
