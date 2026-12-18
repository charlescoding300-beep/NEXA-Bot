from nexa_agent.core import interface


def _allowed(uid, admins, is_admin_fn=None):
    if callable(is_admin_fn):
        return bool(is_admin_fn(uid))
    return uid in {str(x) for x in admins}


async def handle_message(msg, core, call, admins, is_admin_fn=None):
    frm = msg.get("from") or {}
    uid = str(frm.get("id", ""))
    chat = msg.get("chat") or {}

    if chat.get("type") != "private" or not _allowed(uid, admins, is_admin_fn):
        return False

    text = (msg.get("text") or "").strip()
    command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""

    if command == "/start":
        interface.ACTIVE.discard(uid)
        interface.SELECTED.pop(uid, None)
        interface.PENDING.pop(uid, None)
        return False

    if command in ("/agent", "/nexa"):
        await interface.open_agent(call, chat["id"], uid)
        return True

    if command.startswith("/"):
        return False

    return await interface.message(call, chat["id"], uid, text, core)


async def handle_callback(cq, core, call, admins, is_admin_fn=None):
    frm = cq.get("from") or {}
    uid = str(frm.get("id", ""))
    msg = cq.get("message") or {}
    chat = msg.get("chat") or {}

    if chat.get("type") != "private" or not _allowed(uid, admins, is_admin_fn):
        return False

    return await interface.callback(call, cq, uid, core)
