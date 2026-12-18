name = "public"
category = "owner"
description = "Everyone can use the bot"
owner_only = True


async def run(ctx):
    ctx.core.access.set_mode(ctx.session, "public")
    await ctx.reply("PUBLIC MODE", ["EVERYONE CAN USE THE BOT"])
