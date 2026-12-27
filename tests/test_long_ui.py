"""送鍵前的前景視窗防護，所有剪貼簿與鍵盤操作均模擬。"""

from unittest.mock import Mock

import pytest

from voice_playback.config import InjectionConfig
from voice_playback.platform.win32 import injector
from voice_playback.platform.win32.window import ForegroundWindowInfo


@pytest.mark.parametrize("mode", ["ctrl+v", "unicode"])
@pytest.mark.parametrize(("hwnd", "pid"), [(2, 9), (1, 10), (0, 0)])
@pytest.mark.parametrize("during_wait", [True, False])
def test_focus_change_blocks_send(monkeypatch, mode, hwnd, pid, during_wait):
    target = ForegroundWindowInfo(1, "", "test", 9, False)
    other = ForegroundWindowInfo(hwnd, "", "test", pid, False)
    active = [target if during_wait else other]
    send = Mock()
    clipboard = ["先前的內容"]

    def change():
        active[0] = other

    def write(text):
        clipboard[0] = text
        return True

    monkeypatch.setattr(injector, "get_foreground_window_info", lambda: active[0])
    monkeypatch.setattr(injector, "_wait_modifiers_released", change)
    monkeypatch.setattr(injector, "get_clipboard_text", lambda: (clipboard[0], False))
    monkeypatch.setattr(injector, "set_clipboard_text", write)
    monkeypatch.setattr(injector, "_send_inputs", send)
    result = injector.TextInjector(InjectionConfig()).inject("測試", target, paste_override=mode)
    assert not result.success and not result.copied_only
    send.assert_not_called()
    assert clipboard == ["先前的內容"]


@pytest.mark.parametrize("mode", ["ctrl+v", "ctrl+shift+v", "unicode"])
def test_original_window_still_receives_input(monkeypatch, mode):
    target = ForegroundWindowInfo(1, "", "test", 9, False)
    send = Mock(side_effect=len)
    monkeypatch.setattr(injector, "get_foreground_window_info", lambda: target)
    monkeypatch.setattr(injector, "_wait_modifiers_released", lambda: None)
    monkeypatch.setattr(injector, "set_clipboard_text", lambda text: True)
    monkeypatch.setattr(injector, "_send_inputs", send)
    writer = injector.TextInjector(InjectionConfig(restore_clipboard=False))
    assert writer.inject("測試", target, paste_override=mode).success
    send.assert_called_once()


def test_focus_change_after_clipboard_write_restores_previous_text(monkeypatch):
    target = ForegroundWindowInfo(1, "", "test", 9, False)
    other = ForegroundWindowInfo(2, "", "test", 9, False)
    current = [target]
    clipboard = ["先前的內容"]

    def write(text):
        clipboard[0] = text
        current[0] = other
        return True

    send = Mock()
    monkeypatch.setattr(injector, "get_foreground_window_info", lambda: current[0])
    monkeypatch.setattr(injector, "_wait_modifiers_released", lambda: None)
    monkeypatch.setattr(injector, "get_clipboard_text", lambda: (clipboard[0], False))
    monkeypatch.setattr(injector, "set_clipboard_text", write)
    monkeypatch.setattr(injector, "_send_inputs", send)
    result = injector.TextInjector(InjectionConfig()).inject("測試", target)
    assert not result.success and clipboard == ["先前的內容"]
    send.assert_not_called()
