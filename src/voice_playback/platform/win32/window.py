"""Windows 焦點視窗資訊擷取與 UIPI（系統管理員權限）偵測。"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20
ERROR_ACCESS_DENIED = 5


class _TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


@dataclass(slots=True)
class ForegroundWindowInfo:
    hwnd: int
    title: str
    process_name: str
    pid: int
    is_elevated: bool


def _configure_win32_types() -> None:
    if sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    advapi32 = ctypes.windll.advapi32
    user32 = ctypes.windll.user32

    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD


_configure_win32_types()


def _is_handle_elevated(process_handle: int) -> bool:
    if sys.platform != "win32":
        return False
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    token = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(process_handle, TOKEN_QUERY, ctypes.byref(token)):
            return False
    except OSError:
        return False
    try:
        elevation = _TOKEN_ELEVATION()
        ret_len = wintypes.DWORD(0)
        ok = advapi32.GetTokenInformation(
            token,
            TOKEN_ELEVATION_CLASS,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(ret_len),
        )
        return bool(ok and elevation.TokenIsElevated)
    except OSError:
        return False
    finally:
        kernel32.CloseHandle(token)


def is_current_process_elevated() -> bool:
    """回傳目前 Voice Playback 進程是否以系統管理員權限執行。"""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.windll.kernel32
    return _is_handle_elevated(kernel32.GetCurrentProcess())


def get_foreground_window_info() -> ForegroundWindowInfo:
    """取得目前焦點視窗的標題、進程名稱與權限狀態。"""
    if sys.platform != "win32":
        return ForegroundWindowInfo(hwnd=0, title="", process_name="", pid=0, is_elevated=False)

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ForegroundWindowInfo(hwnd=0, title="", process_name="", pid=0, is_elevated=False)

    length = int(user32.GetWindowTextLengthW(hwnd))
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    title = buf.value

    pid_val = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
    pid = int(pid_val.value)

    process_name = ""
    elevated = False
    if pid:
        ctypes.set_last_error(0)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            try:
                path_buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(path_buf))
                if kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                    process_name = Path(path_buf.value).name
                elevated = _is_handle_elevated(handle)
            finally:
                kernel32.CloseHandle(handle)
        else:
            last_err = ctypes.get_last_error()
            if last_err == ERROR_ACCESS_DENIED and not is_current_process_elevated():
                elevated = True

    return ForegroundWindowInfo(
        hwnd=int(hwnd),
        title=title,
        process_name=process_name,
        pid=pid,
        is_elevated=elevated,
    )
