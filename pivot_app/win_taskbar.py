"""Windows only: hide the Pivot browser's taskbar button while it is shown inside the app (Pivot tab).

The bot's Chromium windows are found as top-level "Chrome_WidgetWin_1" windows of processes started by this worker
(worker -> Playwright driver -> chrome.exe). They get the WS_EX_TOOLWINDOW style: no taskbar button, not in Alt+Tab.
"Own window" reopens the browser, which brings a normal window with its button back. Never raises.
"""
from __future__ import annotations

import os

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
GW_OWNER = 4
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4


def _descendants(root_pid: int) -> set:
    import ctypes
    import ctypes.wintypes as W

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                    ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                    ("szExeFile", W.WCHAR * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = W.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)          # TH32CS_SNAPPROCESS
    parent = {}
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parent[e.th32ProcessID] = e.th32ParentProcessID
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    out, grew = {root_pid}, True
    while grew:
        grew = False
        for pid, par in parent.items():
            if par in out and pid not in out and pid != par:
                out.add(pid)
                grew = True
    out.discard(root_pid)
    return out


def hide_buttons(root_pid: int | None = None) -> int:
    """Give the bot's browser windows no taskbar button. Returns how many windows were changed."""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        import ctypes.wintypes as W
        u32 = ctypes.windll.user32
        get_long = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
        set_long = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
        get_long.restype = ctypes.c_ssize_t
        get_long.argtypes = [W.HWND, ctypes.c_int]
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [W.HWND, ctypes.c_int, ctypes.c_ssize_t]
        pids = _descendants(root_pid or os.getpid())
        found = []

        @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        def each(hwnd, _):
            pid = W.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and u32.IsWindowVisible(hwnd) and not u32.GetWindow(hwnd, GW_OWNER):
                buf = ctypes.create_unicode_buffer(64)
                u32.GetClassNameW(hwnd, buf, 64)
                if buf.value == "Chrome_WidgetWin_1":
                    found.append(hwnd)
            return True
        u32.EnumWindows(each, 0)
        changed = 0
        for hwnd in found:
            style = get_long(hwnd, GWL_EXSTYLE)
            if style & WS_EX_TOOLWINDOW:
                continue
            u32.ShowWindow(hwnd, SW_HIDE)                  # the taskbar only notices the change on hide + show
            set_long(hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
            u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            changed += 1
        return changed
    except Exception:
        return 0


def show_windows(root_pid: int | None = None) -> int:
    """Bring the bot's browser windows back on screen (maximized, with their taskbar button), straight through
    Windows: works while a run is using the browser. Returns how many windows were shown."""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        import ctypes.wintypes as W
        u32 = ctypes.windll.user32
        get_long = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
        set_long = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
        get_long.restype = ctypes.c_ssize_t
        get_long.argtypes = [W.HWND, ctypes.c_int]
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [W.HWND, ctypes.c_int, ctypes.c_ssize_t]
        pids = _descendants(root_pid or os.getpid())
        found = []

        @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        def each(hwnd, _):
            pid = W.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and u32.IsWindowVisible(hwnd) and not u32.GetWindow(hwnd, GW_OWNER):
                buf = ctypes.create_unicode_buffer(64)
                u32.GetClassNameW(hwnd, buf, 64)
                if buf.value == "Chrome_WidgetWin_1":
                    found.append(hwnd)
            return True
        u32.EnumWindows(each, 0)
        for hwnd in found:
            style = get_long(hwnd, GWL_EXSTYLE)
            if style & WS_EX_TOOLWINDOW:                   # give the taskbar button back
                u32.ShowWindow(hwnd, SW_HIDE)
                set_long(hwnd, GWL_EXSTYLE, (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            u32.ShowWindow(hwnd, 9)                        # SW_RESTORE
            u32.SetWindowPos(hwnd, 0, 40, 40, 1400, 900, 0x0004 | 0x0040)   # SWP_NOZORDER | SWP_SHOWWINDOW
            u32.ShowWindow(hwnd, 3)                        # SW_MAXIMIZE
            u32.SetForegroundWindow(hwnd)
        return len(found)
    except Exception:
        return 0
