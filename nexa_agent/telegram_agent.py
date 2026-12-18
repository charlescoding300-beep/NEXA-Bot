import json
import re
import sqlite3
from pathlib import Path

from nexa_agent.config import DATA, DATABASE

OWNER_FILE = DATA / "agent_owner.json"
ACTIVE = set()
SELECTED = {}
PENDING = {}

def db():
    con = sqlite3.connect(DATABASE)
    con.row_factory = sqlite3.Row
    return con

def initialize():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS approved_recipients (
                number TEXT PRIMARY KEY,
                approved INTEGER NOT NULL DEFAULT 1
            )
        """)

def owner_id(admins):
    """Use the existing Telegram admin system; persist one agent owner."""
    if OWNER_FILE.exists():
        try:
            return str(json.loads(OWNER_FILE.read_text())["owner"])
        except Exception:
            return None

    configured = [
        x.strip()
        for x in __import__("os").getenv("TELEGRAM_ID", "").split(",")
        if x.strip()
    ]
    if configured:
        chosen = configured[0]
    elif admins:
        # First admin to open the agent becomes its permanent owner.
        chosen = None
    else:
        return None

    if chosen:
        OWNER_FILE.parent.mkdir(parents=True, exist_ok=True)
        OWNER_FILE.write_text(json.dumps({"owner": chosen}))
    return chosen

def is_owner(uid, admins):
    current = owner_id(admins)
    if current is None and uid in admins:
        OWNER_FILE.parent.mkdir(parents=True, exist_ok=True)
        OWNER_FILE.write_text(json.dumps({"owner": uid}))
        current = uid
    return current == uid and uid in admins

def number_clean(value):
    return re.sub(r"\D", "", str(value or ""))

def accounts(core):
    found = []
    source = getattr(core, "sessions", {}) or {}
    for number, state in source.items():
        number = number_clean(number)
        if not number:
            continue
        if isinstance(state, str):
            connected = state.lower() == "connected"
        elif isinstance(state, dict):
            connected = str(state.get("state", "")).lower() == "connected"
        else:
            connected = str(getattr(state, "state", "")).lower() == "connected"
        if connected:
            found.append(number)

    if not found:
        source = getattr(core, "sess", {}) or {}
        for number, session in source.items():
            number = number_clean(number)
            state = str(getattr(session, "state", "")).lower()
            if number and state == "connected":
                found.append(number)

    return sorted(set(found))

def approved_recipients():
    with db() as con:
        rows = con.execute(
            "SELECT number FROM approved_recipients WHERE approved=1 ORDER BY number"
        ).fetchall()
    return [r["number"] for r in rows]

def keyboard(rows):
    return {"inline_keyboard": rows}

def account_keyboard(core):
    rows = [
        [{"text": f"📱 +{n}", "callback_data": f"nexa:account:{n}"}]
        for n in accounts(core)
    ]
    rows.append([{"text": "← Back", "callback_data": "nexa:back"}])
    return keyboard(rows)

async def send_ui(call, chat, text, buttons=None):
    params = {"chat_id": chat, "text": text}
    if buttons:
        params["reply_markup"] = buttons
    return await call("sendMessage", **params)

async def edit_ui(call, chat, mid, text, buttons=None):
    params = {"chat_id": chat, "message_id": mid, "text": text}
    if buttons:
        params["reply_markup"] = buttons
    return await call("editMessageText", **params)

async def open_agent(chat, core, call):
    initialize()
    text = (
        "🤖 NEXA SENDING AGENT\n\n"
        "Tell me what to send in ordinary words.\n\n"
        "Examples:\n"
        "• Show my numbers\n"
        "• Send this to 2348012345678: Hello\n"
        "• Send to all: Good morning\n"
        "• Send to all except 2348012345678: Hello\n\n"
        "Bulk messages go only to your approved recipient list."
    )
    buttons = keyboard([
        [{"text": "📱 My connected numbers", "callback_data": "nexa:numbers"}],
        [{"text": "← Back to main bot", "callback_data": "nexa:back"}],
    ])
    await send_ui(call, chat, text, buttons)

def parse_request(text):
    text = text.strip()

    m = re.match(
        r"^(?:please\s+)?(?:send|message)\s+(?:this\s+)?to\s+"
        r"(?:all(?:\s+except\s+([+\d,\s]+))?|(\+?\d{7,16}))\s*"
        r"[:\-]\s*(.+)$",
        text, re.I | re.S
    )
    if m:
        excluded = number_clean(m.group(1) or "")
        recipient = m.group(2)
        body = m.group(3).strip()
        if recipient is None:
            return {"kind": "all", "exclude": excluded, "body": body}
        return {"kind": "one", "recipient": number_clean(recipient), "body": body}

    m = re.match(
        r"^(?:please\s+)?send\s+(.+?)\s+to\s+(\+?\d{7,16})$",
        text, re.I | re.S
    )
    if m:
        return {
            "kind": "one",
            "recipient": number_clean(m.group(2)),
            "body": m.group(1).strip()
        }

    if re.search(r"\b(show|list)\b", text, re.I) and re.search(
        r"\b(numbers|accounts|sessions)\b", text, re.I
    ):
        return {"kind": "numbers"}

    return None

async def prepare(chat, uid, request, core, call):
    if request["kind"] == "numbers":
        await send_ui(
            call, chat,
            "Choose the WhatsApp account you want to send from:",
            account_keyboard(core)
        )
        return

    if request["kind"] == "all":
        recipients = approved_recipients()
        excluded = set(number_clean(request.get("exclude", "")).split())
        if request.get("exclude"):
            excluded = set(re.findall(r"\d{7,16}", request["exclude"]))
        recipients = [n for n in recipients if n not in excluded]
        if not recipients:
            await send_ui(
                call, chat,
                "There are no approved recipients matching that request. "
                "Add recipients only after they have agreed to receive messages."
            )
            return
        request["recipients"] = recipients

    PENDING[uid] = request
    if not SELECTED.get(uid):
        await send_ui(
            call, chat,
            "Choose the WhatsApp account to send from:",
            account_keyboard(core)
        )
        return

    await show_confirmation(chat, uid, call)

async def show_confirmation(chat, uid, call):
    request = PENDING[uid]
    account = SELECTED.get(uid)
    if not account:
        await send_ui(call, chat, "Choose a sending account first.")
        return

    if request["kind"] == "one":
        target = request["recipient"]
        summary = f"To: +{target}"
    else:
        targets = request["recipients"]
        summary = f"Approved recipients: {len(targets)}"

    text = (
        "📨 MESSAGE PREVIEW\n\n"
        f"From account: +{account}\n"
        f"{summary}\n\n"
        f"Message:\n{request['body']}\n\n"
        "Confirm sending?"
    )
    buttons = keyboard([
        [{"text": "✅ Confirm send", "callback_data": "nexa:confirm"}],
        [{"text": "❌ Cancel", "callback_data": "nexa:cancel"}],
    ])
    await send_ui(call, chat, text, buttons)

async def execute(chat, uid, core, call):
    request = PENDING.pop(uid, None)
    account = SELECTED.get(uid)
    if not request or not account:
        await send_ui(call, chat, "There is no pending message to send.")
        return

    if request["kind"] == "one":
        targets = [request["recipient"]]
    else:
        targets = request["recipients"]

    sent = 0
    failed = 0
    for recipient in targets:
        try:
            await core.send({
                "type": "send",
                "session": account,
                "jid": recipient + "@s.whatsapp.net",
                "text": request["body"],
            })
            sent += 1
        except Exception:
            failed += 1

    await send_ui(
        call, chat,
        "📤 Sending request submitted to Nexa.\n\n"
        f"Accepted by the driver call: {sent}\n"
        f"Errors while submitting: {failed}\n\n"
        "This is not a delivery receipt from WhatsApp."
    )

async def handle_message(msg, core, call, admins):
    frm = msg.get("from") or {}
    uid = str(frm.get("id", ""))
    chat = (msg.get("chat") or {}).get("id")
    text = (msg.get("text") or "").strip()

    if not text or not chat:
        return False

    if text.lower() in {"/agent", "/nexa"}:
        if not is_owner(uid, admins):
            await send_ui(call, chat, "This agent is private and owner-only.")
            return True
        ACTIVE.add(uid)
        await open_agent(chat, core, call)
        return True

    if text.startswith("/agent_allow "):
        if not is_owner(uid, admins):
            await send_ui(call, chat, "Owner-only command.")
            return True
        number = number_clean(text.split(maxsplit=1)[1])
        if len(number) < 7:
            await send_ui(call, chat, "Invalid phone number.")
        else:
            with db() as con:
                con.execute(
                    "INSERT OR REPLACE INTO approved_recipients(number,approved) VALUES(?,1)",
                    (number,)
                )
            await send_ui(
                call, chat,
                f"Added +{number} to the approved recipient list. "
                "Only add people who agreed to receive messages."
            )
        return True

    if text.startswith("/agent_remove "):
        if not is_owner(uid, admins):
            await send_ui(call, chat, "Owner-only command.")
            return True
        number = number_clean(text.split(maxsplit=1)[1])
        with db() as con:
            con.execute("DELETE FROM approved_recipients WHERE number=?", (number,))
        await send_ui(call, chat, f"Removed +{number} from the approved list.")
        return True

    if uid not in ACTIVE:
        return False

    if not is_owner(uid, admins):
        ACTIVE.discard(uid)
        return True

    request = parse_request(text)
    if not request:
        await send_ui(
            call, chat,
            "I didn't understand that sending request.\n\n"
            "Try:\n"
            "Send this to 2348012345678: Hello\n"
            "Send to all: Hello\n"
            "Send to all except 2348012345678: Hello\n"
            "Show my numbers"
        )
        return True

    await prepare(chat, uid, request, core, call)
    return True

async def handle_callback(cq, core, call, admins):
    data = cq.get("data", "")
    if not data.startswith("nexa:"):
        return False

    frm = cq.get("from") or {}
    uid = str(frm.get("id", ""))
    message = cq.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    mid = message.get("message_id")

    await call("answerCallbackQuery", callback_query_id=cq.get("id"))

    if not is_owner(uid, admins):
        await send_ui(call, chat, "This agent is private and owner-only.")
        return True

    if data == "nexa:back":
        ACTIVE.discard(uid)
        PENDING.pop(uid, None)
        SELECTED.pop(uid, None)
        await send_ui(call, chat, "Returned from Nexa Agent. Use /start for the main bot menu.")
        return True

    ACTIVE.add(uid)

    if data == "nexa:numbers":
        await send_ui(
            call, chat,
            "Choose a connected WhatsApp sending account:",
            account_keyboard(core)
        )
        return True

    if data.startswith("nexa:account:"):
        account = number_clean(data.split(":", 2)[2])
        if account not in accounts(core):
            await send_ui(call, chat, "That account is no longer connected.")
            return True
        SELECTED[uid] = account
        if uid in PENDING:
            await show_confirmation(chat, uid, call)
        else:
            await send_ui(call, chat, f"Selected sending account: +{account}\nNow tell me what message to send.")
        return True

    if data == "nexa:confirm":
        await execute(chat, uid, core, call)
        return True

    if data == "nexa:cancel":
        PENDING.pop(uid, None)
        await send_ui(call, chat, "Sending cancelled.")
        return True

    return True
