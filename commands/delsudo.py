name = "delsudo"
aliases = ["removesudo"]
category = "owner"
description = "Take away a sudo user"
owner_only = True


async def run(ctx):
    ids, jid = await ctx.core.access.person(ctx)
    if not ids:
        await ctx.reply("ERROR", ["REPLY TO A USER, TAG ONE OR TYPE A NUMBER"])
        return
    removed = ctx.core.access.del_sudo(ctx.session, ids)
    await ctx.reply("SUDO REMOVED" if removed else "NOT SUDO", ["@" + jid.split("@")[0].split(":")[0]], mentions=[jid])
