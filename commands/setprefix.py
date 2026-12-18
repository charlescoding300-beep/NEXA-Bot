name = "setprefix"
aliases = ["prefix"]
category = "owner"
description = "Change the command prefix to anything — emoji, styled text, symbols: setprefix 🔥"
owner_only = True


async def run(ctx):
    new = ctx.text.strip()
    if not new:
        await ctx.reply("ERROR", [f"CURRENT PREFIX: {ctx.prefix}", "TYPE: setprefix <anything>"])
        return
    if len(new) > 24:
        await ctx.reply("ERROR", ["TOO LONG, KEEP IT UNDER 24 CHARACTERS"])
        return
    ctx.settings.set("prefix", new)
    if new == ".":
        await ctx.reply("PREFIX UPDATED", ["BACK TO . — OPEN TO EVERYONE"])
    else:
        await ctx.reply("PREFIX UPDATED", [f"NOW {new} — ONLY YOUR LINKED NUMBER SKIPS IT"])
