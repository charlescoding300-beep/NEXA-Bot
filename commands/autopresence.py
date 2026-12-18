# Passive-only: no `name`, so it never shows in .menu and is never a typed command.
import asyncio
import os

wants_empty = True      # also runs for stickers, reactions, edits, media without text
PHASE_SECONDS = 60
REFRESH_SECONDS = 8
MAX_ACTIVE = 25         # never hold more than this many chats at once
DEBUG = bool(os.environ.get("NEXA_DEBUG"))
_TASKS = {}


async def _hold(ctx, key, typing, recording):
    loop = asyncio.get_running_loop()

    async def push(state):
        try:
            await ctx.core.send({"type": "presence", "session": ctx.session,
                                  "jid": ctx.jid, "state": state,
                                  "alt": (None if ctx.ev.get("isGroup") else ctx.ev.get("senderAlt"))})
        except Exception:
            pass

    async def phase(state):
        if DEBUG:
            print(f"[presence] {state} -> {ctx.jid}", flush=True)
        end = loop.time() + PHASE_SECONDS
        while True:
            await push(state)
            left = end - loop.time()
            if left <= 0:
                break
            await asyncio.sleep(min(REFRESH_SECONDS, left))

    me = asyncio.current_task()
    try:
        if typing:
            await phase("composing")
        if recording:
            await phase("recording")
    finally:
        if _TASKS.get(key) is me:
            _TASKS.pop(key, None)
            await push("paused")


async def passive(ctx):
    typing = bool(ctx.settings.get("auto_typing", False))
    recording = bool(ctx.settings.get("auto_recording", False))
    if not (typing or recording):
        return
    key = (ctx.session, ctx.jid)
    old = _TASKS.get(key)
    if old and not old.done():
        return
    if len(_TASKS) >= MAX_ACTIVE:
        return
    _TASKS[key] = asyncio.ensure_future(_hold(ctx, key, typing, recording))
