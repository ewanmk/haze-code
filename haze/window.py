"""The native bits around the app's window. The window itself is Haze Code.exe (scripts/window.cs)."""
import ctypes
from ctypes import wintypes

TITLE = "Haze Code"

# --- win32 -------------------------------------------------------------------

user32 = ctypes.WinDLL("user32")
ole32 = ctypes.WinDLL("ole32")
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
user32.FindWindowExW.restype = user32.GetPropW.restype = wintypes.HWND


def _find():
    """Our window, recognised by the mark window.cs puts on it."""
    hwnd = None
    while hwnd := user32.FindWindowExW(None, hwnd, None, TITLE):
        if user32.GetPropW(hwnd, "HazeCode"):
            return hwnd
    return None


def is_open() -> bool:
    return bool(_find())


class _GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ole32.CLSIDFromString(ctypes.c_wchar_p("{" + text + "}"), ctypes.byref(self))


def _call(obj, index, *args):
    """Call method number `index` of a COM object."""
    table = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[type(a) for a in args])(table[index])
    return fn(obj, *args)


def alert(text):
    user32.MessageBoxW(None, text, TITLE, 0x10)


def flash():
    """Light up the taskbar button when a run finishes and the window isn't in front."""
    class INFO(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("hwnd", wintypes.HWND), ("flags", wintypes.DWORD),
                    ("count", wintypes.UINT), ("timeout", wintypes.DWORD)]
    hwnd = _find()
    if hwnd:
        info = INFO(ctypes.sizeof(INFO), hwnd, 0x2 | 0xC, 3, 0)       # taskbar button, until it is focused
        user32.FlashWindowEx(ctypes.byref(info))


class _Kind(ctypes.Structure):
    _fields_ = [("name", wintypes.LPCWSTR), ("spec", wintypes.LPCWSTR)]


def pick_folder(title="Choose a project folder") -> str:
    """The normal Windows folder picker. Returns "" when cancelled."""
    return _pick(title, 0x20)


def pick_file(title, kind, spec) -> str:
    """The normal Windows file picker, showing only files like spec ("*.gguf")."""
    return _pick(title, 0x1000, _Kind(kind, spec))


def _pick(title, options, kind=None) -> str:
    ole32.CoInitializeEx(None, 2)
    dialog = ctypes.c_void_p()
    clsid, iid = _GUID("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"), _GUID("D57C7288-D4AD-4768-BE02-9D969532D960")
    if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(dialog)):
        raise OSError("Windows couldn't open the picker. Paste the path instead.")
    try:
        _call(dialog, 9, wintypes.DWORD(options | 0x40 | 0x800))      # only things that really exist on disk
        if kind:
            _call(dialog, 4, wintypes.UINT(1), ctypes.pointer(kind))
        _call(dialog, 17, ctypes.c_wchar_p(title))
        if _call(dialog, 3, wintypes.HWND(_find())):                  # Show; non-zero means cancelled
            return ""
        item, name = ctypes.c_void_p(), ctypes.c_void_p()
        if _call(dialog, 20, ctypes.pointer(item)):
            return ""
        _call(item, 5, ctypes.c_uint(0x80058000), ctypes.pointer(name))      # file system path
        path = ctypes.wstring_at(name.value) if name.value else ""
        ole32.CoTaskMemFree(name)
        _call(item, 2)
        return path
    finally:
        _call(dialog, 2)
        ole32.CoUninitialize()
