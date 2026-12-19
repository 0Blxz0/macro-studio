"""Precise playback.

Every event is scheduled against one fixed start time (start + t / speed), so
timing errors never accumulate. All INPUT structs are built before playback
starts; the hot loop only waits and calls SendInput.
"""
import threading
import traceback
from time import perf_counter

from . import winapi as w
from .timing import wait_until

_BTN_FLAGS = {"L": (w.MOUSEEVENTF_LEFTDOWN, w.MOUSEEVENTF_LEFTUP, 0),
              "R": (w.MOUSEEVENTF_RIGHTDOWN, w.MOUSEEVENTF_RIGHTUP, 0),
              "M": (w.MOUSEEVENTF_MIDDLEDOWN, w.MOUSEEVENTF_MIDDLEUP, 0),
              "X1": (w.MOUSEEVENTF_XDOWN, w.MOUSEEVENTF_XUP, 1),
              "X2": (w.MOUSEEVENTF_XDOWN, w.MOUSEEVENTF_XUP, 2)}


def _key_input(e, down):
    i = w.INPUT(type=w.INPUT_KEYBOARD)
    if e.scan:
        i.ki.wScan = e.scan
        i.ki.dwFlags = w.KEYEVENTF_SCANCODE
        if e.ext:
            i.ki.dwFlags |= w.KEYEVENTF_EXTENDEDKEY
    else:  # keys without a scan code (some media keys) fall back to the virtual-key code
        i.ki.wVk = e.vk
        if e.ext:
            i.ki.dwFlags |= w.KEYEVENTF_EXTENDEDKEY
    if not down:
        i.ki.dwFlags |= w.KEYEVENTF_KEYUP
    return i


def _mouse_input(flags, dx=0, dy=0, data=0):
    i = w.INPUT(type=w.INPUT_MOUSE)
    i.mi.dx, i.mi.dy, i.mi.mouseData, i.mi.dwFlags = dx, dy, data & 0xFFFFFFFF, flags
    return i


def build_steps(events, mouse_mode):
    """-> list of (t, INPUT array, count, held-state changes)."""
    vx, vy, vw, vh = w.virtual_screen()
    sx, sy = 65535 / max(vw - 1, 1), 65535 / max(vh - 1, 1)
    absolute = mouse_mode == "absolute"
    abs_flags = w.MOUSEEVENTF_MOVE | w.MOUSEEVENTF_ABSOLUTE | w.MOUSEEVENTF_VIRTUALDESK

    def abs_move(x, y):
        return _mouse_input(abs_flags, round((x - vx) * sx), round((y - vy) * sy))

    groups = []  # [t, [INPUT...], [changes...]]
    for e in events:
        inputs, changes = [], []
        if e.kind == "key":
            inputs.append(_key_input(e, e.down))
            changes.append((("k", e.scan or e.vk, e.ext), e.down, _key_input(e, False)))
        elif e.kind == "btn":
            fdown, fup, data = _BTN_FLAGS[e.button]
            if absolute:
                inputs.append(abs_move(e.x, e.y))
            inputs.append(_mouse_input(fdown if e.down else fup, data=data))
            changes.append((("b", e.button), e.down, _mouse_input(fup, data=data)))
        elif e.kind in ("wheel", "hwheel"):
            if absolute:
                inputs.append(abs_move(e.x, e.y))
            flag = w.MOUSEEVENTF_WHEEL if e.kind == "wheel" else w.MOUSEEVENTF_HWHEEL
            inputs.append(_mouse_input(flag, data=e.delta))
        elif e.kind == "move" and absolute:
            inputs.append(abs_move(e.x, e.y))
        elif e.kind == "raw" and not absolute:
            inputs.append(_mouse_input(w.MOUSEEVENTF_MOVE, e.dx, e.dy))
        if not inputs:
            continue
        if groups and groups[-1][0] == e.t:  # identical timestamps go out in one SendInput
            groups[-1][1].extend(inputs)
            groups[-1][2].extend(changes)
        else:
            groups.append([e.t, inputs, changes])

    steps = []
    for t, inputs, changes in groups:
        arr = (w.INPUT * len(inputs))(*inputs)
        steps.append((t, arr, len(inputs), changes))
    return steps


# ---- background playback: messages posted straight to one window -------------
_WM_MOUSEMOVE = w.WM_MOUSEMOVE
_POST_BTN = {"L": (w.WM_LBUTTONDOWN, w.WM_LBUTTONUP, 0x0001, 0),   # MK_LBUTTON
             "R": (w.WM_RBUTTONDOWN, w.WM_RBUTTONUP, 0x0002, 0),   # MK_RBUTTON
             "M": (w.WM_MBUTTONDOWN, w.WM_MBUTTONUP, 0x0010, 0),   # MK_MBUTTON
             "X1": (w.WM_XBUTTONDOWN, w.WM_XBUTTONUP, 0x0020, 1),  # MK_XBUTTON1
             "X2": (w.WM_XBUTTONDOWN, w.WM_XBUTTONUP, 0x0040, 2)}  # MK_XBUTTON2
_GENERIC_VK = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12}
_VK_MENU, _VK_F10 = 0x12, 0x79


