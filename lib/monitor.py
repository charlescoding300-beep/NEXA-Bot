"""Host RAM detection + event-loop lag monitor (ported from the reference index)."""
import asyncio
import os
import time

from lib import ui


def total_ram_mb():
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1048576)
    except (ValueError, OSError, AttributeError):
        return 0


def rss_mb(pid=None):
    try:
        with open(f"/proc/{pid or 'self'}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    except Exception:
        return 0.0


class LoopMonitor:
    """If p99 is high, commands are slow because the single Python thread is saturated."""

    def __init__(self, warn_ms=120):
        self.warn_ms = warn_ms
        self.last = {"p50": 0.0, "p99": 0.0, "max": 0.0}
        self._warned = 0.0

    async def run(self):
        samples, window = [], time.monotonic()
        while True:
            t = time.perf_counter()
            await asyncio.sleep(0.02)
            samples.append(max(0.0, (time.perf_counter() - t - 0.02) * 1000))
            if time.monotonic() - window >= 10:
                samples.sort()
                n = len(samples)
                self.last = {"p50": round(samples[n // 2], 1),
                             "p99": round(samples[min(n - 1, int(n * 0.99))], 1),
                             "max": round(samples[-1], 1)}
                samples, window = [], time.monotonic()
                if self.last["p99"] > self.warn_ms and time.monotonic() - self._warned > 60:
                    self._warned = time.monotonic()
                    ui.warn("Event-loop lag", [f"p99 {self.last['p99']} ms, max {self.last['max']} ms",
                                               "The Python thread is saturated"])
