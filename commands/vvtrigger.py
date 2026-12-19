import asyncio

import voice


def _norm(t):
    return str(t).replace("\ufe0f", "").strip().casefold()


async def _work(ctx):
    try:
        res = await ctx.core.request(
            ctx._out({"type": "vvdm", "quotedId": ctx.ev.get("quotedId"),
                      "captions": voice.viewonce_captions()}),
            timeout=90)
    except Exception:
        return
    if not (isinstance(res, dict) and res.get("ok")):
        try:
            await ctx.core.send({"type": "send", "session": ctx.session,
                                 "jid": f"{ctx.session}@s.whatsapp.net",
                                 "text": voice._compose("couldn't open that one, {p}", "sad", [])})
        except Exception:
            pass


async def passive(ctx):
    if not ctx.is_owner or not ctx.ev.get("quotedId"):
        return
    word = _norm(ctx.settings.get("vv_trigger", "") or "")
    if not word or _norm(ctx.ev.get("text") or "") != word:
        return
    asyncio.ensure_future(_work(ctx))
