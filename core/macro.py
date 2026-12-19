"""Macro data model, post-processing of raw recordings, and the on-disk library."""
import json
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from .hotkeys import MOD_VKS


@dataclass(slots=True)
class Event:
    t: float            # seconds since recording start
    kind: str           # key | btn | move | raw | wheel | hwheel
    vk: int = 0
    scan: int = 0
    ext: bool = False
    down: bool = False
    button: str = ""    # L R M X1 X2
    x: int = 0
    y: int = 0
    dx: int = 0
    dy: int = 0
    delta: int = 0
    cx: int = 0         # position inside the game window's client area...
    cy: int = 0
    cw: int = 0         # ...and that client area's size (0 = not recorded)
    ch: int = 0

    def to_json(self):
        d = {"t": round(self.t, 7), "kind": self.kind}
        for f in fields(self)[2:]:
            v = getattr(self, f.name)
            if v != f.default:
                d[f.name] = v
        return d


_EVENT_KEYS = {f.name for f in fields(Event)}


@dataclass
class Macro:
    name: str
    events: list = field(default_factory=list)
    created: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    speed: float = 1.0          # 0 = instant
    loops: int = 1              # 0 = infinite
    loop_delay_ms: int = 0
    mouse_mode: str = "relative"  # relative (games) | absolute (desktop)
    target: dict | None = None    # {exe, title}: play into this window in the background
    chain: dict | None = None     # {template, steps, pos}: see core/chain.py
    path: Path | None = None

    @property
    def duration(self):
        return self.events[-1].t if self.events else 0.0

    def stats(self):
        keys = sum(1 for e in self.events if e.kind == "key" and e.down)
        clicks = sum(1 for e in self.events if e.kind == "btn" and e.down)
        return keys, clicks

    def to_json(self):
        return {"name": self.name, "created": self.created, "speed": self.speed, "loops": self.loops,
                "loop_delay_ms": self.loop_delay_ms, "mouse_mode": self.mouse_mode, "target": self.target, "chain": self.chain,
                "events": [e.to_json() for e in self.events]}

    @staticmethod
    def from_json(d, path=None):
        events = [Event(**{k: v for k, v in e.items() if k in _EVENT_KEYS}) for e in d.get("events", [])]
        return Macro(name=d.get("name", "Untitled"), events=events,
                     created=d.get("created", datetime.now().isoformat(timespec="seconds")),
                     speed=float(d.get("speed", 1.0)), loops=int(d.get("loops", 1)),
                     loop_delay_ms=int(d.get("loop_delay_ms", 0)),
                     mouse_mode=d.get("mouse_mode", "relative"), target=d.get("target"), chain=d.get("chain"), path=path)

    def copy(self, name):
        m = Macro.from_json(self.to_json())
        m.name = name
        m.created = datetime.now().isoformat(timespec="seconds")
        return m


def _client(vals):
    return dict(zip(("cx", "cy", "cw", "ch"), vals)) if len(vals) == 4 else {}


def events_from_raw(raw, trim_ui_click=False):
    """Turn the hook thread's tuples into Events and tidy the edges of the recording."""
    events = []
    for r in raw:
        k = r[0]
        if k == "key":
            events.append(Event(r[1], "key", vk=r[2], scan=r[3], ext=bool(r[4]), down=r[5]))
        elif k == "btn":
            events.append(Event(r[1], "btn", button=r[2], down=r[3], x=r[4], y=r[5], **_client(r[6:])))
        elif k == "move":
            events.append(Event(r[1], "move", x=r[2], y=r[3], **_client(r[4:])))
        elif k == "raw":
            events.append(Event(r[1], "raw", dx=r[2], dy=r[3]))
        elif k in ("wheel", "hwheel"):
            events.append(Event(r[1], k, delta=r[2], x=r[3], y=r[4], **_client(r[5:])))
    events.sort(key=lambda e: e.t)

    # Recording stopped by clicking our own button: drop that click.
    if trim_ui_click:
        for i in range(len(events) - 1, -1, -1):
            e = events[i]
            if e.kind == "btn" and e.button == "L" and e.down:
                del events[i:]
                break

    # Key-ups whose key-down happened before recording started.
    held, cleaned = set(), []
    for e in events:
        if e.kind == "key":
            kid = (e.vk, e.ext)
            if e.down:
                held.add(kid)
            elif kid not in held:
                continue
            else:
                held.discard(kid)
        cleaned.append(e)

    # Modifiers still held at the end were part of the stop hotkey combo.
    for i in range(len(cleaned) - 1, -1, -1):
        e = cleaned[i]
        if e.kind == "key" and e.down and e.vk in MOD_VKS and (e.vk, e.ext) in held:
            held.discard((e.vk, e.ext))
            del cleaned[i]
    return cleaned


class Library:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def load_all(self):
        macros = []
        for p in self.folder.glob("*.json"):
            try:
                macros.append(Macro.from_json(json.loads(p.read_text(encoding="utf-8")), p))
            except Exception as exc:  # a corrupt file shouldn't take the whole library down
                print(f"Skipping {p.name}: {exc}")
        macros.sort(key=lambda m: m.created)
        return macros

    def _path_for(self, name, current=None):
        slug = re.sub(r"[^\w\- ]+", "", name).strip() or "macro"
        p, n = self.folder / f"{slug}.json", 2
        while p.exists() and p != current:
            p, n = self.folder / f"{slug} ({n}).json", n + 1
        return p

    def save(self, macro):
        if macro.path is None:
            macro.path = self._path_for(macro.name)
        macro.path.write_text(json.dumps(macro.to_json(), separators=(",", ":")), encoding="utf-8")

    def rename(self, macro, name):
        old = macro.path
        macro.name = name
        macro.path = self._path_for(name, current=old)
        self.save(macro)
        if old and old != macro.path and old.exists():
            old.unlink()

    def delete(self, macro):
        if macro.path and macro.path.exists():
            macro.path.unlink()

    def import_file(self, path):
        m = Macro.from_json(json.loads(Path(path).read_text(encoding="utf-8")))
        self.save(m)
        return m

    @staticmethod
    def export_file(macro, path):
        Path(path).write_text(json.dumps(macro.to_json(), indent=1), encoding="utf-8")


class Settings(dict):
    DEFAULTS = {"hotkeys": None, "record_moves": True, "overlay": True, "on_top": False,
                "tray": False, "last_macro": None, "chain_macro": None}

    def __init__(self, path):
        super().__init__(self.DEFAULTS)
        self.path = Path(path)
        try:
            self.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def save(self):
        self.path.write_text(json.dumps(self, indent=1), encoding="utf-8")
