import asyncio
import os
import tempfile
import time

name = "toimg"
aliases = ["toimage"]
category = "utility"
description = "Convert a replied-to video or sticker to a static image"

TMP = os.path.join(tempfile.gettempdir(), "nexa_toimg")
os.makedirs(TMP, exist_ok=True)


def pillow_png(src, dst):
    from PIL import Image
    im = Image.open(src)
    im.seek(0)
    im.convert("RGBA").save(dst, "PNG")


async def ffmpeg_png(src, dst):
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", src, "-frames:v", "1",
            "-vf", "scale=512:512:force_original_aspect_ratio=decrease",
            "-threads", "1", dst,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        raise RuntimeError("ffmpeg missing")
    try:
        await asyncio.wait_for(proc.communicate(), 30)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("timeout")
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed")


def cleanup(path):
    try:
        os.remove(path)
    except OSError:
        pass


def friendly(err):
    e = str(err).lower()
    if "view-once" in e or "view once" in e:
        return "SORRY BABE, I CAN'T DO VIEW-ONCE ONES 🎀"
    if "too large" in e:
        return "THAT ONE'S TOO BIG FOR ME HUN 💔"
    if "no image or video" in e or "reply to" in e:
        return "OOPSIE BABE 💕 REPLY TO A STICKER OR VIDEO FIRST"
    if "ffmpeg missing" in e:
        return "I'M MISSING FFMPEG BABE, TELL MY OWNER 💔"
    return "SOMETHING WENT WRONG, TRY AGAIN BABE 💔"


async def run(ctx):
    try:
        res = await ctx.request({"type": "media"})
    except Exception:
        res = {}
    src = res.get("data") if res.get("ok") else None
    if not src:
        await ctx.reply("OOPS", [friendly(res.get("error") or "reply to")])
        return

    await ctx.react("💖")
    dst = os.path.join(TMP, f"out_{int(time.time() * 1000)}.png")
    try:
        try:
            await asyncio.to_thread(pillow_png, src, dst)
        except Exception:
            await ffmpeg_png(src, dst)
        await ctx.send_media("image", dst, "✨ HERE'S YOUR PICTURE, BABE 💖")
    except Exception as e:
        await ctx.reply("OH NO", [friendly(e) if "ffmpeg missing" in str(e) else "I COULDN'T CONVERT THAT ONE BABE 💔"])
    finally:
        cleanup(src)
        asyncio.get_running_loop().call_later(60, cleanup, dst)
