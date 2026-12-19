"""Read-only look at the game's windows: class name and whether it runs as administrator."""
import ctypes
import sys
from ctypes import wintypes as wt

from core import winapi as w
from core import windows

u, a = ctypes.WinDLL("user32"), ctypes.WinDLL("advapi32")
a.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
a.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD)]
u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]

exe = sys.argv[1] if len(sys.argv) > 1 else "game.exe"
print("this checker running as admin:", bool(w.IsUserAnAdmin()))
for x in windows.list_windows():
    if x["exe"].lower() != exe.lower():
        continue
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(x["hwnd"], cls, 256)
    pid = windows._pid(x["hwnd"])
    elev = "unknown (access denied: usually means it IS elevated or protected)"
    h = w.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    tok = wt.HANDLE()
    if h and a.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
        v, n = wt.DWORD(), wt.DWORD()
        if a.GetTokenInformation(tok, 20, ctypes.byref(v), 4, ctypes.byref(n)):  # TokenElevation
            elev = "yes" if v.value else "no"
    print(f"pid {pid}  class={cls.value!r}  elevated={elev}  title={x['title']!r}")
