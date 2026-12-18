import time

import config

name = "info"
aliases = ["about", "botinfo"]
category = "general"
description = "About this bot"


def _uptime(sec):
    d, sec = divmod(int(sec), 86400)
    h, sec = divmod(sec, 3600)
    m, sec = divmod(sec, 60)
    return " ".join(p for p in (f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m", f"{sec}s") if p)


async def run(ctx):
    core = ctx.core
    await ctx.reply("𝙸𝙽𝙵𝙾", [
        f"Bot      : {config.BOT_NAME}",
        f"By       : {config.COMPANY}",
        f"Prefix   : {ctx.prefix}",
        f"Commands : {len({id(m) for m in core.commands.values()})}",
        f"Bots     : {core.bots()} linked",
        f"Uptime   : {_uptime(time.time() - core.started)}",
    ])
