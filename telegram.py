# Telegram gateway for Nexa: EVERYONE can link their own WhatsApp number from here.
# * every button EDITS the same message (with a Back button), and answers with a small toast
# * every person who opens the bot is recorded (Telegram ID, name, language, first/last seen)
# * users only see and manage the numbers THEY linked; the owner sees everything
# Needs only TELEGRAM_BOT_TOKEN. The owner is the first person to send /start (or TELEGRAM_ID=1111,2222).
# Optional limits in config.py: TG_MAX_NUMBERS=3  TG_PAIR_COOLDOWN=60  TG_PAIR_PER_HOUR=6  TG_NOTIFY_NEW_USERS=True
import asyncio
import json
import os
import re
import time
from pathlib import Path

import aiohttp

import config
from lib import ui
from lib.tgui import Card, Code, btn, strip_style
from lib.tgusers import Users, ago, display_name
from nexa_agent.telegram_composer import NexaComposer

name = "telegram"
ROOT = Path(__file__).resolve().parent
ADMIN_FILE = ROOT / "data" / "telegram_admin.json"
OWNERS_FILE = ROOT / "data" / "telegram_numbers.json"      # which Telegram user linked which number


def _cfg(key, default):
    return getattr(config, key, default)


def _load_owners():
    try:
        return json.loads(OWNERS_FILE.read_text("utf-8"))
    except Exception:
        return {}


def _save_owners(data):
    OWNERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = OWNERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
    os.replace(tmp, OWNERS_FILE)


def _token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def _env_admins():
    return {x.strip() for x in os.getenv("TELEGRAM_ID", "").split(",") if x.strip()}


def _saved_admins():
    try:
        return {str(x) for x in json.loads(ADMIN_FILE.read_text("utf-8"))}
    except Exception:
        return set()


def _save_admins(ids):
    ADMIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    ADMIN_FILE.write_text(json.dumps(sorted(ids)), "utf-8")


LIMIT_FILE = ROOT / "data" / "user_limit.json"      # the driver reads this too: {"max": 5}, or {"max": null} = unlimited


def _limit_get():
    """How many WhatsApp numbers may be linked. None means unlimited."""
    try:
        v = json.loads(LIMIT_FILE.read_text("utf-8")).get("max")
        return None if v is None or v == "unlimited" else max(0, int(v))
    except Exception:
        return None


def _limit_set(value):
    LIMIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = LIMIT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"max": value}), "utf-8")
    os.replace(tmp, LIMIT_FILE)


def _limit_text():
    v = _limit_get()
    return "Unlimited" if v is None else f"{v:,}"


def _limit_parse(text):
    """'50', '1,000', '2k', '1m' -> a whole number. 'unlimited' -> 'unlimited'. Anything else -> None."""
    t = re.sub(r"[\s,_]", "", (text or "").lower()).replace("\ufe0f", "")
    if t in ("unlimited", "unlimit", "none", "nolimit", "infinite", "inf", "\u267e", "\u221e"):
        return "unlimited"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([km]?)", t)
    if not m:
        return None
    n = float(m.group(1)) * {"": 1, "k": 1000, "m": 1000000}[m.group(2)]
    return int(n) if n == int(n) else None


def enabled():
    return bool(_token())


USER_HELP = [
    ("/pair 2348012345678", "Link your WhatsApp number"),
    ("/unpair 2348012345678", "Remove one of your numbers"),
    ("/sessions", "Your linked numbers"),
    ("/settings", "Settings of your bot"),
    ("/prefix 2348012345678 !", "Change the command prefix"),
    ("/mode 2348012345678 private", "Public or private bot"),
    ("/commands", "List of WhatsApp commands"),
    ("/profile", "Your profile and Telegram ID"),
    ("/guide", "Help if linking fails"),
    ("/about", "About this bot"),
    ("/id", "Show your Telegram ID"),
]
ADMIN_HELP = USER_HELP + [
    ("/pair 2348012345678 2", "Link on engine number 2"),
    ("/forks", "Installed Baileys engines"),
    ("/stats", "Speed, RAM, load per bot"),
    ("/status", "Quick status"),
    ("/slots", "Slots and connected bots"),
    ("/users", "All Telegram users"),
    ("/user 123456789", "One user's details"),
    ("/ban 123456789", "Block a user"),
    ("/unban 123456789", "Unblock a user"),
    ("/broadcast text", "Message every user"),
    ("/limit 50", "Set how many numbers can link"),
]
OWNER_ONLY = {"stats", "status", "slots", "forks", "users", "user", "ban", "unban", "broadcast", "limit", "limitoff"}
ALIASES = {"start": "menu", "help": "menu", "me": "profile", "mybots": "sessions", "cmds": "commands"}
TOASTS = {"slots": "Slots refreshed ✅", 
    "menu": "Main menu", "sessions": "Your bots", "profile": "Your profile", "commands": "WhatsApp commands",
    "guide": "Quick guide", "about": "About this bot", "stats": "Stats refreshed ✅", "status": "Status refreshed ✅",
    "forks": "Installed engines", "users": "Users", "pairhelp": "Send /pair with your number", "myid": "Your Telegram ID",
    "bset": "Bot settings", "user": "User details", "noop": "Cancelled", "unpair?": "Are you sure?",
}


def friendly(msg):
    """Plain-language version of what WhatsApp / the driver reported."""
    m = str(msg)
    if "rate-overlimit" in m:
        return ("WhatsApp is temporarily refusing pairing codes for this number (too many attempts). "
                "Wait a few hours without trying again, or link a different number.")
    if "not entered in time" in m:
        return "The code was not entered in time. Request a new code and type it within one minute."
    if "closed the connection" in m or "did not finish" in m:
        return "WhatsApp closed the connection before linking finished. Request a new code and try again."
    return m


def _state_icon(state):
    return "✅" if state == "connected" else ("🔄" if state.startswith(("connecting", "reconnecting")) else "⚠️")


def _date(ts):
    return time.strftime("%d %b %Y", time.localtime(ts or 0))


