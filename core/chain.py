"""Chains: one recording replayed step by step, each step typing a different character
wherever the recording typed the template character (e.g. "A" -> 2, 3, … a, A, B … Z)."""
from collections import Counter
from dataclasses import replace

from . import winapi as w
from .macro import Event

SHIFT_VKS = {0x10, 0xA0, 0xA1}
COMBO_VKS = {0x11, 0xA2, 0xA3, 0x12, 0xA4, 0xA5, 0x5B, 0x5C}  # Ctrl / Alt / Win: shortcuts, not typing


def _typed_presses(events):
    """Indices of key-downs that type a character (not part of a Ctrl/Alt/Win shortcut),
    each with whether Shift was held."""
    held, shift, found = set(), False, []
    for i, e in enumerate(events):
        if e.kind != "key":
            continue
        if e.vk in COMBO_VKS:
            (held.add if e.down else held.discard)(e.vk)
        elif e.vk in SHIFT_VKS:
            shift = e.down
        elif e.down and not held and (0x30 <= e.vk <= 0x39 or 0x41 <= e.vk <= 0x5A):
            found.append((i, shift))
    return found
ALLOWED = set("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
DEFAULT_STEPS = "234567890a" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def char_key(c):
    """Character -> (vk, scan, needs shift) on a standard layout."""
    if c not in ALLOWED:
        raise ValueError(f"Chains can type letters and digits only, not {c!r}")
    vk = ord(c.upper())
    return vk, w.MapVirtualKeyW(vk, 0), c.isupper()


def detect_template(events):
    """The letter/digit typed most often in the recording, as typed (Shift = upper case)."""
    counts = Counter()
    for i, shift in _typed_presses(events):
        ch = chr(events[i].vk)
        counts[ch if shift or ch.isdigit() else ch.lower()] += 1
    return counts.most_common(1)[0][0] if counts else None


def apply_step(events, template, ch):
    """Copy of `events` with every press of `template` replaced by `ch`, adding or
    removing the Shift that wraps it so the right case comes out."""
    t_vk = ord(template.upper())
    vk, scan, shift = char_key(ch)
    keys = [i for i, e in enumerate(events) if e.kind == "key"]
    typed = {i for i, _ in _typed_presses(events)}
    swap, drop, extra = set(), set(), []

    for pos, i in enumerate(keys):
        e = events[i]
        if e.vk != t_vk or i not in typed:
            continue
        later = keys[pos + 1:]
        up = next((j for j in later if events[j].vk == t_vk and not events[j].down), None)
        swap.add(i)
        if up is not None:
            swap.add(up)
        # a Shift pressed right before this key (nothing else in between) belongs to it
        shift_down = None
        if pos and events[keys[pos - 1]].vk in SHIFT_VKS and events[keys[pos - 1]].down:
            shift_down = keys[pos - 1]
        if shift_down is not None and not shift:
            s_vk = events[shift_down].vk
            shift_up = next((j for j in later if events[j].vk == s_vk and not events[j].down), None)
            drop.add(shift_down)
            if shift_up is not None:
                drop.add(shift_up)
        elif shift_down is None and shift:
            lshift = w.MapVirtualKeyW(0xA0, 0)
            end = events[up].t if up is not None else e.t
            extra.append(Event(max(0.0, e.t - 0.03), "key", vk=0xA0, scan=lshift, down=True))
            extra.append(Event(end + 0.03, "key", vk=0xA0, scan=lshift, down=False))

    out = []
    for i, e in enumerate(events):
        if i in drop:
            continue
        out.append(replace(e, vk=vk, scan=scan, ext=False) if i in swap else e)
    if extra:
        out.extend(extra)
        out.sort(key=lambda e: e.t)
    return out


def typed_text(events):
    """What a key sequence would type (letters/digits with Shift), for checks and previews."""
    text = []
    for i, shift in _typed_presses(events):
        ch = chr(events[i].vk)
        text.append(ch if ch.isdigit() or shift else ch.lower())
    return "".join(text)
