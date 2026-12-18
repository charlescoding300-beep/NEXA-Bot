# Every .py file in /commands is loaded automatically. Copy this to make a command.
import time

name = "test"
aliases = []
category = "general"
description = "Check that Nexa is alive"


async def run(ctx):
    t = time.time()
    await ctx.reply("𝚃𝙴𝚂𝚃", ["Status : online", f"Fork   : {ctx.core.fork}",
                              f"Speed  : {int((time.time() - t) * 1000)}ms"])
