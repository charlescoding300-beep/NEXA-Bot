import logging
log = logging.getLogger("Nexa.VV")

name = "vv"
aliases = ["viewonce"]
category = "utility"
description = "Open a replied-to view-once message"
owner_only = True
heavy = False

async def run(ctx):
    if not ctx.ev.get("quotedId"):
        await ctx.reply(
            "REPLY TO A MESSAGE",
            ["Reply to a view-once message and use .vv"]
        )
        return

    await ctx.react("⏳")

    try:
        res = await ctx.driver("vv", quoted=ctx.ev["quotedId"])

        if not res.get("ok"):
            await ctx.react("❌")
            await ctx.reply(
                "FAILED",
                [res.get("error") or "Could not open view-once"]
            )
            return

        label = res.get("data", {}).get("label", "MEDIA")
        await ctx.react("✅")
        await ctx.reply(
            f"✅ {label} OPENED",
            ["View-once media resent as normal media."]
        )

    except Exception as e:
        await ctx.react("❌")
        await ctx.reply("ERROR", [str(e)])
