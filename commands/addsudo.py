name = "addsudo"
aliases = ["setsudo"]
category = "owner"
description = "Let a person use the bot in private mode"
owner_only = True


async def run(ctx):
    ids, jid = await ctx.core.access.person(ctx)
    if not ids:
        await ctx.reply("ERROR", ["REPLY TO A USER, TAG ONE OR TYPE A NUMBER"])
        return
    added = ctx.core.access.add_sudo(ctx.session, ids)
    await ctx.reply("SUDO ADDED" if added else "ALREADY SUDO", ["@" + jid.split("@")[0].split(":")[0]], mentions=[jid])
