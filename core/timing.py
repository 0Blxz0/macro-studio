"""High-precision waiting.

Python 3.11+ ``time.sleep`` already uses a high-resolution waitable timer on
Windows, so we sleep coarsely until ~1.5 ms before the deadline and then spin on
QueryPerformanceCounter (``perf_counter``). ``sleep(0)`` inside the spin releases
the GIL so the hook thread is never starved while we wait.
"""
import time
from time import perf_counter

SPIN_WINDOW = 0.0015
MAX_CHUNK = 0.05  # keep waits short so a stop request is noticed quickly


def wait_until(target, stop=None):
    """Block until perf_counter() >= target. Returns False if `stop` was set first."""
    while True:
        remaining = target - perf_counter()
        if remaining <= 0:
            return True
        if stop is not None and stop.is_set():
            return False
        if remaining > SPIN_WINDOW:
            time.sleep(min(remaining - SPIN_WINDOW, MAX_CHUNK))
        else:
            while perf_counter() < target:
                time.sleep(0)
            return True


def _selftest(n=1000):
    import random
    import statistics
    try:
        from core import winapi
    except ImportError:
        import winapi
    winapi.timeBeginPeriod(1)
    winapi.SetThreadPriority(winapi.GetCurrentThread(), winapi.THREAD_PRIORITY_TIME_CRITICAL)
    random.seed(1)
    offsets, t = [], 0.0
    for _ in range(n):
        t += random.uniform(0.0, 0.005)
        offsets.append(t)
    start = perf_counter() + 0.05
    late = []
    for off in offsets:
        target = start + off
        wait_until(target)
        late.append((perf_counter() - target) * 1000)
    winapi.timeEndPeriod(1)
    late.sort()
    print(f"{n} events over {offsets[-1]:.2f}s")
    print(f"lateness  mean {statistics.mean(late):.4f} ms   p99 {late[int(n * .99)]:.4f} ms   "
          f"max {late[-1]:.4f} ms")
    return late[-1]


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        worst = _selftest()
        sys.exit(0 if worst < 0.5 else 1)
