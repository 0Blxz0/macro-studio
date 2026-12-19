"""Print a macro's events (everything except mouse movement), one per line."""
import json
import sys
from collections import Counter

from core.hotkeys import key_name

d = json.load(open(sys.argv[1], encoding="utf-8"))
ev = d["events"]
print({k: v for k, v in d.items() if k != "events"})
print("events", len(ev), "kinds", dict(Counter(e["kind"] for e in ev)))
for i, e in enumerate(ev):
    k = e["kind"]
    if k in ("move", "raw"):
        continue
    state = "DOWN" if e.get("down") else "up"
    if k == "key":
        desc = f"{key_name(e.get('vk', 0), e.get('scan', 0), e.get('ext', False))}  vk={e.get('vk')} scan={e.get('scan')} {state}"
    elif k == "btn":
        desc = f"btn {e.get('button')} {state} at ({e.get('x')},{e.get('y')}) client=({e.get('cx')},{e.get('cy')})"
    else:
        desc = f"{k} {e.get('delta')} at ({e.get('x')},{e.get('y')})"
    print(f"{i:6d}  t={e['t']:8.3f}  {desc}")
