"""Hotkey bindings: matching, naming and (de)serialisation."""
import ctypes
from dataclasses import dataclass

from . import winapi

# Modifier virtual-key codes -> display name
MOD_VKS = {0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift",
           0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
           0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt",
           0x5B: "Win", 0x5C: "Win"}
MOD_ORDER = ("Ctrl", "Alt", "Shift", "Win")

VK_ESCAPE = 0x1B
VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2 = 0x04, 0x05, 0x06
MOUSE_VK_NAMES = {VK_MBUTTON: "Mouse Middle", VK_XBUTTON1: "Mouse 4", VK_XBUTTON2: "Mouse 5"}

ACTIONS = ("record", "play", "stop", "chain")
ACTION_LABELS = {"record": "Start / stop recording", "play": "Play / stop playback",
                 "stop": "Stop everything", "chain": "Run next chain step"}

_name_cache = {}


def key_name(vk, scan=0, ext=False):
    if vk in MOUSE_VK_NAMES:
        return MOUSE_VK_NAMES[vk]
    k = (vk, scan, bool(ext))
    if k in _name_cache:
        return _name_cache[k]
    if not scan:
        scan = winapi.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
    buf = ctypes.create_unicode_buffer(64)
    n = winapi.GetKeyNameTextW((scan << 16) | (int(bool(ext)) << 24), buf, 64)
    name = buf.value if n else f"VK {vk:#04x}"
    _name_cache[k] = name
    return name


@dataclass(frozen=True)
class Hotkey:
    vk: int
    mods: tuple  # subset of MOD_ORDER, in that order
    name: str

    @property
    def label(self):
        return "+".join((*self.mods, self.name))

    def to_json(self):
        return {"vk": self.vk, "mods": list(self.mods), "name": self.name}

    @staticmethod
    def from_json(d):
        return Hotkey(int(d["vk"]), tuple(m for m in MOD_ORDER if m in d.get("mods", [])), d["name"])


DEFAULTS = {"record": Hotkey(0x78, (), "F9"),
            "play": Hotkey(0x79, (), "F10"),
            "stop": Hotkey(0x7A, (), "F11"),
            "chain": Hotkey(0x77, (), "F8")}


class HotkeyManager:
    def __init__(self):
        self.bindings = dict(DEFAULTS)

    def match(self, vk, mods):
        for action, hk in self.bindings.items():
            if hk and hk.vk == vk and hk.mods == mods:
                return action
        return None

    def bind(self, action, hotkey):
        """Assign `hotkey` to `action`, unbinding it from any other action."""
        if hotkey:
            for other, hk in self.bindings.items():
                if other != action and hk == hotkey:
                    self.bindings[other] = None
        self.bindings[action] = hotkey

    def label(self, action):
        hk = self.bindings.get(action)
        return hk.label if hk else "Unbound"

    def to_json(self):
        return {a: (hk.to_json() if hk else None) for a, hk in self.bindings.items()}

    def load(self, data):
        if not data:
            return
        for a in ACTIONS:
            if a in data:
                self.bindings[a] = Hotkey.from_json(data[a]) if data[a] else None
