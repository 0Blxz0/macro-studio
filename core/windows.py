"""Finding a game window and addressing input to it while it sits in the background."""
import ctypes
from ctypes import wintypes as wt
from pathlib import Path

from . import winapi as w


def _title(hwnd):
    n = w.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    w.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _pid(hwnd):
    pid = wt.DWORD()
    w.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid):
    h = w.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if w.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        w.CloseHandle(h)


def _cloaked(hwnd):
    val = ctypes.c_int(0)
    w.DwmGetWindowAttribute(hwnd, w.DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return val.value != 0


def list_windows():
    """Visible top-level windows of other programs -> [{hwnd, title, exe}]"""
    own = w.GetCurrentProcessId()
    found = []

    def visit(hwnd, _):
        if (w.IsWindowVisible(hwnd) and not w.GetWindowLongW(hwnd, w.GWL_EXSTYLE) & w.WS_EX_TOOLWINDOW
                and not _cloaked(hwnd)):
            title = _title(hwnd)
            pid = _pid(hwnd)
            if title and pid != own:
                found.append({"hwnd": hwnd, "title": title, "exe": _exe(pid)})
        return True

    w.EnumWindows(w.WNDENUMPROC(visit), 0)
    return found


def find_window(target):
    """Re-find a saved target ({exe, title}) among the open windows: same exe and title
    first, then same exe whose title starts the same way, then any window of that exe."""
    if not target:
        return None
    exe, title = target.get("exe", "").lower(), target.get("title", "")
    wins = list_windows()
    same_exe = [x for x in wins if x["exe"].lower() == exe] if exe else []
    for x in same_exe or wins:
        if x["title"] == title:
            return x["hwnd"]
    stem = title[:12]
    for x in same_exe:
        if stem and x["title"].startswith(stem):
            return x["hwnd"]
    return same_exe[0]["hwnd"] if same_exe else None


def label(target):
    return f"{target['title']}  —  {target['exe']}" if target.get("exe") else target["title"]


def keyboard_target(hwnd):
    """The child that holds keyboard focus inside the game's own thread (often the window itself)."""
    info = w.GUITHREADINFO(cbSize=ctypes.sizeof(w.GUITHREADINFO))
    tid = w.GetWindowThreadProcessId(hwnd, None)
    if w.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndFocus:
        return info.hwndFocus
    return hwnd


def child_at(hwnd, sx, sy):
    """Deepest child of `hwnd` under screen point (sx, sy) -> (child, client x, client y)."""
    h = hwnd
    while True:
        p = wt.POINT(sx, sy)
        w.ScreenToClient(h, ctypes.byref(p))
        c = w.ChildWindowFromPointEx(h, p, w.CWP_SKIPINVISIBLE | w.CWP_SKIPTRANSPARENT)
        if not c or c == h:
            return h, p.x, p.y
        h = c
