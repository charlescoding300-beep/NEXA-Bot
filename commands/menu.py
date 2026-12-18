import os
import platform
import time
from pathlib import Path

import config
from lib.hostram import host_ram

name = "menu"
aliases = ["help", "commands", "list"]
category = "general"
description = "Show the menu"

ROOT = Path(__file__).resolve().parent.parent
_OWNER = {}

_GIRL_FONT = {chr(65 + i): chr(0x1D468 + i) for i in range(26)}
_GIRL_FONT.update({chr(97 + i): chr(0x1D482 + i) for i in range(26)})
_GIRL_FONT.update({chr(48 + i): chr(0x1D7CE + i) for i in range(10)})
_ACCENTS = ("🎀", "🪷", "🦋", "✨", "🌸", "💗")


def _girly(text):
    return "".join(_GIRL_FONT.get(ch, ch) for ch in str(text))


def _uptime(sec):
    d, sec = divmod(int(sec), 86400)
    h, sec = divmod(sec, 3600)
    m, sec = divmod(sec, 60)
    return " ".join(p for p in (f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m", f"{sec}s") if p)


def _platform():
    override = getattr(config, "PLATFORM_NAME", "") or os.environ.get("NEXA_PLATFORM", "")
    if override:
        return override
    if "com.termux" in os.environ.get("PREFIX", "") or Path("/data/data/com.termux").exists():
        return "📱 Termux"
    if os.environ.get("DYNO"):
        return "☁️ Heroku"
    if os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID"):
        return "🚂 Railway"
    if os.environ.get("RENDER"):
        return "🎨 Render"
    if os.environ.get("FLY_APP_NAME"):
        return "🪰 Fly.io"
    if os.environ.get("REPL_ID") or os.environ.get("REPLIT_DB_URL"):
        return "💻 Replit"
    if os.environ.get("KOYEB_APP_NAME"):
        return "⚡ Koyeb"
    if any(k.startswith("P_SERVER_") for k in os.environ):
        return "🐾 Hosting panel"
    if Path("/.dockerenv").exists():
        return "🐳 Docker"
    return f"🖥️ {platform.system()} server"


def _picture():
    if getattr(config, "MENU_IMAGE", ""):
        return config.MENU_IMAGE
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = ROOT / "assets" / f"menu.{ext}"
        if p.exists():
            return str(p)
    return None


def _video():
    if getattr(config, "MENU_VIDEO", ""):
        return config.MENU_VIDEO
    p = ROOT / "assets" / "menu.mp4"
    return str(p) if p.exists() else None


async def _send_video(ctx, video, caption):
    content = {"video": {"url": str(video)}, "mimetype": "video/mp4", "gifPlayback": True, "caption": caption}
    try:
        res = await ctx.request({"type": "send", "content": content})
    except Exception:
        return True
    return not (isinstance(res, dict) and res.get("ok") is False)


async def _send_video_buttons(ctx, video, caption, buttons, footer):
    if str(video).startswith("http"):
        return False
    data = {"caption": caption, "buttons": buttons, "videoPath": str(video)}
    if footer:
        data["footer"] = footer
    try:
        res = await ctx.request({"type": "send", "buttons": data})
    except Exception:
        return True
    return bool(isinstance(res, dict) and res.get("ok"))


def _row(label, value, raw=False):
    val = str(value) if raw else _girly(str(value))
    return f"♡ {_girly(label)} : {val}"


async def run(ctx):
    try:
        await ctx.core.send({"type": "react", "session": ctx.session, "jid": ctx.jid,
                              "emoji": "👩🏼‍💻", "quoted": ctx.msg_id})
    except Exception:
        pass

    core = ctx.core
    py, node = core.ram()
    used, total_gb = host_ram()

    hit = _OWNER.get(ctx.session)
    if hit and time.time() - hit[0] < 600:
        owner_name = hit[1]
    else:
        try:
            who = await ctx.request({"type": "whoami"})
        except Exception:
            who = {}
        owner_name = ((who.get("data") or {}).get("name") or "").strip() or f"+{ctx.session}"
        _OWNER[ctx.session] = (time.time(), owner_name)

    rows = [
        ("Prefix", f"[ {ctx.prefix} ]", False),
        ("Owner", owner_name, True),          # exactly as the person styled their own WhatsApp name
        ("Mode", "🔒 Private" if ctx.core.access.is_private(ctx.sess) else "🌍 Public", False),
        ("Platform", _platform(), False),
        ("Uptime", _uptime(time.time() - core.started), False),
        ("Version", f"v{getattr(config, 'VERSION', '1.0')}", False),
        ("Usage", f"{py + node:.1f} MB" + (f" of {total_gb:.2f} GB" if total_gb else ""), False),
    ]
    if used is not None:
        filled = round(used / 100 * 10)
        rows.append(("Ram", f"[{'█' * filled}{'░' * (10 - filled)}] {used:.0f}%", False))
    rows.append(("Commands", len({id(m) for m in core.commands.values()}), False))

    head = [f"𓂃 ࣪˖ ִֶָ {_girly(config.BOT_NAME)} 🎀 ⋆｡˚"]
    head += [_row(l, v, r) for l, v, r in rows]

    groups = {}
    for mod in {id(m): m for m in core.commands.values()}.values():
        groups.setdefault(getattr(mod, "category", "other"), []).append(mod)
    listing = []
    for idx, (cat, mods) in enumerate(sorted(groups.items())):
        icon = _ACCENTS[idx % len(_ACCENTS)]
        listing.append(f"{icon} {_girly(cat.upper())}")
        for m in sorted(mods, key=lambda x: x.name):
            also = getattr(m, "aliases", [])
            listing.append(f"♡ {ctx.prefix}{m.name} — {getattr(m, 'description', '')}"
                           + (f"  (also {', '.join(ctx.prefix + a for a in also)})" if also else ""))
        listing.append("")

    text = ("\n".join(head) + "\n" + "\u200e" * int(getattr(config, "READ_MORE_CHARS", 4001))
             + "\n━━━━━━━━━━━━━━\n" + "\n".join(listing).rstrip())
    footer = getattr(config, "FOOTER_TEXT", f"Powered by {config.COMPANY}")

    buttons = []
    for kind, label, value in getattr(config, "MENU_BUTTONS", []):
        if kind == "url" and value:
            buttons.append({"type": "url", "text": label, "url": value})
        elif kind == "reply":
            buttons.append({"type": "reply", "text": label, "id": ctx.prefix + value})

    if ctx.ev.get("isGroup") and getattr(config, "MENU_GROUP_LIGHT", True):
        gv = _video()      # groups: plain video with the menu as caption, no buttons
        if gv and buttons and getattr(config, "MENU_GROUP_BUTTONS", True):
            gdata = {"caption": text, "buttons": buttons, "videoPath": str(gv)}
            if footer:
                gdata["footer"] = footer
            try:
                gres = await ctx.core.request(ctx._out({"type": "send", "buttons": gdata}), timeout=60)
                if not (isinstance(gres, dict) and gres.get("ok") is False):
                    return
            except Exception:
                return
        if gv and getattr(config, "MENU_VIDEO_ENABLED", True) and await _send_video(ctx, gv, text):
            return
        await ctx.send(text)
        return

    video = _video()
    if video and getattr(config, "MENU_VIDEO_ENABLED", True):
        if buttons and getattr(config, "MENU_BUTTONS_ENABLED", True) and await _send_video_buttons(ctx, video, text, buttons, footer):
            return
        if await _send_video(ctx, video, text):
            return

    image = _picture()
    if buttons and getattr(config, "MENU_BUTTONS_ENABLED", True) and await ctx.send_buttons(text, buttons, image, footer):
        return
    if image and str(image).startswith("http"):
        await ctx.send_media("image", image, text)
    else:
        await ctx.send(text)
