import asyncio
import os
import shutil
import tempfile

name = "as"
aliases = ["soundsticker"]
category = "utility"
description = "Video to WhatsApp sound sticker (animated sticker with tap-to-play sound)"
heavy = True
timeout = 260



def T(t):
    try:
        open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "soundsticker.log"), "a").write("PY " + t + "\n")
    except Exception:
        pass


async def has_audio(sh, path):
    code, out, _ = await sh("ffprobe", "-v", "error", "-select_streams", "a:0",
                            "-show_entries", "stream=codec_type", "-of", "csv=p=0", path, timeout=20)
    return "audio" in out


async def run(ctx):
    T('run called')
    st = ctx.core.commands.get("sticker")
    if not st:
        await ctx.reply("ERROR", ["STICKER COMMAND IS MISSING"])
        return
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        await ctx.reply("ERROR", ["INSTALL IT: pkg install ffmpeg"])
        return
    await ctx.react("⏳")
    src, err = await st.fetch(ctx)
    T('fetch done: src=' + str(bool(src)) + ' err=' + str(err))
    if not src:
        await ctx.react("❌")
        await ctx.reply("ERROR", ["FILE IS TOO BIG, MAX 15 MB"] if err and "large" in err else ["COULD NOT GET THE VIDEO: " + str(err or "no data")[:40]])
        return
    tag = f"nexa_as_{os.getpid()}_{id(ctx)}"
    tmp = tempfile.gettempdir()
    mp4 = os.path.join(tmp, tag + ".mp4")
    webp = os.path.join(tmp, tag + ".webp")
    ogg = os.path.join(tmp, tag + ".ogg")
    try:
        if not await st.is_animated(src):
            await ctx.react("❌")
            await ctx.reply("ERROR", ["THIS IS NOT A MOVING VIDEO / GIF"])
            return
        T('is animated ok')
        shutil.copyfile(src, mp4)

        # 1) the real thing: a native sound sticker (speaker icon)
        try:
            res = await ctx.core.request(ctx._out({"type": "soundsticker", "path": mp4, "jid": ctx.jid,
                                     "pack": st.PACK_NAME, "author": st.PACK_AUTHOR}), timeout=240)
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        T('driver replied: ' + repr(res))
        if res.get("ok"):
            await ctx.react("🔊")
            return
        print(f"[as] sound sticker failed, using fallback: {str(res.get('error'))[:100]}", flush=True)
        try:
            open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "soundsticker.log"), "a").write("PY side failed: " + repr(res) + "\n")
        except Exception:
            pass
        await ctx.reply("DEBUG", ["SS FAILED: " + str(res.get("error"))[:50]])

        # 2) fallback: normal animated sticker + the sound as a voice note
        ok, reason = await st.convert(src, webp, True)
        if not ok:
            await ctx.react("❌")
            await ctx.reply("ERROR", [reason[:60] or "TOO BIG, USE A SHORTER VIDEO"])
            return
        st.add_exif(webp, st.PACK_NAME, st.PACK_AUTHOR, st.PACK_EMOJI)
        sound = False
        if await has_audio(st.sh, src):
            code, _, _ = await st.sh("ffmpeg", "-y", "-v", "error", "-i", src, "-t", str(st.MAX_SECONDS), "-vn",
                                     "-c:a", "libopus", "-b:a", "32k", "-ar", "48000", "-ac", "1", "-f", "ogg", ogg,
                                     timeout=60)
            sound = code == 0 and os.path.exists(ogg) and os.path.getsize(ogg) > 0
        await ctx.send_media("sticker", webp)
        if sound:
            await ctx.core.send(ctx._out({"type": "send", "content": {
                "audio": {"url": ogg}, "ptt": True, "mimetype": "audio/ogg; codecs=opus"}}))
            await ctx.react("🔊")
        else:
            await ctx.react("👾")
            await ctx.reply("NO SOUND", ["THIS VIDEO HAS NO AUDIO"])
        loop = asyncio.get_running_loop()
        loop.call_later(180, st.remove, webp)
        loop.call_later(180, st.remove, ogg)
    except asyncio.TimeoutError:
        await ctx.react("❌")
        await ctx.reply("TIMEOUT", ["THE FILE IS TOO HEAVY"])
    except Exception as e:
        await ctx.react("❌")
        await ctx.reply("ERROR", [str(e)[:60] or "COULD NOT READ THIS FILE"])
    finally:
        st.remove(src)
        st.remove(mp4)
