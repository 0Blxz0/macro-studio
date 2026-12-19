"""End-to-end check: play keystrokes with the Player, capture them with the InputHub
hooks, and compare recorded timing with the schedule. Uses F13 (does nothing on
normal keyboards) plus one tap of the record hotkey to check hotkey handling."""
import random
import statistics
import sys
import time

from core import winapi as w
from core.macro import Event, events_from_raw
from core.player import Player
from core.recorder import InputHub

VK_F13, VK_F9 = 0x7C, 0x78


def main():
    hub = InputHub()
    hub.accept_injected = True
    fired = []
    hub.on_hotkey = fired.append
    hub.start()

    scan13, scan9 = w.MapVirtualKeyW(VK_F13, 0), w.MapVirtualKeyW(VK_F9, 0)
    random.seed(7)
    events, t = [], 0.05
    for i in range(60):
        vk, scan = (VK_F9, scan9) if i == 30 else (VK_F13, scan13)
        events.append(Event(t, "key", vk=vk, scan=scan, down=True))
        t += random.uniform(0.004, 0.03)
        events.append(Event(t, "key", vk=vk, scan=scan, down=False))
        t += random.uniform(0.004, 0.03)

    hub.start_recording(record_moves=False)
    player = Player()
    player.play(events)
    while player.playing:
        time.sleep(0.01)
    time.sleep(0.05)
    rec = events_from_raw(hub.stop_recording())
    hub.stop()

    expected = [e for e in events if e.vk == VK_F13]
    keys = [e for e in rec if e.kind == "key"]
    got = [e for e in keys if e.vk == VK_F13]  # ignore anything typed by hand meanwhile
    swallowed = all(e.vk != VK_F9 for e in keys)
    ok = True
    print(f"hotkey fired: {fired}")
    ok &= fired == ["record"]
    print(f"expected {len(expected)} F13 events, recorded {len(got)} (hotkey F9 swallowed: {swallowed})")
    ok &= len(got) == len(expected) and swallowed
    if got:
        base_e, base_g = expected[0].t, got[0].t
        err = sorted(abs((g.t - base_g) - (e.t - base_e)) * 1000 for g, e in zip(got, expected))
        print(f"timing error vs schedule  mean {statistics.mean(err):.3f} ms   max {err[-1]:.3f} ms")
        ok &= err[-1] < 2.0
        ok &= all(g.down == e.down for g, e in zip(got, expected))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