async def start(core):
    admins = _env_admins() | _saved_admins()
    owners = _load_owners()                  # number -> {"uid": ..., "name": ...}
    users = Users()                          # every person who opened the bot
    tries = {}                               # uid -> times of recent pairing requests
    awaiting_limit = set()                   # owner uid -> waiting for the user-limit number
    pending_broadcast = {}                   # owner uid -> text waiting for confirmation
    state = {"rich_warned": False, "me": ""}
    base = f"{os.getenv('TELEGRAM_API', 'https://api.telegram.org')}/bot{_token()}"

    async with aiohttp.ClientSession() as http:
        async def call(method, **params):
            async with http.post(f"{base}/{method}", json=params,
                                 timeout=aiohttp.ClientTimeout(total=70)) as r:
                return await r.json()

        def same(r):                         # Telegram says this when an edit changes nothing: that is fine
            return r.get("ok") or "not modified" in str(r.get("description", "")).lower()

        async def show(chat, card, buttons=None, msg_id=None):
            """Edit message `msg_id` in place (rich message first, classic box as fallback);
            when there is nothing to edit, send a new message. Returns the message id."""
            markup = {"inline_keyboard": buttons} if buttons else None
            extra = {"reply_markup": markup} if markup else {}
            plain = {"reply_markup": {"inline_keyboard": strip_style(buttons)}} if buttons else {}
            if msg_id:
                r = await call("editMessageText", chat_id=chat, message_id=msg_id, rich_message={"html": card.rich()}, **extra)
                if same(r):
                    return msg_id
                r = await call("editMessageText", chat_id=chat, message_id=msg_id, text=card.classic(), parse_mode="HTML", **extra)
                if not same(r) and buttons:
                    r = await call("editMessageText", chat_id=chat, message_id=msg_id, text=card.classic(), parse_mode="HTML", **plain)
                if same(r):
                    return msg_id
            r = await call("sendRichMessage", chat_id=chat, rich_message={"html": card.rich()}, **extra)
            if not r.get("ok"):
                if not state["rich_warned"]:
                    state["rich_warned"] = True
                    ui.warn("Telegram rich messages", [f"Telegram refused them: {r.get('description')}",
                                                      "Sending classic boxed messages instead."])
                r = await call("sendMessage", chat_id=chat, text=card.classic(), parse_mode="HTML", **extra)
                if not r.get("ok") and buttons:
                    r = await call("sendMessage", chat_id=chat, text=card.classic(), parse_mode="HTML", **plain)
            return (r.get("result") or {}).get("message_id")

        async def toast(cq_id, text="", alert=False):
            await call("answerCallbackQuery", callback_query_id=cq_id, text=text[:190], show_alert=alert)

        # ---------- who may do what ----------
        def forks():
            return list(getattr(core, "forks", []) or [])

        def is_admin(uid):
            return uid in admins

        def owner_of(number):
            return (owners.get(number) or {}).get("uid")

        def can_manage(uid, number):
            return is_admin(uid) or owner_of(number) == uid

        def mine(uid):                       # the numbers this person may see (the owner sees all)
            return [n for n in core.sess if is_admin(uid) or owner_of(n) == uid]

        nexa_composer = NexaComposer(
            core=core, http=http, call=call, show=show, toast=toast,
            Card=Card, btn=btn, mine=mine, is_admin=is_admin,
            root=ROOT, token=_token(),
        )

        def ncmds():
            return len({id(m) for m in core.commands.values()})

        def rate_check(uid):
            """None if the user may ask for a code now, else the reason they must wait. The owner is exempt."""
            if is_admin(uid):
                return None
            now = time.time()
            recent = [t for t in tries.get(uid, []) if now - t < 3600]
            tries[uid] = recent
            cool, per_hour = _cfg("TG_PAIR_COOLDOWN", 60), _cfg("TG_PAIR_PER_HOUR", 6)
            if recent and now - recent[-1] < cool:
                return f"Please wait {int(cool - (now - recent[-1])) + 1} seconds before asking for another code."
            if len(recent) >= per_hour:
                return f"You reached the limit of {per_hour} pairing requests per hour. Please try again later."
            return None

        def resolve_fork(arg):
            fl = forks()
            if not arg:
                return None
            if arg.isdigit():
                i = int(arg) - 1
                return fl[i] if 0 <= i < len(fl) else False
            hit = [f for f in fl if f == arg] or [f for f in fl if arg.lower() in f.lower()]
            return hit[0] if hit else False

        nexa_selected = {}

        def back(to="menu", label="⬅️ Back"):
            return [btn(label, to)]

        # ---------- screens: each returns (card, buttons) ----------
        def s_error(text, to="menu"):
            return Card("Error", intro=text, icon="⚠️"), [back(to)]

        def s_menu(uid, intro=None):
            if is_admin(uid):
                rows = [("Linked bots", len(core.sess)), ("Connected now", core.bots()), ("Telegram users", len(users.data)),
                        ("WhatsApp commands", ncmds()), ("Baileys engines", len(forks())),
                        ("Number limit", _limit_text())]
                card = Card("Control Panel", intro or "Link, manage and monitor everything from here. Tap a button below.",
                            ("Category", "Count"), rows,
                            details=[("All Telegram commands", "\n".join(f"{c}  -  {d}" for c, d in ADMIN_HELP))])
                return card, [
                    [btn("📱 Pair a number", "pairhelp", style="primary"), btn("📋 Sessions", "sessions")],
                    [btn("📚 Commands", "commands"), btn("👤 Profile", "profile")],
                    [btn("📊 Stats", "stats"), btn("🍴 Engines", "forks")],
                    [btn("👥 Users", "users:0"), btn("ℹ️ Status", "status")],
                    [btn("🤖 Nexa Agent", "nexa:open", style="primary")],
                    [btn("\U0001F512 User limit", "limit")],
                        [btn("📖 Guide", "guide"), btn("🤖 About", "about")]]
            nums = mine(uid)
            up = sum(1 for n in nums if core.sessions.get(n) == "connected")
            card = Card("Link your WhatsApp",
                        intro or "Link your own WhatsApp number to this bot. Tap Pair, then send your number.",
                        ("Category", "Count"), [("Your bots", f"{len(nums)} / {_cfg('TG_MAX_NUMBERS', 3)}"), ("Connected", up),
                                                 ("WhatsApp commands", ncmds())],
                        details=[("Telegram commands", "\n".join(f"{c}  -  {d}" for c, d in USER_HELP))])
            return card, [
                [btn("📱 Pair a number", "pairhelp", style="primary"), btn("📋 My bots", "sessions")],
                [btn("📚 Commands", "commands"), btn("👤 My profile", "profile")],
                [btn("📖 Guide", "guide"), btn("🤖 About", "about")]]

        def s_limit(intro=None):
            cap = _limit_get()
            rows = [("Linked now", len(core.sess)), ("Limit", "Unlimited \u267e\ufe0f" if cap is None else f"{cap:,}")]
            if cap is not None:
                rows.append(("Free places", f"{max(0, cap - len(core.sess)):,}"))
            card = Card("User limit",
                        intro or "How many WhatsApp numbers may be linked to this bot. Send me a number now (any number: 2, 50, 1000 or 1m) "
                                 "or tap Unlimited. Numbers that are already linked are never removed.",
                        ("Item", "Value"), rows, icon="\U0001F465")
            return card, [[btn("\u267e\ufe0f Unlimited", "limitoff", style="primary")], back()]

        def s_limit_saved(cap):
            linked = len(core.sess)
            if cap is None:
                card = Card("User limit", "\u2705 Unlimited. Numbers from anywhere can link, with no cap.",
                            ("Item", "Value"), [("Linked now", linked), ("Limit", "Unlimited \u267e\ufe0f")], icon="\u2705")
            else:
                note = (f"\u2705 Limit set to {cap:,}. Only {cap:,} WhatsApp numbers can be linked to this bot."
                        + (f" {linked:,} are linked now, so they stay and nobody new can link until some are removed." if linked >= cap else ""))
                card = Card("User limit", note, ("Item", "Value"),
                            [("Linked now", linked), ("Limit", f"{cap:,}"), ("Free places", f"{max(0, cap - linked):,}")], icon="\u2705")
            return card, [[btn("\U0001F465 Change limit", "limit")], back()]

        def s_pairhelp():
            return (Card("Pair a number", "Send:  /pair 2348012345678  (your number with country code, digits only). "
                                           "I will reply with a pairing code.", icon="📱"),
                    [[btn("📖 Need help?", "guide")], back()])

        def s_sessions(uid):
            nums = mine(uid)
            if not nums:
                return (Card("My bots", "You have no linked bots yet. Tap Pair a number to start.", icon="📋"),
                        [[btn("📱 Pair a number", "pairhelp", style="primary")], back()])
            admin = is_admin(uid)
            if admin:
                rows = [(f"+{n}", f"{_state_icon(core.sessions[n])} {core.sessions[n]}", (owners.get(n) or {}).get("name", "-"))
                        for n in nums]
                head = ("Number", "State", "Owner")
            else:
                rows = [(f"+{n}", f"{_state_icon(core.sessions[n])} {core.sessions[n]}") for n in nums]
                head = ("Number", "State")
            buttons = [[btn(f"⚙️ Settings +{n}", f"bset:{n}")] for n in nums[:10]]
            buttons.append([btn("🔄 Refresh", "sessions"), btn("📱 Pair a number", "pairhelp", style="primary")])
            buttons.append(back())
            up = sum(1 for n in nums if core.sessions[n] == "connected")
            return Card("Sessions" if admin else "My bots", f"{up} connected, {len(nums)} linked.", head, rows, icon="📋"), buttons

        def s_bot(uid, number):
            sess = core.sess.get(number)
            if not sess or not can_manage(uid, number):
                return s_error("That number was not found among your bots.", "sessions")
            st = sess.settings
            private = st.get("mode") == "private"
            rows = [("Number", f"+{number}"), ("State", f"{_state_icon(sess.state)} {sess.state}"),
                    ("Command prefix", Code(st.get("prefix", config.PREFIX))),
                    ("Mode", "🔒 private (only you)" if private else "🌍 public (everyone)")]
            if is_admin(uid):
                rows.append(("Linked by", (owners.get(number) or {}).get("name", "-")))
            return Card("Bot settings", "Change how this WhatsApp bot behaves.", ("Setting", "Value"), rows, icon="⚙️"), [
                [btn("🌍 Make public" if private else "🔒 Make private", f"bmode:{number}", style="primary"),
                 btn("🔤 Change prefix", f"bprefix:{number}")],
                [btn("🗑 Remove this bot", f"unpair?:{number}", style="danger")],
                back("sessions")]

        def s_confirm(number):
            return (Card("Remove bot", f"Remove +{number} and delete its saved login? The phone will have to be linked again.",
                         icon="🗑"),
                    [[btn("✅ Yes, remove", f"unpairyes:{number}", style="danger"), btn("Cancel", f"bset:{number}")]])

        def s_profile(uid):
            rec = users.get(uid) or {}
            nums = mine(uid)
            rows = [("Name", rec.get("name", "-")), ("Telegram ID", Code(uid)), ("Language", rec.get("lang") or "-"),
                    ("Member since", _date(rec.get("first_seen"))), ("Linked bots", f"{len(nums)} / {_cfg('TG_MAX_NUMBERS', 3)}"),
                    ("Pairing requests", rec.get("pairs", 0)), ("Role", "Owner 👑" if is_admin(uid) else "Member")]
            details = [("Your WhatsApp numbers", "\n".join(f"+{n}  -  {core.sessions[n]}" for n in nums))] if nums else []
            return Card("Your profile", None, ("Item", "Value"), rows, details=details, icon="👤"), [
                [btn("📋 Copy my ID", copy=uid, style="primary")], back()]

        def s_commands(uid):
            sess = next((core.sess[n] for n in mine(uid) if n in core.sess), None)
            prefix = sess.settings.get("prefix", config.PREFIX) if sess else config.PREFIX
            groups = {}
            for mod in {id(m): m for m in core.commands.values()}.values():
                groups.setdefault(getattr(mod, "category", "other"), []).append(mod)
            rows = [(cat.title(), len(mods)) for cat, mods in sorted(groups.items())]
            details = []
            for cat, mods in sorted(groups.items()):
                lines = []
                for m in sorted(mods, key=lambda x: x.name):
                    al = getattr(m, "aliases", [])
                    lines.append(f"{prefix}{m.name}  -  {getattr(m, 'description', '')}" + (f"  (also {', '.join(prefix + a for a in al)})" if al else ""))
                details.append((cat.title(), "\n".join(lines)))
            return (Card("WhatsApp Commands", f"Type these in WhatsApp on your linked bot. Prefix: {prefix}",
                         ("Category", "Count"), rows or [("-", 0)], details=details, icon="📚"), [back()])

        def s_guide():
            card = Card("Quick Guide", "Everything you need to link your WhatsApp.", None, None, details=[
                ("How to link", "1. Send /pair 2348012345678 (your number, country code, no +)\n"
                                "2. WhatsApp > Settings > Linked devices > Link a device\n"
                                "3. Tap 'Link with phone number instead'\n4. Type the code from the bot within one minute"),
                ("The code did not work?", "- The code lives about one minute. Be quick and type it exactly.\n"
                                           "- The number must be the one on that phone.\n"
                                           "- WhatsApp allows only 4 linked devices. Remove one if needed.\n"
                                           "- 'rate-overlimit' means WhatsApp temporarily blocks that number: wait a few hours, "
                                           "do not keep retrying."),
                ("Good to know", f"- You can link up to {_cfg('TG_MAX_NUMBERS', 3)} numbers.\n"
                                 "- Remove a bot any time from My bots > Settings.\n"
                                 "- You can also unlink it from WhatsApp > Linked devices.\n"
                                 "- Nobody else can see or control your numbers.")], icon="📖")
            return card, [[btn("📱 Pair a number", "pairhelp", style="primary")], back()]

        def s_about():
            rows = [("Bot", config.BOT_NAME), ("By", config.COMPANY), ("Linked bots", len(core.sess)),
                    ("Online now", core.bots()), ("WhatsApp commands", ncmds()),
                    ("Uptime", f"{int((time.time() - core.started) // 3600)} h {int((time.time() - core.started) % 3600 // 60)} m")]
            return Card("About", f"{config.BOT_NAME} is a multi-session WhatsApp bot. Link your number and use it from WhatsApp.",
                        ("Item", "Value"), rows, icon="🤖"), [back()]

        def s_id(uid):
            return (Card("Your ID", None, ("Item", "Value"), [("Telegram ID", Code(uid))], icon="🪪"),
                    [[btn("📋 Copy ID", copy=uid, style="primary")], back()])

        def s_stats():
            py, node = core.ram()
            lag = core.loop_mon.last
            rows = [("Bots connected", f"{core.bots()} / {len(core.sess)}"), ("Loop lag p99", f"{lag['p99']} ms"),
                    ("RAM python", f"{py:.0f} MB"), ("RAM driver", f"{node:.0f} MB")]
            per_bot = "\n".join(f"+{n}  [{s.state}]  {s.executor.stats()}" for n, s in core.sess.items())
            return (Card("Stats", "Live numbers from this server.", ("Metric", "Value"), rows,
                         details=[("Load per bot", per_bot)] if per_bot else [], icon="📊"),
                    [[btn("🔄 Refresh", "stats")], back()])

        def s_status():
            rows = [("Driver", "online ✅" if core.ws else "offline ⚠️"), ("Main engine", core.fork),
                    ("Sessions", f"{core.bots()} / {len(core.sess)} connected"), ("Commands", ncmds()),
                    ("Telegram users", len(users.data))]
            return Card("Status", None, ("Item", "Value"), rows, icon="ℹ️"), [[btn("🔄 Refresh", "status")], back()]

        def s_forks():
            fl = forks()
            rows = [(i + 1, f, "main" if f == core.fork else "extra") for i, f in enumerate(fl)]
            return (Card("Baileys Engines",
                         "Install any fork in the bot folder (npm i name@npm:package), restart, and it is detected. "
                         "Use /pair <number> <engine number> to link a number on a specific engine.",
                         ("#", "Engine", "Role"), rows or [("-", "none found", "-")], icon="🍴"), [back()])

        def s_users(page=0):
            per = 8
            allu = sorted(users.data.items(), key=lambda kv: kv[1].get("last_seen", 0), reverse=True)
            chunk = allu[page * per:(page + 1) * per]
            day = sum(1 for _, r in allu if time.time() - r.get("last_seen", 0) < 86400)
            rows = [(r.get("name", uid) + (" 🚫" if r.get("banned") else ""), Code(uid),
                     len([n for n in owners if (owners[n] or {}).get("uid") == uid and n in core.sess]), ago(r.get("last_seen")))
                    for uid, r in chunk]
            buttons = [[btn(f"👤 {r.get('name', uid)}", f"user:{uid}")] for uid, r in chunk]
            nav = []
            if page > 0:
                nav.append(btn("◀️ Previous", f"users:{page - 1}"))
            if (page + 1) * per < len(allu):
                nav.append(btn("Next ▶️", f"users:{page + 1}"))
            if nav:
                buttons.append(nav)
            buttons.append(back())
            return (Card("Users", f"{len(allu)} users, {day} active in the last 24 hours. Page {page + 1}.",
                         ("Name", "ID", "Bots", "Last seen"), rows or [("-", "-", "-", "-")], icon="👥"), buttons)

        def s_user(target):
            rec = users.get(target)
            if not rec:
                return s_error("No user with that ID.", "users:0")
            nums = [n for n, o in owners.items() if (o or {}).get("uid") == str(target) and n in core.sess]
            rows = [("Name", rec.get("name")), ("Telegram ID", Code(target)), ("Language", rec.get("lang") or "-"),
                    ("First seen", _date(rec.get("first_seen"))), ("Last seen", ago(rec.get("last_seen"))),
                    ("Pairing requests", rec.get("pairs", 0)), ("Linked bots", len(nums)),
                    ("Status", "🚫 blocked" if rec.get("banned") else "✅ active")]
            details = [("WhatsApp numbers", "\n".join(f"+{n}  -  {core.sessions[n]}" for n in nums))] if nums else []
            ban = [btn("✅ Unblock", f"unban:{target}", style="success")] if rec.get("banned") else [btn("🚫 Block", f"ban:{target}", style="danger")]
            return Card("User", None, ("Item", "Value"), rows, details=details, icon="👤"), [ban, back("users:0")]

        # ---------- actions ----------
        def s_slots():
            counts = core.slots.counts()
            cap = getattr(core, 'slot_capacity', 10)
            used = [(i, n) for i, n in counts.items() if n]
            rows = [('Connected bots', core.bots()), ('Linked numbers', len(core.sess)),
                    ('Slots in use', len(used)), ('Slots total', len(counts))]
            rows += [('Slot ' + str(i), str(n) + '/' + str(cap)) for i, n in used[:20]]
            if len(used) > 20:
                rows.append(('More slots', str(len(used) - 20) + ' not shown'))
            return Card('Slots', 'Each slot holds up to ' + str(cap) + ' numbers. Slot 1 fills first.', ('Item', 'Value'), rows, icon='🎰'), [back()]

        async def do_pair(chat, uid, who, number, fork_arg=None, msg_id=None):
            admin = is_admin(uid)
            fork = resolve_fork(fork_arg) if admin else None          # only the owner picks an engine
            if fork is False:
                return await show(chat, *s_error(f"Engine '{fork_arg}' is not installed. Send /forks to see the list."), msg_id)
            if number in core.sessions and not can_manage(uid, number):
                return await show(chat, *s_error("This number is already linked by someone else."), msg_id)
            if not admin and number not in mine(uid) and len(mine(uid)) >= _cfg("TG_MAX_NUMBERS", 3):
                return await show(chat, *s_error(f"You can link up to {_cfg('TG_MAX_NUMBERS', 3)} numbers. "
                                                 "Remove one first (My bots > Settings)."), msg_id)
            cap = _limit_get()
            if cap is not None and number not in core.sess and len(core.sess) >= cap:
                return await show(chat, *s_error(f"The bot is full: {len(core.sess)} of {cap:,} numbers are linked. The owner can raise the limit."), msg_id)
            wait = rate_check(uid)
            if wait:
                return await show(chat, *s_error(wait), msg_id)
            tries.setdefault(uid, []).append(time.time())
            users.bump_pairs(uid)
            owners[number] = {"uid": uid, "name": who}
            _save_owners(owners)
            msg_id = await show(chat, Card("Pairing", f"Requesting a code for +{number} ...", icon="📱"), None, msg_id)
            try:
                code = await core.request_pair(number, fork=fork)
            except (RuntimeError, asyncio.TimeoutError) as e:
                if number not in core.sessions:
                    owners.pop(number, None)
                    _save_owners(owners)
                return await show(chat, *s_error(f"Pairing failed: {friendly(e) or 'timed out'}", "pairhelp"), msg_id)
            raw = code.replace("-", "")
            shown = f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else raw
            idx = (forks().index(fork) + 1) if fork in forks() else ""
            rows = [("Number", f"+{number}"), ("Code", Code(shown))]
            if admin:
                rows.append(("Engine", fork or core.fork))
            rows.append(("Expires", "about 60 seconds"))
            card = Card("Pairing Code",
                        "WhatsApp > Settings > Linked devices > Link a device > Link with phone number "
                        "instead, then enter this code. It expires in about a minute.", ("Field", "Value"), rows, icon="📱")
            await show(chat, card, [
                [btn("📋 Copy code", copy=raw, style="success")],
                [btn("🔄 New code", f"recode:{number}:{idx}", style="primary"), btn("🗑 Cancel", f"unpairyes:{number}", style="danger")],
                back()], msg_id)

        async def do_unpair(chat, number, msg_id=None):
            await core.unpair(number)
            owners.pop(number, None)
            _save_owners(owners)
            await show(chat, Card("Removed", f"+{number} is being removed.", icon="🗑"),
                       [[btn("📋 My bots", "sessions")], back()], msg_id)

        def set_setting(uid, number, key, value):
            sess = core.sess.get(number)
            if not sess or not can_manage(uid, number):
                return False
            sess.settings.set(key, value)
            return True

        def pick_number(uid, args):
            """(number, rest) from '/prefix 2348012345678 !' or, with exactly one bot, '/prefix !'."""
            if args and re.sub(r"\D", "", args[0]) in core.sess:
                return re.sub(r"\D", "", args[0]), args[1:]
            nums = mine(uid)
            return (nums[0], args) if len(nums) == 1 else (None, args)

        async def notify_admins(card, buttons=None):
            for a in list(admins):
                await show(a, card, buttons)

        # ---------- routing: typed commands (new message) and button taps (edit in place) ----------
        def s_slots():
            rows, used_slots, places, total_slots, cap = core.slots.report()
            rows = rows or [("No slots in use", "0")]
            rows += [("Slots in use", f"{used_slots} of {total_slots}"),
                     ("Linked numbers", f"{places} of {total_slots * cap}"),
                     ("Connected now", f"{core.bots()} of {len(core.sess)}")]
            return (Card("Slots", f"Each slot holds up to {cap} numbers.", ("Item", "Value"), rows, icon="🧩"),
                    [[btn("🔄 Refresh", "slots")], back()])

        async def route(chat, uid, who, cmd, args, msg_id=None):
            cmd = ALIASES.get(cmd, cmd)
            if cmd != "limit":
                awaiting_limit.discard(uid)
            if cmd == "id":                                  # open to everyone, even blocked users
                return await show(chat, *s_id(uid), msg_id)
            if not admins:                                   # nobody owns this bot yet: first /start claims it
                if cmd == "menu":
                    admins.add(uid)
                    _save_admins(admins)
                    ui.ok("Owner set", ui.kv([("Telegram user", who), ("Telegram ID", uid)]))
                    return await show(chat, *s_menu(uid, "You are now the owner of this bot. Tap a button below."), msg_id)
                return await show(chat, *s_error("This bot has no owner yet. Send /start to set it up."), msg_id)
            if users.banned(uid) and not is_admin(uid):
                return await show(chat, *s_error("You are blocked from using this bot."), msg_id)
            if cmd in OWNER_ONLY and not is_admin(uid):
                return await show(chat, *s_error("This is only for the bot owner."), msg_id)

            simple = {"menu": lambda: s_menu(uid), "profile": lambda: s_profile(uid), "sessions": lambda: s_sessions(uid),
                      "commands": lambda: s_commands(uid), "guide": s_guide, "about": s_about, "stats": s_stats,
                      "status": s_status, "slots": s_slots, "forks": s_forks, "pairhelp": s_pairhelp, "myid": lambda: s_id(uid)}
            if cmd in simple:
                return await show(chat, *simple[cmd](), msg_id)
            if cmd == "slots":
                if not is_admin(uid):
                    return await show(chat, *s_error("This is only for the bot owner."), msg_id)
                return await show(chat, *s_slots(), msg_id)
            if cmd == "users":
                page = int(args[0]) if args and args[0].isdigit() else 0
                return await show(chat, *s_users(page), msg_id)
            if cmd == "user":
                return await show(chat, *(s_user(args[0]) if args else s_error("Usage: /user 123456789", "users:0")), msg_id)
            if cmd in ("ban", "unban"):
                target = re.sub(r"\D", "", args[0]) if args else ""
                if not target or not users.set_banned(target, cmd == "ban"):
                    return await show(chat, *s_error("Usage: /ban 123456789 (an ID from /users)", "users:0"), msg_id)
                if target in admins:
                    users.set_banned(target, False)
                    return await show(chat, *s_error("The owner cannot be blocked.", "users:0"), msg_id)
                return await show(chat, *s_user(target), msg_id)
            if cmd in ("limit", "limitoff"):
                val = "unlimited" if cmd == "limitoff" else (_limit_parse(" ".join(args)) if args else "ask")
                if val == "ask":                              # the button: now wait for the number
                    awaiting_limit.add(uid)
                    return await show(chat, *s_limit(), msg_id)
                if val is None:
                    return await show(chat, *s_limit("I did not understand that. Send a number like 5, 50 or 1000, or tap Unlimited."), msg_id)
                awaiting_limit.discard(uid)
                _limit_set(None if val == "unlimited" else val)
                ui.ok("User limit", ui.kv([("Limit", _limit_text()), ("Linked now", len(core.sess))]))
                return await show(chat, *s_limit_saved(_limit_get()), msg_id)
            if cmd == "pair":
                number = re.sub(r"\D", "", args[0]) if args else ""
                if not 8 <= len(number) <= 15:
                    return await show(chat, *s_error("Usage: /pair 2348012345678  (your number with country code, digits only)", "pairhelp"), msg_id)
                return await do_pair(chat, uid, who, number, args[1] if len(args) > 1 else None, msg_id)
            if cmd == "unpair":
                number = re.sub(r"\D", "", args[0]) if args else ""
                if not number:
                    return await show(chat, *s_error("Usage: /unpair 2348012345678", "sessions"), msg_id)
                if not can_manage(uid, number):
                    return await show(chat, *s_error("You can only remove numbers that you linked yourself.", "sessions"), msg_id)
                return await show(chat, *s_confirm(number), msg_id)
            if cmd == "settings":
                number, _ = pick_number(uid, args)
                if number:
                    return await show(chat, *s_bot(uid, number), msg_id)
                return await show(chat, *s_sessions(uid), msg_id)
            if cmd == "bset":
                return await show(chat, *s_bot(uid, args[0]), msg_id)
            if cmd == "prefix":
                number, rest = pick_number(uid, args)
                p = rest[0] if rest else ""
                if not number or not p or len(p) > 3:
                    return await show(chat, *s_error("Usage: /prefix 2348012345678 !   (1 to 3 characters)", "sessions"), msg_id)
                ok = set_setting(uid, number, "prefix", p)
                return await show(chat, *(s_bot(uid, number) if ok else s_error("That number is not yours.", "sessions")), msg_id)
            if cmd == "mode":
                number, rest = pick_number(uid, args)
                m = (rest[0].lower() if rest else "")
                if not number or m not in ("public", "private"):
                    return await show(chat, *s_error("Usage: /mode 2348012345678 public   (or private)", "sessions"), msg_id)
                ok = set_setting(uid, number, "mode", m)
                return await show(chat, *(s_bot(uid, number) if ok else s_error("That number is not yours.", "sessions")), msg_id)
            if cmd == "broadcast":
                text = " ".join(args).strip()
                if not text:
                    return await show(chat, *s_error("Usage: /broadcast your message", "menu"), msg_id)
                pending_broadcast[uid] = text
                n = sum(1 for r in users.data.values() if not r.get("banned"))
                return await show(chat, Card("Broadcast", text[:600], ("Item", "Value"), [("Recipients", n)], icon="📣"),
                                  [[btn(f"✅ Send to {n} users", "bcsend", style="success"), btn("❌ Cancel", "bccancel", style="danger")]], msg_id)

        async def handle(msg):
            frm = msg["from"]
            uid = str(frm["id"])
            await register(frm)
            if await nexa_composer.handle_message(msg):
                return
            typed = (msg.get("text") or "").strip()
            if uid in awaiting_limit and is_admin(uid) and typed and not typed.startswith("/"):
                return await route(msg["chat"]["id"], uid, display_name(frm), "limit", [typed])
            text = (msg.get("text") or "").strip()
            if not text.startswith("/"):
                return
            cmd, *args = text.split()
            cmd = cmd.split("@")[0].lstrip("/").lower()
            ui.net("Telegram command", ui.kv([("User", f"{display_name(frm)} ({uid})"), ("Command", text[:50])]))
            await route(msg["chat"]["id"], uid, display_name(frm), cmd, args)

        async def register(frm):
            """Remember everyone who opens the bot; tell the owner about new people."""
            if users.touch(frm):
                ui.info("New Telegram user", ui.kv([("Name", display_name(frm)), ("Telegram ID", frm["id"]),
                                                    ("Language", frm.get("language_code") or "-")]))
                if _cfg("TG_NOTIFY_NEW_USERS", True) and str(frm["id"]) not in admins and admins:
                    await notify_admins(Card("New user", None, ("Item", "Value"),
                                             [("Name", display_name(frm)), ("Telegram ID", Code(frm["id"])),
                                              ("Language", frm.get("language_code") or "-"), ("Total users", len(users.data))],
                                             icon="👤"), [[btn("👥 All users", "users:0")]])

        async def handle_callback(cq):
            frm = cq["from"]
            uid, who = str(frm["id"]), display_name(frm)
            chat = (cq.get("message") or {}).get("chat", {}).get("id") or frm["id"]
            mid = (cq.get("message") or {}).get("message_id")
            kind, _, arg = (cq.get("data") or "").partition(":")
            await register(frm)
            if kind == "noop":
                return await toast(cq["id"], TOASTS["noop"])
            # ---------- Nexa Agent dashboard ----------
            if kind == "nexa":
                private_chat = (cq.get("message") or {}).get("chat", {}).get("type") == "private"
                if not is_admin(uid) or not private_chat:
                    return await toast(cq["id"], "Nexa is available only in the owner's private chat.", True)

                action, _, value = arg.partition(":")
                if action in ("accounts", "personal"):
                    return await nexa_composer.dashboard_action(action, chat, uid, mid)
                if action == "flow":
                    return await nexa_composer.handle_callback(cq, chat, uid, value, mid)
                if action in ("open", "home"):
                    nexa_selected.pop(uid, None)
                    card = Card(
                        "NEXA PERSONAL AGENT",
                        "Private WhatsApp control panel.",
                        ("Section", "Availability"),
                        [
                            ("Accounts", "Available"),
                            ("Account selection", "Available"),
                            ("Groups overview", "Cached groups"),
                            ("Messaging, media and Status", "Integration pending"),
                        ],
                        icon="🤖"
                    )
                    buttons = [
                        [btn("📱 All Accounts", "nexa:accounts"), btn("👤 Personal", "nexa:personal")],
                        [btn("⬅️ Main Menu", "nexa:back")]
                    ]
                    return await show(chat, card, buttons, mid)

                if action == "back":
                    nexa_selected.pop(uid, None)
                    card, buttons = s_menu(uid)
                    return await show(chat, card, buttons, mid)

                if action == "accounts":
                    rows = [
                        (f"+{number}", str(sess.state))
                        for number, sess in sorted(core.sess.items())
                    ]
                    card = Card(
                        "All WhatsApp Accounts",
                        f"Total sessions: {len(rows)}",
                        ("Number", "State"),
                        rows or [("-", "No linked accounts")],
                        icon="📱"
                    )
                    return await show(chat, card, [[btn("⬅️ Agent Home", "nexa:home")]], mid)

                if action == "personal":
                    numbers = mine(uid)
                    rows = [
                        (f"+{number}", str(core.sess[number].state))
                        for number in numbers if number in core.sess
                    ]
                    card = Card(
                        "Personal Accounts",
                        f"Your linked sessions: {len(rows)}",
                        ("Number", "State"),
                        rows or [("-", "No personal accounts linked")],
                        icon="👤"
                    )
                    return await show(chat, card, [[btn("⬅️ Agent Home", "nexa:home")]], mid)

                if action == "dm":
                    numbers = [
                        n for n, sess in sorted(core.sess.items())
                        if str(sess.state).lower() == "connected"
                    ]
                    buttons = [
                        [btn(f"📱 +{n}", f"nexa:pick:{n}")]
                        for n in numbers
                    ]
                    buttons.append([btn("⬅️ Agent Home", "nexa:home")])
                    card = Card(
                        "Select WhatsApp Account",
                        "Choose a connected account. Message sending will require an approved recipient and confirmation.",
                        icon="💬"
                    )
                    return await show(chat, card, buttons, mid)

                if action == "pick":
                    sess = core.sess.get(value)
                    if not sess or str(sess.state).lower() != "connected":
                        return await show(
                            chat, Card("Account unavailable", "This account is not connected.", icon="⚠️"),
                            [[btn("⬅️ Choose Account", "nexa:dm")]], mid
                        )
                    nexa_selected[uid] = value
                    return await show(
                        chat,
                        Card("Account Selected", f"Selected account: +{value}", icon="✅"),
                        [[btn("💬 Choose Another", "nexa:dm")],
                         [btn("⬅️ Agent Home", "nexa:home")]],
                        mid
                    )

                if action == "groups":
                    if not value:
                        numbers = [
                            n for n, sess in sorted(core.sess.items())
                            if str(sess.state).lower() == "connected"
                        ]
                        buttons = [[btn(f"📱 +{n}", f"nexa:groups:{n}")] for n in numbers]
                        buttons.append([btn("⬅️ Agent Home", "nexa:home")])
                        return await show(
                            chat,
                            Card("WhatsApp Groups", "Choose an account to inspect its cached groups.", icon="👥"),
                            buttons, mid
                        )

                    sess = core.sess.get(value)
                    if not sess or str(sess.state).lower() != "connected":
                        return await show(
                            chat, Card("Account unavailable", "This account is not connected.", icon="⚠️"),
                            [[btn("⬅️ Choose Account", "nexa:groups")]], mid
                        )

                    rows = []
                    for jid, entry in list(sess.groups.items()):
                        metadata = entry[0] if isinstance(entry, tuple) else entry
                        if isinstance(metadata, dict):
                            title = metadata.get("subject") or metadata.get("name") or "WhatsApp Group"
                        else:
                            title = "WhatsApp Group"
                        rows.append((str(title)[:45], str(jid)))

                    card = Card(
                        "Cached Groups",
                        f"Account: +{value}",
                        ("Group", "Group ID"),
                        rows or [("-", "No cached groups")],
                        icon="👥"
                    )
                    return await show(
                        chat, card,
                        [[btn("⬅️ Choose Account", "nexa:groups")],
                         [btn("⬅️ Agent Home", "nexa:home")]],
                        mid
                    )

                labels = {
                    "status": ("WhatsApp Status", "Status integration is not connected yet.", "🟢"),
                    "media": ("Media Tools", "Media integration is not connected yet.", "🖼"),
                    "history": ("Campaign History", "Campaign history storage is not connected yet.", "📜"),
                }
                if action in labels:
                    title, message, icon = labels[action]
                    return await show(
                        chat, Card(title, message, icon=icon),
                        [[btn("⬅️ Agent Home", "nexa:home")]], mid
                    )

                return await show(
                    chat, Card("Nexa Agent", "Unknown dashboard action.", icon="⚠️"),
                    [[btn("⬅️ Agent Home", "nexa:home")]], mid
                )

            if kind == "bprefix":                            # a pop-up with the exact command to type
                return await toast(cq["id"], f"Send this command:\n/prefix {arg} !\n(the ! can be any 1-3 characters)", True)
            ui.net("Telegram button", ui.kv([("User", f"{who} ({uid})"), ("Button", cq.get("data"))]))

            if kind in ("unpair?", "unpairyes", "recode", "bset", "bmode"):
                number = arg.partition(":")[0]
                if not can_manage(uid, number):
                    return await toast(cq["id"], "That number is not yours.", True)
                if kind == "bmode":
                    sess = core.sess.get(number)
                    new = "public" if sess and sess.settings.get("mode") == "private" else "private"
                    set_setting(uid, number, "mode", new)
                    await toast(cq["id"], f"Mode: {new} {'🔒' if new == 'private' else '🌍'}")
                    return await show(chat, *s_bot(uid, number), mid)
                if kind == "unpairyes":
                    await toast(cq["id"], f"Removing +{number} ...")
                    return await do_unpair(chat, number, mid)
                if kind == "recode":
                    await toast(cq["id"], "Requesting a new code ...")
                    await core.unpair(number)               # drop the half-open session, then ask again (you tapped it)
                    await asyncio.sleep(1.5)
                    return await do_pair(chat, uid, who, number, arg.partition(":")[2] or None, mid)
                await toast(cq["id"], TOASTS[kind])
                return await route(chat, uid, who, "unpair" if kind == "unpair?" else "bset", [number], mid)

            if kind == "bcsend":
                text = pending_broadcast.pop(uid, "")
                if not is_admin(uid) or not text:
                    return await toast(cq["id"], "Nothing to send.", True)
                await toast(cq["id"], "Sending to everyone ...")
                sent = failed = 0
                for target, rec in list(users.data.items()):
                    if rec.get("banned"):
                        continue
                    r = await show(int(target), Card("Announcement", text, icon="📣"))
                    sent, failed = (sent + 1, failed) if r else (sent, failed + 1)
                    await asyncio.sleep(0.06)               # stay far below Telegram's 30 messages/second
                ui.ok("Broadcast sent", ui.kv([("Delivered", sent), ("Failed", failed)]))
                return await show(chat, Card("Broadcast sent", None, ("Item", "Value"),
                                             [("Delivered", sent), ("Failed", failed)], icon="📣"), [back()], mid)
            if kind == "bccancel":
                pending_broadcast.pop(uid, None)
                await toast(cq["id"], "Broadcast cancelled")
                return await show(chat, *s_menu(uid), mid)
            if kind in ("ban", "unban"):
                await toast(cq["id"], "User blocked 🚫" if kind == "ban" else "User unblocked ✅")
                return await route(chat, uid, who, kind, [arg], mid)

            await toast(cq["id"], TOASTS.get(kind, "Done ✅"))
            await route(chat, uid, who, kind, [arg] if arg else [], mid)

        async def notify(text):                              # join/leave/ended alerts from the core
            r = re.match(r"PAIRING ENDED (\d+) (.*)", text)
            if r:                                            # the code was shown but the number never got linked
                number, why = r.group(1), r.group(2)
                card = Card("Pairing ended", f"+{number} was not linked. {friendly(why)}", icon="⏱")
                for chat in ([owner_of(number)] if owner_of(number) else list(admins)):
                    await show(chat, card, [[btn("📱 Pair again", "pairhelp", style="primary")]])
                owners.pop(number, None)
                _save_owners(owners)
                return
            m = re.match(r"(NEW BOT LINKED|BOT REMOVED) (\d+) = (\d+) BOTS", text)
            if not m:
                return await notify_admins(Card("Notice", text, icon="🔔"))
            linked, number, total = m.group(1).startswith("NEW"), m.group(2), m.group(3)
            holder = owners.get(number) or {}
            await notify_admins(Card("Bot linked" if linked else "Bot removed", None, ("Item", "Value"),
                                     [("Number", f"+{number}"), ("Telegram user", holder.get("name", "-")), ("Total bots", total)],
                                     icon="✅" if linked else "🗑"))
            uid = holder.get("uid")
            if uid and uid not in admins:                    # tell the user who owns that number
                await show(uid, Card("Your WhatsApp is linked" if linked else "Bot removed",
                                     f"+{number} is now connected to this bot." if linked else f"+{number} was removed.",
                                     icon="✅" if linked else "🗑"), [[btn("📋 My bots", "sessions")]] if linked else None)
            if not linked:
                owners.pop(number, None)
                _save_owners(owners)
        core.notifiers.append(notify)

        async def flusher():                                 # save the user list every 20 seconds if it changed
            while True:
                await asyncio.sleep(20)
                users.save()
        core.spawn(flusher())

        me = await call("getMe")
        if not me.get("ok"):
            ui.err("Telegram token rejected", [str(me.get("description")), "Check TELEGRAM_BOT_TOKEN in .env"])
            return
        state["me"] = me["result"]["username"]
        ui.ok("Telegram gateway online", ui.kv([("Bot", "@" + state["me"]), ("Access", "open to all users"),
                                                ("Owner", ", ".join(sorted(admins)) or "none yet: first /start becomes owner"),
                                                ("Known users", len(users.data))]))
        offset = 0
        while True:
            try:
                data = await call("getUpdates", offset=offset, timeout=50)
                if not data.get("ok"):
                    ui.warn("Telegram said", [f"{data.get('description')} (code {data.get('error_code')})"])
                    await asyncio.sleep(5)
                    continue
                for u in data.get("result", []):
                    offset = u["update_id"] + 1
                    if "message" in u:
                        core.spawn(handle(u["message"]))
                    elif "callback_query" in u:
                        core.spawn(handle_callback(u["callback_query"]))
            except asyncio.CancelledError:
                users.save()
                raise
            except Exception as e:
                ui.err("Telegram connection", [str(e)])
                await asyncio.sleep(5)
