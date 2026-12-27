"""Windows 低階全域鍵盤監聽（WH_KEYBOARD_LL），支援 Push-to-Talk、Toggle 與 Hybrid 模式。"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass

from voice_playback.config import TriggerMode

logger = logging.getLogger(__name__)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x00000010

# 虛擬鍵碼對照（支援區分左右修飾鍵）
KEY_NAME_TO_VKS: dict[str, frozenset[int]] = {
    "right_alt": frozenset({0xA5}),
    "ralt": frozenset({0xA5}),
    "left_alt": frozenset({0xA4}),
    "lalt": frozenset({0xA4}),
    "alt": frozenset({0xA4, 0xA5, 0x12}),
    "right_ctrl": frozenset({0xA3}),
    "rctrl": frozenset({0xA3}),
    "left_ctrl": frozenset({0xA2}),
    "lctrl": frozenset({0xA2}),
    "ctrl": frozenset({0xA2, 0xA3, 0x11}),
    "right_shift": frozenset({0xA1}),
    "rshift": frozenset({0xA1}),
    "left_shift": frozenset({0xA0}),
    "lshift": frozenset({0xA0}),
    "shift": frozenset({0xA0, 0xA1, 0x10}),
    "win": frozenset({0x5B, 0x5C}),
    "left_win": frozenset({0x5B}),
    "right_win": frozenset({0x5C}),
    "space": frozenset({0x20}),
    "escape": frozenset({0x1B}),
    "esc": frozenset({0x1B}),
    "caps_lock": frozenset({0x14}),
    "tab": frozenset({0x09}),
    "pause": frozenset({0x13}),
    "scroll_lock": frozenset({0x91}),
    "insert": frozenset({0x2D}),
    **{f"f{i}": frozenset({0x6F + i}) for i in range(1, 13)},
    # Windows VK_A..VK_Z 對應大寫 ASCII 0x41..0x5A
    **{chr(c).lower(): frozenset({c}) for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): frozenset({0x30 + d}) for d in range(10)},
}


@dataclass(frozen=True, slots=True)
class ParsedHotkey:
    """一組快捷鍵規格：每個 token 對應一組允許的 VK（例如 'ctrl' 接受左/右 Ctrl）。"""

    raw: str
    tokens: tuple[frozenset[int], ...]

    @property
    def is_single_key(self) -> bool:
        return len(self.tokens) == 1

    @property
    def primary_vks(self) -> frozenset[int]:
        return self.tokens[-1]

    def matches(self, pressed_vks: set[int]) -> bool:
        return all(bool(token & pressed_vks) for token in self.tokens)

    def contains_vk(self, vk: int) -> bool:
        return any(vk in token for token in self.tokens)


def parse_hotkey(spec: str) -> ParsedHotkey:
    """解析快捷鍵設定字串（如 'right_alt'、'ctrl+win'、'ctrl+shift+space'）。"""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError("快捷鍵設定不可為空")
    tokens: list[frozenset[int]] = []
    for part in parts:
        vks = KEY_NAME_TO_VKS.get(part)
        if vks is None:
            raise ValueError(f"不支援的按鍵名稱：{part}")
        tokens.append(vks)
    return ParsedHotkey(raw=spec, tokens=tuple(tokens))


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


class GlobalHotkeyListener:
    """在獨立訊息迴圈執行緒中運作的 Win32 全域快捷鍵監聽器。"""

    def __init__(
        self,
        *,
        dictation_key: str = "right_alt",
        edit_command_key: str = "",
        cancel_key: str = "escape",
        trigger_mode: TriggerMode = "push_to_talk",
        hybrid_hold_ms: int = 350,
        on_start: Callable[[], None],
        on_stop: Callable[[], None],
        on_cancel: Callable[[], None],
        on_edit_start: Callable[[], None] | None = None,
    ) -> None:
        self._dictation = parse_hotkey(dictation_key)
        self._edit_cmd = parse_hotkey(edit_command_key) if edit_command_key.strip() else None
        self._cancel = parse_hotkey(cancel_key)
        self._trigger_mode: TriggerMode = trigger_mode
        self._hybrid_hold_ms = hybrid_hold_ms
        self._on_start = on_start
        self._on_stop = on_stop
        self._on_cancel = on_cancel
        self._on_edit_start = on_edit_start

        self._lock = threading.RLock()
        self._paused = False
        self._recording_active = False
        self._processing_cancel: threading.Event | None = None
        self._hotkey_engaged = False
        self._engaged_kind: str | None = None
        self._pressed_at = 0.0
        self._pressed_vks: set[int] = set()

        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hook_handle: int = 0
        self._ready_event = threading.Event()
        self._hook_proc_ref: object | None = None

    def configure(
        self,
        *,
        dictation_key: str,
        cancel_key: str,
        trigger_mode: TriggerMode,
        hybrid_hold_ms: int,
        edit_command_key: str = "",
    ) -> None:
        with self._lock:
            self._dictation = parse_hotkey(dictation_key)
            self._edit_cmd = parse_hotkey(edit_command_key) if edit_command_key.strip() else None
            self._cancel = parse_hotkey(cancel_key)
            self._trigger_mode = trigger_mode
            self._hybrid_hold_ms = hybrid_hold_ms
            self._hotkey_engaged = False
            self._engaged_kind = None
            self._pressed_vks.clear()

    def set_processing_cancel(self, event: threading.Event | None) -> None:
        """處理期間只需設定旗標，避免背景回呼延遲到下一次錄音。"""
        with self._lock:
            self._processing_cancel = event

    def set_recording_state(self, active: bool) -> None:
        """由外部控制器同步錄音狀態（例如達上限自動停止時）。"""
        with self._lock:
            self._recording_active = active
            if not active:
                self._hotkey_engaged = False
                self._engaged_kind = None

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            self._hotkey_engaged = False
            self._pressed_vks.clear()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pressed_vks.clear()

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="win32-hotkey-hook", daemon=True
        )
        self._thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self) -> None:
        tid = self._thread_id
        if tid:
            user32 = ctypes.windll.user32
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _dispatch(self, callback: Callable[[], None]) -> None:
        threading.Thread(target=callback, daemon=True).start()

    def _run_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            _HOOKPROC,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        self._thread_id = int(kernel32.GetCurrentThreadId())

        def _low_level_proc(n_code: int, w_param: int, l_param: int) -> int:
            suppress = False
            if n_code == 0:
                kb = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                # 忽略程式自身 SendInput 注入的模擬按鍵
                if not (kb.flags & LLKHF_INJECTED):
                    suppress = self._handle_key_event(int(w_param), int(kb.vkCode))
            if suppress:
                return 1
            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))

        hook_proc = _HOOKPROC(_low_level_proc)
        self._hook_proc_ref = hook_proc
        self._hook_handle = int(user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc, 0, 0))
        if not self._hook_handle:
            logger.error("註冊 Windows 全域鍵盤 Hook 失敗 (error=%s)", ctypes.get_last_error())
            self._ready_event.set()
            return

        logger.info("全域快捷鍵監聽已啟動（%s / %s）", self._dictation.raw, self._trigger_mode)
        self._ready_event.set()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = 0
            self._hook_proc_ref = None
            self._thread_id = 0

    def _handle_key_event(self, msg_type: int, vk: int) -> bool:
        is_down = msg_type in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = msg_type in (WM_KEYUP, WM_SYSKEYUP)
        if not (is_down or is_up):
            return False

        action: Callable[[], None] | None = None
        suppress = False

        with self._lock:
            if self._paused:
                return False

            if is_down:
                self._pressed_vks.add(vk)

                if self._processing_cancel is not None and self._cancel.matches(self._pressed_vks):
                    self._processing_cancel.set()
                    return True

                # 錄音中按下取消鍵（Esc）
                if self._recording_active and self._cancel.matches(self._pressed_vks):
                    self._recording_active = False
                    self._hotkey_engaged = False
                    self._engaged_kind = None
                    action = self._on_cancel
                    suppress = True
                else:
                    matched_kind: str | None = None
                    matched_hk: ParsedHotkey | None = None
                    if (
                        self._edit_cmd is not None
                        and self._on_edit_start is not None
                        and self._edit_cmd.matches(self._pressed_vks)
                    ):
                        matched_kind = "edit"
                        matched_hk = self._edit_cmd
                    elif self._dictation.matches(self._pressed_vks):
                        matched_kind = "dictate"
                        matched_hk = self._dictation

                    if matched_hk is not None and matched_kind is not None:
                        if vk in matched_hk.primary_vks:
                            suppress = True
                        if not self._hotkey_engaged:
                            self._hotkey_engaged = True
                            self._engaged_kind = matched_kind
                            self._pressed_at = time.monotonic()
                            start_cb = (
                                self._on_edit_start
                                if matched_kind == "edit" and self._on_edit_start is not None
                                else self._on_start
                            )
                            if self._trigger_mode == "push_to_talk":
                                if not self._recording_active:
                                    self._recording_active = True
                                    action = start_cb
                            elif self._trigger_mode in ("toggle", "hybrid"):
                                if self._recording_active:
                                    self._recording_active = False
                                    action = self._on_stop
                                else:
                                    self._recording_active = True
                                    action = start_cb
            else:
                self._pressed_vks.discard(vk)
                active_hk = self._edit_cmd if self._engaged_kind == "edit" else self._dictation
                if (
                    active_hk is not None
                    and active_hk.is_single_key
                    and vk in active_hk.primary_vks
                    and self._hotkey_engaged
                ):
                    suppress = True

                if (
                    self._hotkey_engaged
                    and active_hk is not None
                    and not active_hk.matches(self._pressed_vks)
                ):
                    held_ms = (time.monotonic() - self._pressed_at) * 1000.0
                    self._hotkey_engaged = False
                    self._engaged_kind = None
                    if self._trigger_mode == "push_to_talk" and self._recording_active:
                        self._recording_active = False
                        action = self._on_stop
                    elif (
                        self._trigger_mode == "hybrid"
                        and self._recording_active
                        and held_ms >= self._hybrid_hold_ms
                    ):
                        self._recording_active = False
                        action = self._on_stop

        if action is not None:
            self._dispatch(action)
        return suppress
