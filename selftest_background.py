"""Background-playback check: opens a plain Win32 window *without* focus in a child
process, plays keys + a click into it with the Player's background mode, and verifies
the window received them while the foreground window never changed."""
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes as wt

TITLE = "MacroStudio background test"

TARGET = r'''
import ctypes, sys
from ctypes import wintypes as wt
u = ctypes.WinDLL("user32"); k = ctypes.WinDLL("kernel32")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
u.DefWindowProcW.restype = LRESULT
u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u.CreateWindowExW.restype = wt.HWND
u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
NAMES = {0x100: "KEYDOWN", 0x101: "KEYUP", 0x102: "CHAR", 0x201: "LDOWN", 0x202: "LUP"}
def proc(h, m, wp, lp):
    if m in NAMES:
        print(NAMES[m], wp, lp & 0xFFFF, (lp >> 16) & 0xFFFF, flush=True)
    if m == 0x0002: u.PostQuitMessage(0)
    return u.DefWindowProcW(h, m, wp, lp)
cb = WNDPROC(proc)
class WC(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("a", ctypes.c_int),
                ("b", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbr", wt.HBRUSH), ("menu", wt.LPCWSTR), ("cls", wt.LPCWSTR), ("sm", wt.HICON)]
wc = WC(cbSize=ctypes.sizeof(WC), lpfnWndProc=cb, cls="MSBgTest")
u.RegisterClassExW(ctypes.byref(wc))
h = u.CreateWindowExW(0, "MSBgTest", sys.argv[1], 0x00CF0000, 260, 260, 420, 300, None, None, None, None)
u.ShowWindow(h, 4)  # SW_SHOWNOACTIVATE: never takes focus from you
print("READY", flush=True)
msg = wt.MSG()
while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
    u.TranslateMessage(ctypes.byref(msg)); u.DispatchMessageW(ctypes.byref(msg))
'''


def main():
    from core import windows
    from core import winapi as w
    from core.macro import Event
    from core.player import Player

    fg_before = w.GetForegroundWindow()
    proc = subprocess.Popen([sys.executable, "-c", TARGET, TITLE], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "READY"
    hwnd = windows.find_window({"exe": "", "title": TITLE})
    origin = wt.POINT(0, 0)
    w.ScreenToClient(hwnd, ctypes.byref(origin))           # origin = -(client top-left on screen)
    sx, sy = 50 - origin.x, 60 - origin.y                  # screen point of client (50, 60)

    events = []
    t = 0.05
    for vk, scan in ((0x48, 0x23), (0x49, 0x17)):          # H, I
        events += [Event(t, "key", vk=vk, scan=scan, down=True), Event(t + 0.03, "key", vk=vk, scan=scan, down=False)]
        t += 0.06
    events += [Event(t, "btn", button="L", down=True, x=sx, y=sy),
               Event(t + 0.25, "btn", button="L", down=False, x=sx, y=sy)]   # a held click

    player = Player()
    assert player.play(events, target_hwnd=hwnd, mouse_mode="relative")
    while player.playing:
        time.sleep(0.01)
    time.sleep(0.2)
    fg_after = w.GetForegroundWindow()
    w.PostMessageW(hwnd, 0x0010, 0, 0)                     # WM_CLOSE
    out = proc.communicate(timeout=5)[0].split("\n")
    got = [line for line in out if line]

    def has(prefix):
        return any(line.startswith(prefix) for line in got)

    checks = {
        "H key down/up": has("KEYDOWN 72") and has("KEYUP 72"),
        "typed text 'hi'": "".join(chr(int(l.split()[1])) for l in got if l.startswith("CHAR")) == "hi",
        "click at (50, 60)": has("LDOWN 1 50 60") and has("LUP 0 50 60"),
        "your active window untouched": fg_before == fg_after,
    }
    print("received:", " | ".join(got))
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}")
    print("PASS" if all(checks.values()) else "FAIL")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
