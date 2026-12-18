import asyncio
import os
import re
import tempfile

from lib.ytdownload import (
    make_session, resolve_video, download_via_apis, download_via_ytdlp,
    ytdlp_reason, fmt_duration, run_check, download_fast,
)

name = "play"
aliases = ["song", "ytplay"]
category = "media"
description = "Download a song from YouTube: play <name or link>"
heavy = True
timeout = 180


def _rm(path):
    try:
        os.remove(path)
    except OSError:
        pass


async def _react(ctx, emoji):
    try:
        await ctx.core.send({"type": "react", "session": ctx.session, "jid": ctx.jid,
                              "emoji": emoji, "quoted": ctx.msg_id})
    except Exception:
        pass


async def _send_preview(ctx, video):
    caption = f"🎵 {video['title']}"
    dur = fmt_duration(video.get("duration"))
    if dur:
        caption += f"\n⏱ {dur}"
    if video.get("thumbnail"):
        try:
            await ctx.send_media("image", video["thumbnail"], caption)
            return
        except Exception:
            pass
    await ctx.send(caption)


async def run(ctx):
    query = ctx.text.strip()
    if not query:
        await ctx.reply("ERROR", ["TYPE: play <song name or YouTube link>"])
        return

    if ctx.is_owner and query.lower() == "check":
        await ctx.send("🔎 TESTING EVERY SOURCE… (up to ~45s)")
        async with make_session() as session:
            report = await run_check(session)
            await ctx.send(report)
        return

    await _react(ctx, "🎧")

    failures = []
    audio = None
    sent = {"task": None}

    async def _safe_preview(video):
        try:
            await _send_preview(ctx, video)
        except Exception:
            pass

    def on_info(info):
        video = {"title": info["title"], "thumbnail": info["thumbnail"],
                 "duration": info["duration"], "url": info["url"]}
        sent["task"] = asyncio.ensure_future(_safe_preview(video))

    is_link = bool(re.search(r"youtube\.com|youtu\.be", query, re.I))
    target = query if is_link else "ytsearch1:" + query
    try:
        audio = await download_fast(target, on_info)
    except Exception as e:
        failures.append({"src": "yt-dlp", "reason": ytdlp_reason(e)})

    if not audio:
        async with make_session() as session:
            video = await resolve_video(session, query)
            if not video:
                await ctx.reply("ERROR", ["NO RESULTS FOUND", "OR PASTE A YOUTUBE LINK DIRECTLY"])
                await _react(ctx, "❌")
                return
            if sent["task"] is None:
                sent["task"] = asyncio.ensure_future(_safe_preview(video))
            audio = await download_via_apis(session, video["url"], failures)

    if not audio:
        lines = [f"• {f['src']}: {f['reason']}" for f in failures[:4]]
        extra = ["OWNER: SEND play check FOR A FULL DIAGNOSIS"] if ctx.is_owner else []
        await ctx.reply("ERROR", ["COULDN'T DOWNLOAD THIS SONG"] + lines + extra)
        await _react(ctx, "❌")
        return

    if sent["task"] is not None:
        await sent["task"]

    buf, ext = audio["buf"], audio["ext"]
    tmp_path = os.path.join(tempfile.gettempdir(), f"nexa-play-{ctx.msg_id or os.getpid()}.{ext}")
    with open(tmp_path, "wb") as f:
        f.write(buf)
    try:
        await ctx.send_media("audio", tmp_path, "")
    except Exception:
        _rm(tmp_path)
        raise
    asyncio.get_running_loop().call_later(180, _rm, tmp_path)

    await _react(ctx, "✅")
