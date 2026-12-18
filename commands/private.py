name = "private"
category = "owner"
description = "Only the owner and sudo users can use the bot"
owner_only = True


async def run(ctx):
    ctx.core.access.set_mode(ctx.session, "private")
    await ctx.reply("PRIVATE MODE", ["OWNER AND SUDO ONLY"])
