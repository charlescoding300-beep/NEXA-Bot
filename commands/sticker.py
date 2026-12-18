import asyncio
import json
import os
import shutil
import struct
import tempfile

name = "sticker"
aliases = ["s", "stiker"]
category = "utility"
description = "Turn an image, gif or video into a sticker (.s works too)"
heavy = True

SIZE = 512
MAX_STATIC = 100 * 1024
MAX_ANIM = 500 * 1024
MAX_SECONDS = 8
STATIC_TRIES = [92, 82, 70, 55, 40, 28]
ANIM_TRIES = [(20, 62), (18, 52), (15, 42), (12, 32), (10, 22), (8, 12)]   # (fps, quality)
PACK_NAME = "NEXA"
PACK_AUTHOR = ""
PACK_EMOJI = "👾"
EMBED_EXIF = True      # if stickers ever show blank again, set this to False


def fit(flags):
    return (f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease:flags={flags},"
            f"format=rgba,pad={SIZE}:{SIZE}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,format=yuva420p")


async def sh(*args, timeout):
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode, out.decode("utf-8", "ignore"), err.decode("utf-8", "ignore")


_ENCODERS = {}


async def has_encoder(enc):
    if enc not in _ENCODERS:
        _, out, _ = await sh("ffmpeg", "-hide_banner", "-encoders", timeout=15)
        _ENCODERS[enc] = enc in out
    return _ENCODERS[enc]


async def is_animated(path):
    _, out, _ = await sh("ffprobe", "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=nb_frames:format=duration", "-of", "default=nw=1", path, timeout=20)
    info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    try:
        return int(info.get("nb_frames", "")) > 1
    except ValueError:
        try:
            return float(info.get("duration", "0")) > 0.5
        except ValueError:
            return False


def last_line(err, fallback):
    err = err.strip()
    return err.splitlines()[-1] if err else fallback


async def convert(src, dst, animated):
    last = ""
    if animated:
        enc = "libwebp_anim" if await has_encoder("libwebp_anim") else ("libwebp" if await has_encoder("libwebp") else None)
        if not enc:
            return False, "ffmpeg has no webp encoder (pkg install ffmpeg libwebp)"
        for fps, quality in ANIM_TRIES:
            code, _, err = await sh("ffmpeg", "-y", "-v", "error", "-i", src, "-t", str(MAX_SECONDS), "-an",
                                    "-vf", f"fps={fps},{fit('bicubic')}", "-c:v", enc, "-loop", "0",
                                    "-q:v", str(quality), "-compression_level", "3", "-preset", "default",
                                    dst, timeout=150)
            if code == 0 and os.path.exists(dst) and os.path.getsize(dst) <= MAX_ANIM:
                return True, ""
            last = last_line(err, last)
        return False, last or "file still too big after every attempt"
    if not await has_encoder("libwebp"):
        return False, "ffmpeg has no libwebp encoder (pkg install ffmpeg libwebp)"
    for quality in STATIC_TRIES:
        code, _, err = await sh("ffmpeg", "-y", "-v", "error", "-i", src, "-frames:v", "1", "-an",
                                "-vf", fit("lanczos"), "-c:v", "libwebp", "-q:v", str(quality),
                                "-compression_level", "4", dst, timeout=60)
        if code == 0 and os.path.exists(dst) and os.path.getsize(dst) <= MAX_STATIC:
            return True, ""
        last = last_line(err, last)
    return False, last or "file still too big after every attempt"


# pack name / author / emoji in the exact EXIF layout WhatsApp reads
def build_exif(pack_name, author, emoji):
    payload = json.dumps({"sticker-pack-id": "nexa", "sticker-pack-name": pack_name,
                          "sticker-pack-publisher": author, "emojis": [emoji]},
                         separators=(",", ":")).encode()
    exif = bytearray(b"\x49\x49\x2a\x00\x08\x00\x00\x00\x01\x00\x41\x57\x07\x00")
    exif += struct.pack("<I", len(payload))
    exif += b"\x16\x00\x00\x00"
    exif += payload
    return bytes(exif)


def add_exif(path, pack_name, author, emoji):
    data = bytearray(open(path, "rb").read())
    if data[0:4] != b"RIFF" or data[8:12] != b"WEBP" or data[12:16] != b"VP8X":
        return False
    exif = build_exif(pack_name, author, emoji)
    chunk = b"EXIF" + struct.pack("<I", len(exif)) + exif + (b"\x00" if len(exif) % 2 else b"")
    data[20] |= 0x08
    data += chunk
    struct.pack_into("<I", data, 4, len(data) - 8)
    with open(path, "wb") as f:
        f.write(data)
    return True


async def decodes(path):
    try:
        code, _, _ = await sh("ffmpeg", "-v", "error", "-i", path, "-frames:v", "1", "-f", "null", "-", timeout=30)
        return code == 0
    except Exception:
        return False


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


async def fetch(ctx):
    ids = [i for i in (ctx.ev.get("quotedId"), ctx.msg_id) if i]
    last = None
    for mid in ids:
        try:
            res = await ctx.request({"type": "media", "quoted": mid})
        except Exception:
            continue
        if res.get("ok") and res.get("data"):
            return res["data"], None
        last = res.get("error")
    return None, last


async def run(ctx):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        await ctx.reply("ERROR", ["INSTALL IT: pkg install ffmpeg"])
        return
    await ctx.react("⏳")
    src, err = await fetch(ctx)
    if not src:
        await ctx.react("❌")
        await ctx.reply("ERROR", ["FILE IS TOO BIG, MAX 15 MB"] if err and "large" in err else ["REPLY TO AN IMAGE OR VIDEO WITH .S"])
        return
    dst = os.path.join(tempfile.gettempdir(), f"nexa_stk_{os.getpid()}_{id(ctx)}.webp")
    animated = False
    ok, reason = False, ""
    try:
        animated = await is_animated(src)
        await ctx.reply("CONVERTING", ["MOVING VIDEO / GIF TO STICKER" if animated else "STATIC IMAGE TO STICKER"])
        ok, reason = await convert(src, dst, animated)
        if ok and EMBED_EXIF:
            shutil.copyfile(dst, dst + ".bak")
            try:
                add_exif(dst, PACK_NAME, PACK_AUTHOR, PACK_EMOJI)
                if not await decodes(dst):
                    shutil.copyfile(dst + ".bak", dst)
            except Exception:
                shutil.copyfile(dst + ".bak", dst)
            finally:
                remove(dst + ".bak")
    except asyncio.TimeoutError:
        await ctx.react("❌")
        await ctx.reply("TIMEOUT", ["THE FILE IS TOO HEAVY"])
        remove(dst)
        return
    except Exception as e:
        await ctx.react("❌")
        await ctx.reply("ERROR", [str(e)[:60] or "COULD NOT READ THIS FILE"])
        remove(dst)
        return
    finally:
        remove(src)
    if not ok:
        await ctx.react("❌")
        await ctx.reply("ERROR", [reason[:60] or ("TOO BIG, USE A SHORTER VIDEO" if animated else "TOO BIG, USE A SMALLER PICTURE")])
        remove(dst)
        return
    await ctx.send_media("sticker", dst)
    await ctx.react("👾")
    asyncio.get_running_loop().call_later(180, remove, dst)
