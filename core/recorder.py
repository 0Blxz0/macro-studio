"""Global input capture.

One background thread owns the low-level keyboard/mouse hooks plus a hidden
message-only window that receives Raw Input (relative mouse deltas, which is
what games read). The same hooks drive the global hotkeys, so hotkeys work
while a game has focus and are never written into a recording.

Hook callbacks only timestamp and append, so they add no noticeable latency
to the user's own input.
"""
import ctypes
import threading
import traceback
from ctypes import wintypes as wt
from time import perf_counter

from . import winapi as w
from .hotkeys import (MOD_ORDER, MOD_VKS, VK_ESCAPE, VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2,
                      Hotkey, HotkeyManager, key_name)

_MSG_RAW_ON = w.WM_APP + 1
_MSG_RAW_OFF = w.WM_APP + 2

_BUTTON_MSGS = {w.WM_LBUTTONDOWN: ("L", True), w.WM_LBUTTONUP: ("L", False),
                w.WM_RBUTTONDOWN: ("R", True), w.WM_RBUTTONUP: ("R", False),
                w.WM_MBUTTONDOWN: ("M", True), w.WM_MBUTTONUP: ("M", False)}


class InputHub:
    def __init__(self):
        self.hotkeys = HotkeyManager()
        self.on_hotkey = None    # callable(action: str), called on the hook thread
        self.on_capture = None   # callable(Hotkey | None), called on the hook thread
        self.recording = False
        self.record_moves = True
        self.accept_injected = False  # tests only: lets synthetic input through
        self.t0 = 0.0
        self.buf = []
        self._capturing = False
        self._mods = set()       # physically held modifier vks
        self._swallowed = set()  # hotkey keys whose key-up must be eaten too
        self._tid = 0
        self._thread = None
        self._rawbuf = ctypes.create_string_buffer(256)
        self._hdr_size = ctypes.sizeof(w.RAWINPUTHEADER)

    # ---- public API (any thread) ---------------------------------------------
    def start(self):
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="input-hooks")
        self._thread.start()
        ready.wait(3)

    def stop(self):
        if self._tid:
            w.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)
            self._thread.join(2)

    def start_recording(self, record_moves=True):
        self.record_moves = record_moves
        self.buf = []
        self.t0 = perf_counter()
        self.recording = True
        if record_moves:
            w.PostThreadMessageW(self._tid, _MSG_RAW_ON, 0, 0)

    def stop_recording(self):
        self.recording = False
        w.PostThreadMessageW(self._tid, _MSG_RAW_OFF, 0, 0)
        buf, self.buf = self.buf, []
        return buf

    def begin_capture(self):
        self._capturing = True

    def cancel_capture(self):
        self._capturing = False

    # ---- hook thread ----------------------------------------------------------
    def _run(self, ready):
        self._tid = w.GetCurrentThreadId()
        w.SetThreadPriority(w.GetCurrentThread(), w.THREAD_PRIORITY_HIGHEST)
        hinst = w.GetModuleHandleW(None)
        # keep references so the callbacks aren't garbage-collected
        self._kb_cb = w.HOOKPROC(self._kb_proc)
        self._ms_cb = w.HOOKPROC(self._ms_proc)
        self._wnd_cb = w.WNDPROC(self._wnd_proc)

        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = self._wnd_cb
        wc.hInstance = hinst
        wc.lpszClassName = "MacroStudioRawInput"
        w.RegisterClassExW(ctypes.byref(wc))
        self._hwnd = w.CreateWindowExW(0, wc.lpszClassName, "", 0, 0, 0, 0, 0,
                                       w.HWND_MESSAGE, None, hinst, None)
        hk = w.SetWindowsHookExW(w.WH_KEYBOARD_LL, self._kb_cb, hinst, 0)
        hm = w.SetWindowsHookExW(w.WH_MOUSE_LL, self._ms_cb, hinst, 0)
        ready.set()

        msg = wt.MSG()
        while w.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if not msg.hWnd and msg.message in (_MSG_RAW_ON, _MSG_RAW_OFF):
                self._register_raw(msg.message == _MSG_RAW_ON)
                continue
            w.TranslateMessage(ctypes.byref(msg))
            w.DispatchMessageW(ctypes.byref(msg))

        w.UnhookWindowsHookEx(hk)
        w.UnhookWindowsHookEx(hm)
        w.DestroyWindow(self._hwnd)

    def _register_raw(self, on):
        dev = w.RAWINPUTDEVICE(0x01, 0x02,  # generic desktop / mouse
                               w.RIDEV_INPUTSINK if on else w.RIDEV_REMOVE,
                               self._hwnd if on else None)
        w.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(dev))

    def _mod_names(self):
        held = {MOD_VKS[vk] for vk in self._mods}
        return tuple(m for m in MOD_ORDER if m in held)

    def _trigger(self, vk, scan=0, ext=False):
        """A bindable key/button went down. Returns True if it must be swallowed."""
        if vk in self._swallowed:            # auto-repeat of a hotkey we already handled
            return True
        if self._capturing:
            self._capturing = False
            self._swallowed.add(vk)
            combo = None if vk == VK_ESCAPE else Hotkey(vk, self._mod_names(), key_name(vk, scan, ext))
            if self.on_capture:
                self.on_capture(combo)
            return True
        action = self.hotkeys.match(vk, self._mod_names())
        if action:
            self._swallowed.add(vk)
            if self.on_hotkey:
                self.on_hotkey(action)
            return True
        return False

    def _release(self, vk):
        if vk in self._swallowed:
            self._swallowed.discard(vk)
            return True
        return False

    def _kb_proc(self, code, wparam, lparam):
        if code == w.HC_ACTION:
            try:
                k = w.KBDLLHOOKSTRUCT.from_address(lparam)
                if (self.accept_injected or not k.flags & w.LLKHF_INJECTED) and self._on_key(k, wparam):
                    return 1
            except Exception:
                traceback.print_exc()
        return w.CallNextHookEx(None, code, wparam, lparam)

    def _on_key(self, k, wparam):
        t = perf_counter()
        vk = k.vkCode
        down = wparam in (w.WM_KEYDOWN, w.WM_SYSKEYDOWN)
        ext = k.flags & w.LLKHF_EXTENDED
        if vk in MOD_VKS:
            (self._mods.add if down else self._mods.discard)(vk)
        elif down:
            if self._trigger(vk, k.scanCode, ext):
                return True
        elif self._release(vk):
            return True
        if self.recording:
            self.buf.append(("key", t - self.t0, vk, k.scanCode, ext, down))
        return False

    def _ms_proc(self, code, wparam, lparam):
        if code == w.HC_ACTION:
            try:
                m = w.MSLLHOOKSTRUCT.from_address(lparam)
                if (self.accept_injected or not m.flags & w.LLMHF_INJECTED) and self._on_mouse(m, wparam):
                    return 1
            except Exception:
                traceback.print_exc()
        return w.CallNextHookEx(None, code, wparam, lparam)

    @staticmethod
    def _client_pos(x, y):
        """Position inside the window under the cursor -> (cx, cy, client w, client h).
        Lets background playback hit the same spot in any instance, wherever it sits."""
        root = w.GetAncestor(w.WindowFromPoint(wt.POINT(x, y)), w.GA_ROOT)
        if not root:
            return 0, 0, 0, 0
        p, rc = wt.POINT(x, y), wt.RECT()
        w.ScreenToClient(root, ctypes.byref(p))
        w.GetClientRect(root, ctypes.byref(rc))
        return p.x, p.y, rc.right, rc.bottom

    def _on_mouse(self, m, msg):
        t = perf_counter()
        x, y = m.pt.x, m.pt.y
        if msg == w.WM_MOUSEMOVE:
            if self.recording and self.record_moves:
                self.buf.append(("move", t - self.t0, x, y, *self._client_pos(x, y)))
            return False

        if msg in (w.WM_XBUTTONDOWN, w.WM_XBUTTONUP):
            xb = (m.mouseData >> 16) & 0xFFFF
            button, vk = ("X1", VK_XBUTTON1) if xb == 1 else ("X2", VK_XBUTTON2)
            down = msg == w.WM_XBUTTONDOWN
        elif msg in _BUTTON_MSGS:
            button, down = _BUTTON_MSGS[msg]
            vk = VK_MBUTTON if button == "M" else 0
        elif msg in (w.WM_MOUSEWHEEL, w.WM_MOUSEHWHEEL):
            if self.recording:
                delta = ctypes.c_short((m.mouseData >> 16) & 0xFFFF).value
                kind = "wheel" if msg == w.WM_MOUSEWHEEL else "hwheel"
                self.buf.append((kind, t - self.t0, delta, x, y, *self._client_pos(x, y)))
            return False
        else:
            return False

        # middle / side buttons can be hotkeys; left/right never are
        if vk:
            if down and self._trigger(vk):
                return True
            if not down and self._release(vk):
                return True
        if self.recording:
            self.buf.append(("btn", t - self.t0, button, down, x, y, *self._client_pos(x, y)))
        return False

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == w.WM_INPUT and self.recording and self.record_moves:
            t = perf_counter()
            try:
                size = wt.UINT(ctypes.sizeof(self._rawbuf))
                if w.GetRawInputData(lparam, w.RID_INPUT, self._rawbuf, ctypes.byref(size),
                                     self._hdr_size) not in (0, 0xFFFFFFFF):
                    ri = w.RAWINPUT.from_buffer(self._rawbuf)
                    # hDevice == 0 means the input was injected (e.g. our own playback)
                    if (ri.header.dwType == w.RIM_TYPEMOUSE and ri.header.hDevice
                            and not ri.mouse.usFlags & w.MOUSE_MOVE_ABSOLUTE):
                        dx, dy = ri.mouse.lLastX, ri.mouse.lLastY
                        if dx or dy:
                            self.buf.append(("raw", t - self.t0, dx, dy))
            except Exception:
                traceback.print_exc()
        return w.DefWindowProcW(hwnd, msg, wparam, lparam)
