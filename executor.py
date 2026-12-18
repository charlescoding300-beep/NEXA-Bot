"""One SessionExecutor per WhatsApp session: its own lanes, queue limit and timeouts.
A slow or flooded bot can never hold up another bot (ported from the reference index)."""
import asyncio
import time


class SessionExecutor:
    def __init__(self, name, quick=16, heavy=3, queue_max=200):
        self.name = name
        self._quick = asyncio.Semaphore(quick)
        self._heavy = asyncio.Semaphore(heavy)
        self.queue_max = queue_max
        self.pending = self.running = 0
        self.done = self.failed = self.dropped = self.timeouts = 0
        self.total_ms = 0.0

    async def submit(self, fn, *, heavy=False, timeout=None, on_drop=None):
        if self.pending >= self.queue_max:
            self.dropped += 1
            if on_drop:
                await on_drop("queue_full")
            return
        self.pending += 1
        try:
            async with (self._heavy if heavy else self._quick):
                self.running += 1
                t0 = time.perf_counter()
                try:
                    if timeout:
                        await asyncio.wait_for(fn(), timeout)
                    else:
                        await fn()
                    self.done += 1
                except asyncio.TimeoutError:
                    self.timeouts += 1
                    if on_drop:
                        await on_drop("timeout")
                except Exception:
                    self.failed += 1
                    raise
                finally:
                    self.running -= 1
                    self.total_ms += (time.perf_counter() - t0) * 1000
        finally:
            self.pending -= 1

    def stats(self):
        avg = self.total_ms / max(1, self.done + self.failed + self.timeouts)
        return (f"run {self.running} / queued {self.pending - self.running} | "
                f"done {self.done} fail {self.failed} timeout {self.timeouts} drop {self.dropped} | avg {avg:.0f}ms")
