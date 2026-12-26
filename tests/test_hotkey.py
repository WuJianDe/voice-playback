"""Win32 快捷鍵解析與狀態機（Push-to-Talk / Toggle / Hybrid / Esc 取消）測試。"""

import time

import pytest

from voice_playback.platform.win32.hotkey import (
    WM_KEYDOWN,
    WM_KEYUP,
    GlobalHotkeyListener,
    parse_hotkey,
)


def test_parse_hotkey_variants() -> None:
    hk = parse_hotkey("ctrl+shift+space")
    assert len(hk.tokens) == 3
    assert hk.matches({0xA2, 0xA0, 0x20})
    assert not hk.matches({0xA2, 0x20})

    # 驗證 Windows 字母鍵 VK 對應大寫 ASCII（VK_Z = 0x5A）
    ctrl_z = parse_hotkey("ctrl+z")
    assert ctrl_z.matches({0xA2, 0x5A})
    assert not ctrl_z.matches({0xA2, 0x7A})

    with pytest.raises(ValueError):
        parse_hotkey("unknown_key_xyz")


def test_ctrl_z_push_to_talk_triggers_and_suppresses_z() -> None:
    events: list[str] = []
    listener = GlobalHotkeyListener(
        dictation_key="ctrl+z",
        trigger_mode="push_to_talk",
        on_start=lambda: events.append("start"),
        on_stop=lambda: events.append("stop"),
        on_cancel=lambda: events.append("cancel"),
    )
    listener._dispatch = lambda cb: cb()  # type: ignore[method-assign]

    listener._handle_key_event(WM_KEYDOWN, 0xA2)  # Left Ctrl
    assert listener._handle_key_event(WM_KEYDOWN, 0x5A) is True  # VK_Z
    listener._handle_key_event(WM_KEYUP, 0x5A)
    listener._handle_key_event(WM_KEYUP, 0xA2)
    assert events == ["start", "stop"]


def test_push_to_talk_and_escape_cancel() -> None:
    events: list[str] = []
    listener = GlobalHotkeyListener(
        dictation_key="right_alt",
        cancel_key="escape",
        trigger_mode="push_to_talk",
        on_start=lambda: events.append("start"),
        on_stop=lambda: events.append("stop"),
        on_cancel=lambda: events.append("cancel"),
    )
    # 同步直接呼叫以測試狀態邏輯，不開額外執行緒競爭
    listener._dispatch = lambda cb: cb()  # type: ignore[method-assign]

    # 按下 Right Alt (0xA5) 應開始並抑制原生 Alt 選單事件
    assert listener._handle_key_event(WM_KEYDOWN, 0xA5) is True
    # 按住重複 keydown 不應重複觸發 start
    assert listener._handle_key_event(WM_KEYDOWN, 0xA5) is True
    # 放開 Right Alt 應結束錄音
    assert listener._handle_key_event(WM_KEYUP, 0xA5) is True
    assert events == ["start", "stop"]

    # 待機時按 Esc 不應被攔截
    assert listener._handle_key_event(WM_KEYDOWN, 0x1B) is False

    # 錄音中按 Esc 應取消並抑制 Esc
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    assert listener._handle_key_event(WM_KEYDOWN, 0x1B) is True
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start", "stop", "start", "cancel"]


def test_toggle_and_hybrid_modes() -> None:
    events: list[str] = []
    listener = GlobalHotkeyListener(
        dictation_key="right_alt",
        trigger_mode="toggle",
        on_start=lambda: events.append("start"),
        on_stop=lambda: events.append("stop"),
        on_cancel=lambda: events.append("cancel"),
    )
    listener._dispatch = lambda cb: cb()  # type: ignore[method-assign]

    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start"]
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start", "stop"]

    # Hybrid：短按切換、長按放開自動結束
    events.clear()
    listener.configure(
        dictation_key="right_alt",
        cancel_key="escape",
        trigger_mode="hybrid",
        hybrid_hold_ms=80,
    )
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start"]  # 短按留在錄音狀態
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start", "stop"]

    # 長按超過 80ms 放開自動 stop
    events.clear()
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    time.sleep(0.1)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["start", "stop"]
