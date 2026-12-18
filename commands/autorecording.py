name = "autorecording"
aliases = ["autorecord"]
category = "owner"
description = "Toggle auto-recording indicator on non-command messages: autorecording on|off"
owner_only = True


async def run(ctx):
    sub = ctx.args[0].lower() if ctx.args else ""

    if not sub:
        on = bool(ctx.settings.get("auto_recording", False))
        await ctx.reply("AUTO RECORDING", [f"STATUS: {'🟢 ON' if on else '🔴 OFF'}",
                                            "USE: autorecording on / off"])
        return

    if sub not in ("on", "off"):
        await ctx.reply("ERROR", ["USE: autorecording on / off"])
        return

    enabled = sub == "on"
    ctx.settings.set("auto_recording", enabled)
    await ctx.reply("AUTO RECORDING", [f"NOW {'🟢 ON' if enabled else '🔴 OFF'}"])
