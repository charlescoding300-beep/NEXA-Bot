"""One SessionExecutor per WhatsApp session. Every sender gets a private lane."""
import asyncio
import time


class SessionExecutor:
    def __init__(self, name, quick=4, heavy=3, queue_max=2000, total=64):
        self.name = name
        self._quick_n = max(1, int(quick))
        self._lanes = {}
        self._total = asyncio.Semaphore(total)
        self._heavy = asyncio.Semaphore(heavy)
        self.queue_max = queue_max
        self.pending = self.running = 0
        self.done = self.failed = self.dropped = self.timeouts = 0
        self.total_ms = 0.0

    def _lane(self, key):
        lane = self._lanes.get(key)
        if lane is None:
            if len(self._lanes) >= 5000:
                self._lanes.pop(next(iter(self._lanes)))
            lane = self._lanes[key] = asyncio.Semaphore(self._quick_n)
        return lane

    async def submit(self, fn, *, heavy=False, timeout=None, on_drop=None, key=None):
        if self.pending >= self.queue_max:
            self.dropped += 1
            if on_drop:
                await on_drop("queue_full")
            return
        self.pending += 1
        try:
            if heavy:
                await self._run(self._heavy, None, fn, timeout, on_drop)
            else:
                await self._run(self._lane(key), self._total, fn, timeout, on_drop)
        finally:
            self.pending -= 1

    async def _run(self, lane, total, fn, timeout, on_drop):
        async with lane:
            if total is not None:
                await total.acquire()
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
                if total is not None:
                    total.release()

    def stats(self):
        avg = self.total_ms / max(1, self.done + self.failed + self.timeouts)
        return (f"run {self.running} / queued {self.pending - self.running} | "
                f"done {self.done} fail {self.failed} timeout {self.timeouts} drop {self.dropped} | avg {avg:.0f}ms")
