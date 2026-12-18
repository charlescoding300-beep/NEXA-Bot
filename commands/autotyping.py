name = "autotyping"
aliases = ["autotype"]
category = "owner"
description = "Toggle auto-typing indicator on non-command messages: autotyping on|off"
owner_only = True


async def run(ctx):
    sub = ctx.args[0].lower() if ctx.args else ""

    if not sub:
        on = bool(ctx.settings.get("auto_typing", False))
        await ctx.reply("AUTO TYPING", [f"STATUS: {'🟢 ON' if on else '🔴 OFF'}",
                                         "USE: autotyping on / off"])
        return

    if sub not in ("on", "off"):
        await ctx.reply("ERROR", ["USE: autotyping on / off"])
        return

    enabled = sub == "on"
    ctx.settings.set("auto_typing", enabled)
    await ctx.reply("AUTO TYPING", [f"NOW {'🟢 ON' if enabled else '🔴 OFF'}"])
