import logging
import voice
log = logging.getLogger("Nexa.VV")

name = "vv"
aliases = ["viewonce"]
category = "utility"
description = "Decrypt a replied-to view-once message and resend it as normal media"
owner_only = True
heavy = True          # media download can take time

async def run(ctx):
    if not ctx.ev.get("quotedId"):
        await ctx.reply(
            "REPLY TO A VIEW-ONCE MESSAGE",
            ["Reply to the view-once image/video/voice and use .vv"]
        )
        return

    await ctx.react("⏳")

    try:
        res = await ctx.core.request(
            ctx._out({"type": "vv", "quotedId": ctx.ev.get("quotedId"), "captions": voice.viewonce_captions()}),
            timeout=90
        )
    except Exception as e:
        await ctx.react("❌")
        await ctx.reply("FAILED", [str(e)[:120]])
        return

    if res.get("ok"):
        label = res.get("data", {}).get("label") or "MEDIA"
        await ctx.react("✅")
        # The driver already sent the media, so we just confirm
        pass
    else:
        await ctx.react("❌")
        error = res.get("error") or "Could not open the view-once message"
        await ctx.reply("FAILED", [error])
