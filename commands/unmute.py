import re

from lib.mutelist import unmute as unmute_user, digits

name = "unmute"
category = "group"
description = "Unmute a member: reply, @tag, or type their number"
group_only = True
admin_only = True


async def run(ctx):
    jids = ctx.targets()
    if jids:
        jid = jids[0]
    else:
        num = re.sub(r"\D", "", ctx.text)
        if not (7 <= len(num) <= 15):
            await ctx.reply("ERROR", ["REPLY, @TAG, OR TYPE A NUMBER TO UNMUTE"])
            return
        jid = f"{num}@s.whatsapp.net"

    handle = digits(jid)
    if unmute_user(ctx.session, ctx.jid, jid):
        await ctx.send(f"*🔊 @{handle} UNMUTED*", mentions=[jid])
    else:
        await ctx.reply("ERROR", [f"@{handle} ISN'T MUTED"])