def _pack(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def build_post_steps(events, hwnd, mouse_mode):
    """Like build_steps, but as window messages for `hwnd`, so the game gets input
    while it sits behind other windows and your own mouse/keyboard stay free.
    Raw (camera) mouse movement has no window-message equivalent and is skipped."""
    from . import windows
    key_hwnd = windows.keyboard_target(hwnd)
    send_moves = mouse_mode == "absolute"
    buttons = 0
    groups = []
    for e in events:
        msgs, changes = [], []
        if e.kind == "key":
            vk = _GENERIC_VK.get(e.vk, e.vk)
            sys_key = vk in (_VK_MENU, _VK_F10)
            down_msg, up_msg = ((w.WM_SYSKEYDOWN, w.WM_SYSKEYUP) if sys_key else (w.WM_KEYDOWN, w.WM_KEYUP))
            lp = 1 | (e.scan << 16) | (int(e.ext) << 24)
            up_lp = lp | 0xC0000000  # previous-state + transition bits
            msgs.append((key_hwnd, down_msg if e.down else up_msg, vk, lp if e.down else up_lp))
            changes.append((("k", e.scan or e.vk, e.ext), e.down, (key_hwnd, up_msg, vk, up_lp)))
        elif e.kind == "btn":
            dmsg, umsg, mk, xb = _POST_BTN[e.button]
            h, cx, cy = windows.child_at(hwnd, e.x, e.y)
            lp = _pack(cx, cy)
            msgs.append((h, _WM_MOUSEMOVE, buttons, lp))
            buttons = buttons | mk if e.down else buttons & ~mk
            msgs.append((h, dmsg if e.down else umsg, buttons | (xb << 16), lp))
            changes.append((("b", e.button), e.down, (h, umsg, xb << 16, lp)))
        elif e.kind == "move" and send_moves:
            h, cx, cy = windows.child_at(hwnd, e.x, e.y)
            msgs.append((h, _WM_MOUSEMOVE, buttons, _pack(cx, cy)))
        elif e.kind in ("wheel", "hwheel"):
            msg = w.WM_MOUSEWHEEL if e.kind == "wheel" else w.WM_MOUSEHWHEEL
            h, _, _ = windows.child_at(hwnd, e.x, e.y)
            msgs.append((h, msg, ((e.delta & 0xFFFF) << 16) | buttons, _pack(e.x, e.y)))  # wheel uses screen coords
        if not msgs:
            continue
        if groups and groups[-1][0] == e.t:
            groups[-1][1].extend(msgs)
            groups[-1][2].extend(changes)
        else:
            groups.append([e.t, msgs, changes])
    return [(t, msgs, len(msgs), changes) for t, msgs, changes in groups]


class TargetGone(Exception):
    pass


class Player:
    def __init__(self):
        self.playing = False
        self.progress = 0.0
        self.loop = 0
        self.loops = 1
        self.error = None
        self._stop = threading.Event()
        self._thread = None

    def play(self, events, speed=1.0, loops=1, loop_delay_ms=0, mouse_mode="relative", target_hwnd=None):
        """target_hwnd=None sends real input to whatever is in front; a window handle
        posts the macro to that window in the background instead."""
        if self.playing or not events:
            return False
        post = bool(target_hwnd)
        steps = build_post_steps(events, target_hwnd, mouse_mode) if post else build_steps(events, mouse_mode)
        if not steps:
            return False
        self._stop.clear()
        self.playing, self.progress, self.loop, self.loops, self.error = True, 0.0, 0, loops, None
        self._thread = threading.Thread(target=self._run,
                                        args=(steps, speed, loops, loop_delay_ms / 1000, post),
                                        daemon=True, name="player")
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()

    def _run(self, steps, speed, loops, loop_delay, post=False):
        w.timeBeginPeriod(1)
        w.SetThreadPriority(w.GetCurrentThread(), w.THREAD_PRIORITY_TIME_CRITICAL)
        held = {}
        total = steps[-1][0] or 1e-9
        stop = self._stop
        size = w.SIZEOF_INPUT
        post_msg = w.PostMessageW

        if post:
            def send(count, msgs, _size):
                for h, m, wp, lp in msgs:
                    if not post_msg(h, m, wp, lp):
                        raise TargetGone()
        else:
            send = w.SendInput
        try:
            n = 0
            while not stop.is_set() and (loops == 0 or n < loops):
                self.loop = n + 1
                start = perf_counter()
                for t, arr, count, changes in steps:
                    if speed > 0:
                        if not wait_until(start + t / speed, stop):
                            break
                    elif stop.is_set():
                        break
                    send(count, arr, size)
                    for kid, down, up in changes:
                        if down:
                            held[kid] = up
                        else:
                            held.pop(kid, None)
                    self.progress = t / total
                n += 1
                if loop_delay and (loops == 0 or n < loops):
                    wait_until(perf_counter() + loop_delay, stop)
        except TargetGone:
            self.error = "The target window closed"
        except Exception:
            traceback.print_exc()
        finally:
            # never leave a key or button stuck down
            for up in held.values():
                if post:
                    post_msg(*up)
                else:
                    send(1, (w.INPUT * 1)(up), size)
            w.timeEndPeriod(1)
            self.playing = False
