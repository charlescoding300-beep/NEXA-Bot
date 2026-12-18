import time

name = "ping"
aliases = ["pong", "speed"]
category = "general"
description = "Real WhatsApp speed"


async def run(ctx):
    core = ctx.core
    py, node = core.ram()
    ms = (time.perf_counter() - ctx.t0) * 1000

    stats = {
        "uptimeS": time.time() - core.started,
        "ramMb": py + node,
        "healthPct": core.health_pct(),
        "cmds": None,
        "ms": ms,
    }

    try:
        await ctx.request({
            "type": "ping_card",
            "stats": stats,
            "caption": f"{ms:.0f}ms, bestie 😘 that's how we move",
        })
    except Exception:
        pass
