import re
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "agent.db"
DB.parent.mkdir(parents=True, exist_ok=True)

ACTIVE = set()
SELECTED = {}
PENDING = {}

def initialize():
    with sqlite3.connect(DB) as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account TEXT,
            destination TEXT,
            content TEXT,
            status TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

def parse(text):
    t = text.strip()

    if re.search(r"\b(show|list)\b.*\b(numbers|accounts|sessions)\b", t, re.I):
        return {"action": "accounts"}

    if re.search(r"\b(show|list)\b.*\bgroups\b", t, re.I):
        return {"action": "groups"}

    if re.search(r"\b(cancel|stop)\b", t, re.I):
        return {"action": "cancel"}

    m = re.match(r"send\s+(.+?)\s+to\s+all\s*:\s*(.+)", t, re.I | re.S)
    if m:
        return {"action": "campaign", "destination": "approved", "content": m.group(2)}

    m = re.match(r"send\s+(.+?)\s+to\s+(\+?\d{7,16})\s*:\s*(.+)", t, re.I | re.S)
    if m:
        return {
            "action": "campaign",
            "destination": re.sub(r"\D", "", m.group(2)),
            "content": m.group(3)
        }

    return {"action": "unknown"}

def account_numbers(core):
    sessions = getattr(core, "sessions", {}) or {}
    return sorted(
        str(number)
        for number, state in sessions.items()
        if str(state).lower() == "connected"
        and number in (getattr(core, "sess", {}) or {})
    )

def menu():
    return {
        "inline_keyboard": [
            [
                {"text": "📱 All Accounts", "callback_data": "nexa:accounts"},
                {"text": "👤 Personally", "callback_data": "nexa:personal"}
            ],
            [
                {"text": "💬 DM Campaigns", "callback_data": "nexa:dm"},
                {"text": "👥 Group Messages", "callback_data": "nexa:groups"}
            ],
            [
                {"text": "🟢 WhatsApp Status", "callback_data": "nexa:status"},
                {"text": "🖼 Media Campaigns", "callback_data": "nexa:media"}
            ],
            [
                {"text": "📋 Campaign History", "callback_data": "nexa:history"}
            ],
            [
                {"text": "⬅ Back to Main Menu", "callback_data": "nexa:back"}
            ]
        ]
    }

def accounts_menu(core):
    rows = [
        [{"text": "📱 +" + n, "callback_data": "nexa:select:" + n}]
        for n in account_numbers(core)
    ]
    rows.append([{"text": "⬅ Back", "callback_data": "nexa:home"}])
    return {"inline_keyboard": rows}

async def send(call, chat, text, markup=None):
    args = {"chat_id": chat, "text": text}
    if markup:
        args["reply_markup"] = markup
    return await call("sendMessage", **args)

async def open_agent(call, chat, uid):
    initialize()
    ACTIVE.add(uid)
    await send(
        call, chat,
        "🤖 NEXA PERSONAL AGENT\n\n"
        "Your private WhatsApp sending assistant is ready.\n\n"
        "Type instructions naturally, or choose a tool below.\n"
        "Examples:\n"
        "• Show my numbers\n"
        "• Show my groups\n"
        "• Send an announcement to my approved recipients",
        menu()
    )

async def message(call, chat, uid, text, core):
    if uid not in ACTIVE:
        return False

    result = parse(text)
    action = result["action"]

    if action == "accounts":
        await send(call, chat, "Choose a connected WhatsApp account:", accounts_menu(core))
        return True

    if action == "groups":
        number = SELECTED.get(uid)
        if not number:
            await send(call, chat, "Choose an account first:", accounts_menu(core))
            return True
        groups = getattr(core.sess.get(number), "groups", {}) or {}
        lines = [f"• {name} ({jid})" for jid, name in groups.items()]
        await send(call, chat, "GROUPS\n\n" + ("\n".join(lines) if lines else "No group list available."))
        return True

    if action == "cancel":
        PENDING.pop(uid, None)
        await send(call, chat, "Pending action cancelled.", menu())
        return True

    if action == "campaign":
        number = SELECTED.get(uid)
        if not number:
            PENDING[uid] = result
            await send(call, chat, "Select the sending account:", accounts_menu(core))
            return True

        PENDING[uid] = result
        await send(
            call, chat,
            "CAMPAIGN PREVIEW\n\n"
            f"Sending account: +{number}\n"
            f"Destination: {result['destination']}\n\n"
            f"Content:\n{result['content']}\n\n"
            "Review before sending. Bulk campaigns require approved recipients.",
            {"inline_keyboard": [[
                {"text": "Confirm", "callback_data": "nexa:confirm"},
                {"text": "Cancel", "callback_data": "nexa:cancel"}
            ]]}
        )
        return True

    await send(
        call, chat,
        "I haven't understood that instruction yet.\n"
        "Try: Show my numbers, Show my groups, or Cancel.",
        menu()
    )
    return True

async def callback(call, cq, uid, core):
    data = cq.get("data", "")
    if not data.startswith("nexa:"):
        return False

    msg = cq.get("message") or {}
    chat = (msg.get("chat") or {}).get("id")

    await call("answerCallbackQuery", callback_query_id=cq["id"])

    if data == "nexa:open":
        await open_agent(call, chat, uid)
    elif data == "nexa:home":
        await send(call, chat, "NEXA PERSONAL AGENT", menu())
    elif data == "nexa:back":
        ACTIVE.discard(uid)
        SELECTED.pop(uid, None)
        PENDING.pop(uid, None)
        await send(call, chat, "Returned to the main Nexa menu. Send /start to reopen it.")
    elif data == "nexa:accounts":
        await send(call, chat, "Connected accounts:", accounts_menu(core))
    elif data == "nexa:personal":
        await send(call, chat, "Choose the account to manage:", accounts_menu(core))
    elif data.startswith("nexa:select:"):
        number = data.split(":", 2)[2]
        if number not in account_numbers(core):
            await send(call, chat, "That account is no longer connected.")
        else:
            SELECTED[uid] = number
            await send(call, chat, f"Selected account: +{number}\nYou can now type your instruction.", menu())
    elif data == "nexa:confirm":
        request = PENDING.pop(uid, None)
        number = SELECTED.get(uid)
        if not request or not number:
            await send(call, chat, "No pending campaign or sending account.")
        else:
            await send(call, chat, "Campaign is awaiting the approved sending integration. No message was sent.")
    elif data == "nexa:cancel":
        PENDING.pop(uid, None)
        await send(call, chat, "Campaign cancelled.", menu())
    elif data in ("nexa:dm", "nexa:groups", "nexa:status", "nexa:media", "nexa:history"):
        await send(call, chat, "Choose an account first:", accounts_menu(core))
    return True
