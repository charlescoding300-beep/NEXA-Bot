# No "name" here on purpose — this isn't a typed command, it's the always-on
# check that runs on every ordinary group message (see index.py's passives).
from lib.mutelist import is_muted, warn_needed

WARNING = (
    "╭━━━〔 🔇 MUTED 〕━━━╮\n"
    "┃\n"
    "┃ 👤 @{num}\n"
    "┃ ⚠️ YOU ARE MUTED IN THIS GROUP.\n"
    "┃ EVERY MESSAGE YOU SEND HERE WILL BE\n"
    "┃ DELETED UNTIL AN ADMIN UNMUTES YOU.\n"
    "┃\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━━━╯"
)


async def passive(ctx):
    if ctx.from_me or not ctx.is_group:
        return
    if not is_muted(ctx.session, ctx.jid, ctx.sender, ctx.sender_alt):
        return
    try:
        await ctx.core.send({"type": "delete", "session": ctx.session, "jid": ctx.jid, "id": ctx.msg_id})
    except Exception:
        pass
    if warn_needed(ctx.session, ctx.jid, ctx.sender, ctx.sender_alt):
        num = ctx.sender.split("@")[0].split(":")[0]
        try:
            await ctx.send(WARNING.format(num=num), mentions=[ctx.sender])
        except Exception:
            pass
