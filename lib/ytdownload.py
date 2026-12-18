"""
YouTube audio downloading for .play — used by commands/play.py

HOW IT DOWNLOADS (each step only runs if the one before failed):
  1) up to 5 community APIs, all asked AT ONCE — first real audio file wins
  2) yt-dlp on your own server (needs: yt-dlp, and ideally ffmpeg + cookies.txt)

ADD YOUR OWN MP3 API without editing code — in .env:
  YT_MP3_APIS=https://host-a/path?url={url}|https://host-b/path?link={url}
  YT_COOKIES=/path/cookies.txt   YTDLP_EXTRA=...   ALYA_API_KEY=your-own-key

FIXING yt-dlp's "Sign in to confirm you're not a bot":
  yt-dlp -U   ·   install Deno   ·   put a cookies.txt (exported from a logged-in
  browser) in the bot's root folder
"""
import asyncio
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

try:
    import aiohttp
except ImportError:
    aiohttp = None

HAS_AIOHTTP = aiohttp is not None
CHECK_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"   # "Me at the zoo" — always there


class YtDlpError(Exception):
    def __init__(self, stderr):
        super().__init__(stderr)
        self.stderr = stderr


class _NullSession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


def make_session():
    if aiohttp is None:
        return _NullSession()
    return aiohttp.ClientSession(headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/plain, */*"})


def fmt_duration(sec):
    if not sec:
        return None
    sec = int(sec)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def short_reason(e):
    if aiohttp and isinstance(e, aiohttp.ClientConnectorError):
        return "host not found (API is dead)"
    if aiohttp and isinstance(e, aiohttp.ClientResponseError):
        return f"HTTP {e.status}"
    if isinstance(e, asyncio.TimeoutError):
        return "timed out"
    msg = str(e).strip() or "unknown error"
    return re.sub(r"\s+", " ", msg)[:70]


def ytdlp_reason(e):
    if isinstance(e, FileNotFoundError):
        return "not installed on this server"
    t = f"{getattr(e, 'stderr', '')} {str(e)}"
    if re.search(r"not a bot|sign in to confirm", t, re.I):
        return "YouTube's bot check blocked this server (needs cookies.txt / Deno)"
    if re.search(r"javascript runtime|js.?runtime|deno", t, re.I):
        return "needs a JS runtime — install Deno"
    if re.search(r"ffmpeg|ffprobe", t, re.I):
        return "ffmpeg is missing"
    if re.search(r"http error 403|\b403\b", t, re.I):
        return "YouTube answered 403 (blocked)"
    if re.search(r"unavailable|private video|age.?restricted|confirm your age", t, re.I):
        return "video unavailable / age-restricted"
    if re.search(r"timed? ?out|timeout|killed", t, re.I):
        return "timed out"
    line = [s.strip() for s in t.split("\n") if s.strip()]
    line = line[-1] if line else "unknown error"
    return re.sub(r"^ERROR:\s*", "", line, flags=re.I)[:80]


def sniff_audio(b):
    if not b or len(b) < 10000:
        return None
    if b[0:3] == b"\x49\x44\x33":
        return ("mp3", "audio/mpeg")
    if b[0] == 0xFF and (b[1] & 0xE0) == 0xE0:
        return ("mp3", "audio/mpeg")
    if b[4:8] == b"ftyp":
        return ("m4a", "audio/mp4")
    if b[0:4] == b"OggS":
        return ("ogg", "audio/ogg; codecs=opus")
    if b[0:4] == b"\x1a\x45\xdf\xa3":
        return ("webm", "audio/webm")
    if b[0:4] == b"RIFF":
        return ("wav", "audio/wav")
    return None


async def fetch_audio(session, url):
    if session is None:
        raise RuntimeError("aiohttp not installed")
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=120)) as r:
        buf = await r.content.read(100 * 1024 * 1024 + 1)
    if len(buf) > 100 * 1024 * 1024:
        raise RuntimeError("file too large")
    kind = sniff_audio(buf)
    if not kind:
        raise RuntimeError(f"link didn't return audio ({len(buf)} bytes)")
    return buf, kind


# ── generic URL picker for custom APIs (any JSON shape) ──────────────────────
URL_SKIP_KEYS = re.compile(r"thumb|image|cover|poster|icon|avatar|banner", re.I)
URL_KEYS = ["download_url", "downloadUrl", "downloadURL", "dl", "dl_url", "url", "link", "audio", "mp3",
            "result", "data", "download", "media"]


def pick_url(node, depth=0):
    if node is None or depth > 4:
        return None
    if isinstance(node, str):
        return node if re.match(r"^https?://", node, re.I) else None
    if isinstance(node, list):
        for n in node:
            u = pick_url(n, depth + 1)
            if u:
                return u
        return None
    if isinstance(node, dict):
        for k in URL_KEYS:
            if k in node:
                u = pick_url(node[k], depth + 1)
                if u:
                    return u
        for k, v in node.items():
            if URL_SKIP_KEYS.search(k):
                continue
            u = pick_url(v, depth + 1)
            if u:
                return u
    return None


async def _get_json(session, url):
    if session is None:
        raise RuntimeError("aiohttp not installed")
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as r:
        if r.status >= 400:
            raise RuntimeError(f"HTTP {r.status}")
        return await r.json(content_type=None)


# ── the 4 community sources ───────────────────────────────────────────────────
async def _src_eliteprotech(session, url):
    d = await _get_json(session, f"https://eliteprotech-apis.zone.id/ytdown?url={quote(url)}&format=mp3")
    if d.get("success") and d.get("downloadURL"):
        return {"download": d["downloadURL"], "title": d.get("title")}
    raise RuntimeError("no download in response")


async def _src_yupra(session, url):
    d = await _get_json(session, f"https://api.yupra.my.id/api/downloader/ytmp3?url={quote(url)}")
    data = d.get("data") or {}
    if d.get("success") and data.get("download_url"):
        return {"download": data["download_url"], "title": data.get("title")}
    raise RuntimeError("no download in response")


async def _src_okatsu(session, url):
    d = await _get_json(session, f"https://okatsu-rolezapiiz.vercel.app/downloader/ytmp3?url={quote(url)}")
    if d.get("dl"):
        return {"download": d["dl"], "title": d.get("title")}
    raise RuntimeError("no download in response")


async def _src_alya(session, url):
    key = os.environ.get("ALYA_API_KEY", "G7I6X7")
    d = await _get_json(session, f"https://api.alyachan.pro/api/ytmp3?url={quote(url)}&apikey={key}")
    data = d.get("data") or {}
    if d.get("status") and data.get("url"):
        return {"download": data["url"], "title": data.get("title")}
    raise RuntimeError("no download in response")


async def _src_vreden(session, url):
    d = await _get_json(session, f"https://api.vreden.my.id/api/ytmp3?url={quote(url)}")
    result = d.get("result") or {}
    dl = (result.get("download") or {}).get("url")
    if d.get("status") and dl:
        return {"download": dl, "title": (result.get("metadata") or {}).get("title")}
    raise RuntimeError("no download in response")


SOURCES = [
    {"name": "EliteProTech", "get": _src_eliteprotech},
    {"name": "Yupra", "get": _src_yupra},
    {"name": "Okatsu", "get": _src_okatsu},
    {"name": "Alya", "get": _src_alya},
    {"name": "Vreden", "get": _src_vreden},
]


def custom_sources():
    out = []
    raw = os.environ.get("YT_MP3_APIS", "")
    for i, tpl in enumerate(s.strip() for s in raw.split("|") if s.strip()):
        if not re.match(r"^https?://", tpl, re.I):
            continue

        async def _get(session, url, _tpl=tpl):
            d = await _get_json(session, _tpl.replace("{url}", quote(url)))
            if isinstance(d, dict) and (d.get("status") is False or d.get("success") is False):
                raise RuntimeError(d.get("message") or d.get("error") or "API reported failure")
            link = pick_url(d)
            if not link:
                raise RuntimeError("no download in response")
            title = d.get("title") or (d.get("result") or {}).get("title") or (d.get("data") or {}).get("title")
            return {"download": link, "title": title}

        out.append({"name": f"custom-{i + 1}", "get": _get})
    return out


async def _safe_call(src, session, url):
    try:
        return None, await src["get"](session, url)
    except Exception as e:
        return e, None


async def download_via_apis(session, url, failures, deadline_s=35):
    sources = custom_sources() + SOURCES
    loop = asyncio.get_event_loop()
    tasks = {asyncio.create_task(_safe_call(src, session, url)): src for src in sources}
    deadline = loop.time() + deadline_s
    pending = set(tasks)
    while pending:
        remaining = max(0.0, deadline - loop.time())
        done, pending = await asyncio.wait(pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
        if not done:
            for t in pending:
                t.cancel()
                failures.append({"src": tasks[t]["name"], "reason": "no answer in time"})
            break
        for t in done:
            src = tasks[t]
            err, data = t.result()
            if err:
                failures.append({"src": src["name"], "reason": short_reason(err)})
                continue
            if data and data.get("download"):
                try:
                    buf, kind = await fetch_audio(session, data["download"])
                    return {"buf": buf, "ext": kind[0], "mime": kind[1], "title": data.get("title"), "via": src["name"]}
                except Exception as e:
                    failures.append({"src": src["name"], "reason": short_reason(e)})
    return None


# ── yt-dlp on this server ─────────────────────────────────────────────────────
def ytdlp_common_args():
    args = ["--no-playlist", "--no-warnings", "--force-ipv4"]
    candidates = [os.environ.get("YT_COOKIES"),
                  str(Path(__file__).resolve().parent.parent / "cookies.txt"),
                  str(Path.cwd() / "cookies.txt")]
    cookies = next((p for p in candidates if p and Path(p).exists()), None)
    if cookies:
        args += ["--cookies", cookies]
    extra = os.environ.get("YTDLP_EXTRA", "").strip()
    if extra:
        args += extra.split()
    return args


async def download_via_ytdlp(url):
    if not shutil.which("yt-dlp"):
        raise FileNotFoundError("yt-dlp not installed")
    workdir = tempfile.mkdtemp(prefix="nexa-play-")
    out = os.path.join(workdir, "audio.%(ext)s")
    try:
        # fast path first: grab the best audio stream AS-IS, no re-encoding.
        # This is the big speed win -- mp3 transcoding makes the phone's CPU do heavy
        # work for every single song, even though WhatsApp plays m4a/opus audio fine.
        args = ["yt-dlp", *ytdlp_common_args(), "-f", "bestaudio[ext=m4a]/bestaudio/best", "-o", out, url]
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await asyncio.wait_for(proc.communicate(), timeout=150)
        if proc.returncode != 0:
            # slow path: only transcode to mp3 if the fast remux-only attempt failed
            args2 = ["yt-dlp", *ytdlp_common_args(), "-x", "--audio-format", "mp3", "--audio-quality", "0", "-o", out, url]
            proc2 = await asyncio.create_subprocess_exec(*args2, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, err2 = await asyncio.wait_for(proc2.communicate(), timeout=150)
            if proc2.returncode != 0:
                raise YtDlpError(err2.decode(errors="ignore"))
        files = os.listdir(workdir)
        audio_file = next((f for f in files if re.search(r"\.(mp3|m4a|webm|ogg|opus|wav)$", f, re.I)), None)
        if not audio_file:
            raise RuntimeError("yt-dlp produced no audio file")
        with open(os.path.join(workdir, audio_file), "rb") as fh:
            buf = fh.read()
        kind = sniff_audio(buf)
        if not kind:
            raise RuntimeError("yt-dlp output is not audio")
        return {"buf": buf, "ext": kind[0], "mime": kind[1], "title": None, "via": "yt-dlp"}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
async def _ytdlp_probe(url):
    args = ["yt-dlp", *ytdlp_common_args(), "--simulate", url]
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(proc.communicate(), timeout=45)
    if proc.returncode != 0:
        raise YtDlpError(err.decode(errors="ignore"))


# ── resolving a query / link to a real video ─────────────────────────────────
async def _ytdlp_info(target):
    if not shutil.which("yt-dlp"):
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "yt-dlp", "--dump-json", "--no-playlist", "--no-warnings", "--skip-download", target,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
        if proc.returncode != 0 or not out:
            return None
        data = json.loads(out.decode().splitlines()[0])
        return {
            "title": data.get("title") or "YouTube Audio",
            "thumbnail": data.get("thumbnail"),
            "url": data.get("webpage_url") or data.get("original_url") or target,
            "duration": data.get("duration"),
        }
    except Exception:
        return None


async def _oembed_info(session, url):
    if session is None:
        return None
    try:
        async with session.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"},
                                timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status != 200:
                return None
            d = await r.json(content_type=None)
            return {"title": d.get("title") or "YouTube Audio", "thumbnail": d.get("thumbnail_url"),
                    "url": url, "duration": None}
    except Exception:
        return None


async def resolve_video(session, query):
    is_link = bool(re.search(r"youtube\.com|youtu\.be", query, re.I))
    if is_link:
        info = await _ytdlp_info(query)
        if not info:
            info = await _oembed_info(session, query)
        if not info:
            info = {"title": "YouTube Audio", "thumbnail": None, "url": query, "duration": None}
        return info
    if not shutil.which("yt-dlp"):
        return None
    return await _ytdlp_info(f"ytsearch1:{query}")


# ── .play check ────────────────────────────────────────────────────────────
async def _check_one(src, session):
    try:
        d = await asyncio.wait_for(src["get"](session, CHECK_URL), timeout=20)
        return f"✅ {src['name']}" + ("" if d.get("download") else " (no link)")
    except Exception as e:
        return f"❌ {src['name']} — {short_reason(e)}"


async def run_check(session):
    lines = ["🔎 *.play diagnostics*", "", "*Download APIs*"]
    sources = custom_sources() + SOURCES
    lines += await asyncio.gather(*[_check_one(s, session) for s in sources])
    lines += ["", "*This server*"]

    if not shutil.which("yt-dlp"):
        lines.append("❌ yt-dlp — not installed")
    else:
        try:
            proc = await asyncio.create_subprocess_exec("yt-dlp", "--version",
                                                          stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
            ver = out.decode().strip() or "ok"
        except Exception:
            ver = "ok"
        try:
            await _ytdlp_probe(CHECK_URL)
            lines.append(f"✅ yt-dlp {ver} — can reach YouTube")
        except Exception as e:
            lines.append(f"❌ yt-dlp {ver} — {ytdlp_reason(e)}")

    lines.append("✅ ffmpeg" if shutil.which("ffmpeg") else "➖ ffmpeg — not installed (needed for mp3 conversion)")
    cookies = next((p for p in [os.environ.get("YT_COOKIES"),
                                 str(Path(__file__).resolve().parent.parent / "cookies.txt"),
                                 str(Path.cwd() / "cookies.txt")] if p and Path(p).exists()), None)
    lines.append("✅ cookies.txt found" if cookies else "➖ cookies.txt — none")
    lines.append("✅ aiohttp installed" if HAS_AIOHTTP else "❌ aiohttp — not installed (pip install aiohttp --break-system-packages)")
    return "\n".join(lines)


# ── fast path: ONE yt-dlp call finds the song AND downloads it ──────────────
async def download_fast(target, on_info=None, timeout=150):
    if not shutil.which("yt-dlp"):
        raise FileNotFoundError("yt-dlp not installed")
    workdir = tempfile.mkdtemp(prefix="nexa-play-")
    out = os.path.join(workdir, "audio.%(ext)s")
    args = ["yt-dlp", *ytdlp_common_args(), "-q", "-f", "bestaudio[ext=m4a]/bestaudio/best",
            "--print", "before_dl:NEXAINFO\t%(title)s\t%(duration)s\t%(thumbnail)s\t%(webpage_url)s",
            "--no-simulate", "-o", out, target]
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    info = {}

    async def read_out():
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", "ignore").rstrip("\r\n")
            if text.startswith("NEXAINFO\t") and not info:
                p = (text.split("\t") + ["", "", "", ""])[1:5]
                try:
                    dur = float(p[1])
                except ValueError:
                    dur = None
                info.update({"title": p[0] or "YouTube Audio", "duration": dur,
                             "thumbnail": p[2] if p[2].startswith("http") else None, "url": p[3] or target})
                if on_info:
                    try:
                        on_info(dict(info))
                    except Exception:
                        pass

    try:
        try:
            _, err, _ = await asyncio.wait_for(asyncio.gather(read_out(), proc.stderr.read(), proc.wait()), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0:
            raise YtDlpError(err.decode(errors="ignore"))
        audio_file = next((f for f in os.listdir(workdir) if re.search(r"\.(mp3|m4a|webm|ogg|opus|wav)$", f, re.I)), None)
        if not audio_file:
            raise RuntimeError("yt-dlp produced no audio file")
        with open(os.path.join(workdir, audio_file), "rb") as fh:
            buf = fh.read()
        kind = sniff_audio(buf)
        if not kind:
            raise RuntimeError("yt-dlp output is not audio")
        return {"buf": buf, "ext": kind[0], "mime": kind[1], "title": info.get("title"), "via": "yt-dlp", "info": info}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
