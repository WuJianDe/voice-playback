"""Win32 文字注入模組：剪貼簿備份還原、SendInput 貼上與 Unicode 逐字輸入。"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

from voice_playback.config import InjectionConfig
from voice_playback.platform.win32.window import (
    ForegroundWindowInfo,
    get_foreground_window_info,
    is_current_process_elevated,
)

logger = logging.getLogger(__name__)

CF_UNICODETEXT = 13
CF_DIB = 8
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43
VK_V = 0x56
_CAPTURE_SENTINEL = "__VOICE_PLAYBACK_CAPTURE_SENTINEL__"


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


@dataclass(slots=True)
class InjectionResult:
    success: bool
    copied_only: bool = False
    message: str = ""


def _open_clipboard_with_retry(retries: int = 8, delay_sec: float = 0.015) -> bool:
    user32 = ctypes.windll.user32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    for _ in range(retries):
        if user32.OpenClipboard(0):
            return True
        time.sleep(delay_sec)
    return False


def get_clipboard_text() -> tuple[str | None, bool]:
    """讀取目前剪貼簿純文字；回傳 (文字或 None, 是否含圖片或檔案等非文字格式)。"""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.GetClipboardData.restype = wintypes.HGLOBAL

    if not _open_clipboard_with_retry():
        return None, False
    try:
        has_non_text = bool(
            user32.IsClipboardFormatAvailable(CF_DIB) or user32.IsClipboardFormatAvailable(CF_HDROP)
        )
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None, has_non_text
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None, has_non_text
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None, has_non_text
        try:
            return ctypes.wstring_at(ptr), has_non_text
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """以 UTF-16 格式將文字寫入 Windows 剪貼簿。"""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HGLOBAL]
    user32.SetClipboardData.restype = wintypes.HANDLE

    encoded = (text + "\0").encode("utf-16-le")
    if not _open_clipboard_with_retry():
        return False
    try:
        user32.EmptyClipboard()
        hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hglobal:
            return False
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            kernel32.GlobalFree(hglobal)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hglobal)
        if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
            kernel32.GlobalFree(hglobal)
            return False
        return True
    finally:
        user32.CloseClipboard()


def _send_inputs(inputs: list[_INPUT]) -> int:
    if not inputs:
        return 0
    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    arr = (_INPUT * len(inputs))(*inputs)
    return int(user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(_INPUT)))


def _vk_input(vk: int, *, key_up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.wVk = vk
    inp.union.ki.dwFlags = KEYEVENTF_KEYUP if key_up else 0
    return inp


def _wait_modifiers_released(timeout_sec: float = 0.15) -> None:
    """等待觸發快捷鍵的修飾鍵完全釋放，避免與 Ctrl+V 疊加造成卡鍵。"""
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout_sec
    vks = (VK_MENU, VK_CONTROL, VK_SHIFT, VK_LWIN, VK_RWIN)
    while time.monotonic() < deadline:
        if all((user32.GetAsyncKeyState(vk) & 0x8000) == 0 for vk in vks):
            return
        time.sleep(0.01)


def _send_copy_shortcut() -> bool:
    _wait_modifiers_released()
    seq = [
        _vk_input(VK_CONTROL),
        _vk_input(VK_C),
        _vk_input(VK_C, key_up=True),
        _vk_input(VK_CONTROL, key_up=True),
    ]
    return _send_inputs(seq) == len(seq)


def _target_is_active(target: ForegroundWindowInfo) -> bool:
    active = get_foreground_window_info()
    return (
        target.hwnd != 0
        and target.pid != 0
        and active.hwnd == target.hwnd
        and active.pid == target.pid
    )


def _focus_lost() -> InjectionResult:
    return InjectionResult(success=False, message="前景視窗已變更或無法確認，未自動貼上")


def _send_paste_shortcut(target: ForegroundWindowInfo, *, use_shift: bool = False) -> bool | None:
    seq: list[_INPUT] = [_vk_input(VK_CONTROL)]
    if use_shift:
        seq.append(_vk_input(VK_SHIFT))
    seq.append(_vk_input(VK_V))
    seq.append(_vk_input(VK_V, key_up=True))
    if use_shift:
        seq.append(_vk_input(VK_SHIFT, key_up=True))
    seq.append(_vk_input(VK_CONTROL, key_up=True))
    if not _target_is_active(target):
        return None
    return _send_inputs(seq) == len(seq)


def _send_unicode_text(text: str, target: ForegroundWindowInfo) -> bool | None:
    _wait_modifiers_released()
    utf16 = text.encode("utf-16-le")
    code_units = [int.from_bytes(utf16[i : i + 2], "little") for i in range(0, len(utf16), 2)]
    inputs: list[_INPUT] = []
    for unit in code_units:
        down = _INPUT()
        down.type = INPUT_KEYBOARD
        down.union.ki.wScan = unit
        down.union.ki.dwFlags = KEYEVENTF_UNICODE

        up = _INPUT()
        up.type = INPUT_KEYBOARD
        up.union.ki.wScan = unit
        up.union.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        inputs.extend((down, up))
    if not _target_is_active(target):
        return None
    return _send_inputs(inputs) == len(inputs)


class TextInjector:
    """線程安全的 Win32 文字注入器（自動剪貼簿還原、終端機偵測與 UIPI 檢查）。"""

    def __init__(self, config: InjectionConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._self_elevated = is_current_process_elevated()
        self._restore_gen = 0
        self._restore_timer: threading.Timer | None = None

    def _schedule_clipboard_restore(self, prev_text: str) -> None:
        """背景非同步還原原剪貼簿文字，不阻塞貼上回傳與下一次操作。"""
        self._restore_gen += 1
        gen = self._restore_gen
        if self._restore_timer is not None:
            self._restore_timer.cancel()

        def _do_restore() -> None:
            with self._lock:
                if gen != self._restore_gen:
                    return
                set_clipboard_text(prev_text)

        delay_sec = self._config.restore_delay_ms / 1000.0
        timer = threading.Timer(delay_sec, _do_restore)
        timer.daemon = True
        self._restore_timer = timer
        timer.start()

    def update_config(self, config: InjectionConfig) -> None:
        with self._lock:
            self._config = config

    def _is_terminal(self, target: ForegroundWindowInfo) -> bool:
        proc = target.process_name.lower()
        return any(proc == name.lower() for name in self._config.terminal_apps)

    def capture_selected_text(self, target: ForegroundWindowInfo) -> tuple[str, str | None, bool]:
        """模擬 Ctrl+C 擷取目前視窗已選取文字；回傳 (選取文字, 原剪貼簿文字, 原是否含非文字)。"""
        if target.is_elevated and not self._self_elevated:
            return "", None, False

        with self._lock:
            prev_text, has_non_text = get_clipboard_text()
            if not set_clipboard_text(_CAPTURE_SENTINEL):
                return "", prev_text, has_non_text

            _send_copy_shortcut()
            captured = ""
            deadline = time.monotonic() + 0.22
            while time.monotonic() < deadline:
                time.sleep(0.025)
                cur_text, _ = get_clipboard_text()
                if cur_text is not None and cur_text != _CAPTURE_SENTINEL:
                    captured = cur_text
                    break

            # 立刻還原原本剪貼簿，讓使用者即使取消改寫也不會遺失原內容
            if prev_text is not None and not has_non_text:
                set_clipboard_text(prev_text)
            elif not captured:
                set_clipboard_text("")
            return captured.strip(), prev_text, has_non_text

    def inject(
        self,
        text: str,
        target: ForegroundWindowInfo,
        *,
        paste_override: str = "auto",
    ) -> InjectionResult:
        if not text:
            return InjectionResult(success=True)

        with self._lock:
            if not _target_is_active(target):
                return _focus_lost()
            # 檢查 Windows UIPI：一般權限無法送鍵給系統管理員權限視窗
            if target.is_elevated and not self._self_elevated:
                if not set_clipboard_text(text):
                    return InjectionResult(success=False, message="無法存取剪貼簿")
                return InjectionResult(
                    success=False,
                    copied_only=True,
                    message="目標視窗為系統管理員權限，文字已複製到剪貼簿，請手動 Ctrl+V",
                )

            use_unicode = paste_override == "unicode" or (
                paste_override == "auto" and self._config.method == "unicode_typing"
            )
            if use_unicode:
                ok = _send_unicode_text(text, target)
                if ok is None:
                    return _focus_lost()
                if ok:
                    return InjectionResult(success=True)
                if not set_clipboard_text(text):
                    return InjectionResult(success=False, message="無法存取剪貼簿")
                return InjectionResult(
                    success=False,
                    copied_only=True,
                    message="直接輸入失敗，文字已複製到剪貼簿",
                )

            _wait_modifiers_released()
            if not _target_is_active(target):
                return _focus_lost()
            # 取消前一次尚未執行的背景還原，避免與本次貼上競爭
            self._restore_gen += 1
            if self._restore_timer is not None:
                self._restore_timer.cancel()
                self._restore_timer = None

            # 預設：安全剪貼簿貼上與背景非同步還原
            prev_text, has_non_text = (None, False)
            if self._config.restore_clipboard:
                prev_text, has_non_text = get_clipboard_text()

            if not set_clipboard_text(text):
                return InjectionResult(
                    success=False,
                    copied_only=False,
                    message="無法存取剪貼簿",
                )

            if paste_override == "ctrl+shift+v":
                use_shift = True
            elif paste_override == "ctrl+v":
                use_shift = False
            else:
                use_shift = self._is_terminal(target)
            ok = _send_paste_shortcut(target, use_shift=use_shift)
            if ok is None:
                if prev_text is not None and not has_non_text and get_clipboard_text()[0] == text:
                    set_clipboard_text(prev_text)
                return _focus_lost()

            if ok and self._config.restore_clipboard and prev_text is not None and not has_non_text:
                self._schedule_clipboard_restore(prev_text)

            if not ok:
                return InjectionResult(
                    success=False,
                    copied_only=True,
                    message="自動送出貼上失敗，文字已保留於剪貼簿",
                )
            return InjectionResult(success=True)
