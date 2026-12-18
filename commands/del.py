import re

name = "del"
aliases = ["delete"]
category = "group"
description = "Delete the replied-to message (reaction only, no text)"


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


async def run(ctx):
    if not ctx.is_owner and not ctx.is_group:
        return                                               # only the owner can use it in a private chat
    sender_ids = {digits(ctx.sender), digits(ctx.sender_alt)} - {""}
    sender_admin = bot_admin = False
    if ctx.is_group:
        meta = await ctx.group_meta(fresh=True)
        for p in (meta or {}).get("participants", []):
            if p.get("admin") not in ("admin", "superadmin"):
                continue
            ids = {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""}
            sender_admin = sender_admin or bool(ids & sender_ids)
            bot_admin = bot_admin or bool(ids & ctx.sess.me_ids)
    if not ctx.is_owner and not sender_admin:
        return                                               # everyone else: no answer at all

    msg_id = ctx.ev.get("quotedId")
    if not msg_id:
        await ctx.react("❌")                                # nothing was replied to
        return
    author = digits(ctx.quoted_sender)
    mine = (author in ctx.sess.me_ids) if author else not ctx.is_group
    if not mine and not (ctx.is_group and bot_admin):        # another person's message: groups only, bot must be admin
        await ctx.react("❌")
        return
    key = {"remoteJid": ctx.jid, "fromMe": mine, "id": msg_id}
    if not mine:
        key["participant"] = ctx.quoted_sender
    try:
        res = await ctx.request({"type": "deletekey", "key": key})
    except Exception:
        res = {}
    await ctx.react("🗑️" if res.get("ok") else "❌")
