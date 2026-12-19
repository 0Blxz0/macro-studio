"""Thin ctypes layer over the Win32 calls used for hooking and injecting input."""
import ctypes
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")
shell32 = ctypes.WinDLL("shell32")
dwmapi = ctypes.WinDLL("dwmapi")

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

# --- hooks / messages -------------------------------------------------------
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0

WM_QUIT = 0x0012
WM_INPUT = 0x00FF
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_MOUSEHWHEEL = 0x020E
WM_APP = 0x8000

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01

# --- SendInput --------------------------------------------------------------
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

# --- Raw Input --------------------------------------------------------------
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
MOUSE_MOVE_ABSOLUTE = 0x01

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

HWND_MESSAGE = wt.HWND(-3)
THREAD_PRIORITY_HIGHEST = 2
THREAD_PRIORITY_TIME_CRITICAL = 15


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]


class _RAWMOUSEBUTTONS(ctypes.Structure):
    _fields_ = [("usButtonFlags", wt.USHORT), ("usButtonData", wt.USHORT)]


class _RAWMOUSEUNION(ctypes.Union):
    _anonymous_ = ("s",)
    _fields_ = [("ulButtons", wt.ULONG), ("s", _RAWMOUSEBUTTONS)]


class RAWMOUSE(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("usFlags", wt.USHORT), ("u", _RAWMOUSEUNION), ("ulRawButtons", wt.ULONG),
                ("lLastX", wt.LONG), ("lLastY", wt.LONG), ("ulExtraInformation", wt.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


def _sig(fn, restype, *argtypes):
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


SetWindowsHookExW = _sig(user32.SetWindowsHookExW, wt.HHOOK, ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
CallNextHookEx = _sig(user32.CallNextHookEx, LRESULT, wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM)
UnhookWindowsHookEx = _sig(user32.UnhookWindowsHookEx, wt.BOOL, wt.HHOOK)
GetMessageW = _sig(user32.GetMessageW, wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
TranslateMessage = _sig(user32.TranslateMessage, wt.BOOL, ctypes.POINTER(wt.MSG))
DispatchMessageW = _sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(wt.MSG))
PostThreadMessageW = _sig(user32.PostThreadMessageW, wt.BOOL, wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
DefWindowProcW = _sig(user32.DefWindowProcW, LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
RegisterClassExW = _sig(user32.RegisterClassExW, wt.ATOM, ctypes.POINTER(WNDCLASSEXW))
CreateWindowExW = _sig(user32.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                       wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
DestroyWindow = _sig(user32.DestroyWindow, wt.BOOL, wt.HWND)
RegisterRawInputDevices = _sig(user32.RegisterRawInputDevices, wt.BOOL,
                               ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT)
GetRawInputData = _sig(user32.GetRawInputData, wt.UINT, wt.HANDLE, wt.UINT, wt.LPVOID,
                       ctypes.POINTER(wt.UINT), wt.UINT)
SendInput = _sig(user32.SendInput, wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
GetSystemMetrics = _sig(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
GetKeyNameTextW = _sig(user32.GetKeyNameTextW, ctypes.c_int, wt.LONG, wt.LPWSTR, ctypes.c_int)
MapVirtualKeyW = _sig(user32.MapVirtualKeyW, wt.UINT, wt.UINT, wt.UINT)

GetModuleHandleW = _sig(kernel32.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
GetCurrentThreadId = _sig(kernel32.GetCurrentThreadId, wt.DWORD)
GetCurrentThread = _sig(kernel32.GetCurrentThread, wt.HANDLE)
SetThreadPriority = _sig(kernel32.SetThreadPriority, wt.BOOL, wt.HANDLE, ctypes.c_int)

timeBeginPeriod = _sig(winmm.timeBeginPeriod, wt.UINT, wt.UINT)
timeEndPeriod = _sig(winmm.timeEndPeriod, wt.UINT, wt.UINT)

IsUserAnAdmin = _sig(shell32.IsUserAnAdmin, wt.BOOL)
ShellExecuteW = _sig(shell32.ShellExecuteW, wt.HINSTANCE, wt.HWND, wt.LPCWSTR, wt.LPCWSTR,
                     wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int)
DwmSetWindowAttribute = _sig(dwmapi.DwmSetWindowAttribute, ctypes.c_long, wt.HWND, wt.DWORD,
                             wt.LPCVOID, wt.DWORD)

# --- windows (background playback) -------------------------------------------
class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND),
                ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND),
                ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
CWP_SKIPINVISIBLE = 0x0001
CWP_SKIPTRANSPARENT = 0x0004
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_CLOAKED = 14

PostMessageW = _sig(user32.PostMessageW, wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
EnumWindows = _sig(user32.EnumWindows, wt.BOOL, WNDENUMPROC, wt.LPARAM)
IsWindow = _sig(user32.IsWindow, wt.BOOL, wt.HWND)
IsWindowVisible = _sig(user32.IsWindowVisible, wt.BOOL, wt.HWND)
IsIconic = _sig(user32.IsIconic, wt.BOOL, wt.HWND)
GetWindowTextW = _sig(user32.GetWindowTextW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
GetWindowTextLengthW = _sig(user32.GetWindowTextLengthW, ctypes.c_int, wt.HWND)
GetWindowLongW = _sig(user32.GetWindowLongW, wt.LONG, wt.HWND, ctypes.c_int)
GetWindowThreadProcessId = _sig(user32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
GetGUIThreadInfo = _sig(user32.GetGUIThreadInfo, wt.BOOL, wt.DWORD, ctypes.POINTER(GUITHREADINFO))
ScreenToClient = _sig(user32.ScreenToClient, wt.BOOL, wt.HWND, ctypes.POINTER(wt.POINT))
ChildWindowFromPointEx = _sig(user32.ChildWindowFromPointEx, wt.HWND, wt.HWND, wt.POINT, wt.UINT)
GetForegroundWindow = _sig(user32.GetForegroundWindow, wt.HWND)
WindowFromPoint = _sig(user32.WindowFromPoint, wt.HWND, wt.POINT)
GetAncestor = _sig(user32.GetAncestor, wt.HWND, wt.HWND, wt.UINT)
GetClientRect = _sig(user32.GetClientRect, wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
ClientToScreen = _sig(user32.ClientToScreen, wt.BOOL, wt.HWND, ctypes.POINTER(wt.POINT))
GA_ROOT = 2


class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("hwnd", wt.HWND), ("dwFlags", wt.DWORD),
                ("uCount", wt.UINT), ("dwTimeout", wt.DWORD)]


FlashWindowEx = _sig(user32.FlashWindowEx, wt.BOOL, ctypes.POINTER(FLASHWINFO))
GetProcessTimes = _sig(kernel32.GetProcessTimes, wt.BOOL, wt.HANDLE, ctypes.POINTER(wt.FILETIME),
                       ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME))
OpenProcess = _sig(kernel32.OpenProcess, wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
CloseHandle = _sig(kernel32.CloseHandle, wt.BOOL, wt.HANDLE)
QueryFullProcessImageNameW = _sig(kernel32.QueryFullProcessImageNameW, wt.BOOL, wt.HANDLE, wt.DWORD,
                                  wt.LPWSTR, ctypes.POINTER(wt.DWORD))
GetCurrentProcessId = _sig(kernel32.GetCurrentProcessId, wt.DWORD)
DwmGetWindowAttribute = _sig(dwmapi.DwmGetWindowAttribute, ctypes.c_long, wt.HWND, wt.DWORD,
                             wt.LPVOID, wt.DWORD)

SIZEOF_INPUT = ctypes.sizeof(INPUT)


def virtual_screen():
    return (GetSystemMetrics(SM_XVIRTUALSCREEN), GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN))


def _colorref(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return ctypes.c_uint(r | (g << 8) | (b << 16))


def set_dark_titlebar(hwnd, caption="#0a0b0e", border="#1b1d23", text="#d4d3ce"):
    """Dark title bar blended into the window (caption colours need Windows 11; ignored elsewhere)."""
    on = ctypes.c_int(1)
    DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))  # DWMWA_USE_IMMERSIVE_DARK_MODE
    for attr, color in ((35, caption), (34, border), (36, text)):  # CAPTION / BORDER / TEXT colour
        c = _colorref(color)
        DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c), ctypes.sizeof(c))
