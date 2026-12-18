import re

from lib.mutelist import mute as mute_user, digits

name = "mute"
category = "group"
description = "Mute a member: reply, @tag, or type their number — everything they send gets deleted"
group_only = True
admin_only = True
bot_admin = True


async def run(ctx):
    jids = ctx.targets()
    if jids:
        jid = jids[0]
    else:
        num = re.sub(r"\D", "", ctx.text)
        if not (7 <= len(num) <= 15):
            await ctx.reply("ERROR", ["REPLY, @TAG, OR TYPE A NUMBER TO MUTE"])
            return
        jid = f"{num}@s.whatsapp.net"

    if digits(jid) == digits(ctx.session):
        await ctx.reply("ERROR", ["I CAN'T MUTE MYSELF"])
        return
    if digits(jid) == digits(ctx.sender):
        await ctx.reply("ERROR", ["YOU CAN'T MUTE YOURSELF"])
        return

    handle = digits(jid)
    if mute_user(ctx.session, ctx.jid, jid):
        await ctx.send(f"*🔇 @{handle} MUTED*\n*EVERYTHING THEY SEND HERE WILL BE DELETED*", mentions=[jid])
    else:
        await ctx.reply("ERROR", [f"@{handle} IS ALREADY MUTED"])
