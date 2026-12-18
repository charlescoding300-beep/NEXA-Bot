"""Fast, resilient HTTP for commands: one shared keep-alive pool, hard timeout,
retries with exponential backoff + jitter. Use via ctx.http / ctx.net."""
import asyncio
import random

import aiohttp

from lib import ui


def make_session():
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(
        limit=100, ttl_dns_cache=300, keepalive_timeout=30))


async def fetch(http, url, *, method="GET", retries=3, timeout=15, backoff=0.5, max_backoff=6, **kw):
    last = None
    for attempt in range(retries + 1):
        try:
            r = await http.request(method, url, timeout=aiohttp.ClientTimeout(total=timeout), **kw)
            if r.status >= 500 and attempt < retries:
                r.close()
                raise RuntimeError(f"HTTP {r.status}")
            return r
        except Exception as e:
            last = e
            if attempt == retries:
                break
            delay = min(backoff * 2 ** attempt, max_backoff) + random.random() * 0.2
            ui.warn("Network retry", [url.split("?")[0][:60], f"attempt {attempt + 1}/{retries + 1} failed: {e}", f"retrying in {delay:.1f}s"])
            await asyncio.sleep(delay)
    raise last


async def fetch_json(http, url, **kw):
    async with await fetch(http, url, **kw) as r:
        return await r.json(content_type=None)


async def fetch_bytes(http, url, **kw):
    async with await fetch(http, url, **kw) as r:
        return await r.read()
