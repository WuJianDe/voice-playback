"""Speak-to-Edit 雙快捷鍵與 LLM 語音改寫測試。"""

import json

import httpx

from voice_playback.config import LLMConfig
from voice_playback.llm.openai_compat import OpenAICompatibleRefiner
from voice_playback.platform.win32.hotkey import WM_KEYDOWN, WM_KEYUP, GlobalHotkeyListener


def test_dual_hotkey_triggers_edit_and_dictation_independently() -> None:
    events: list[str] = []
    listener = GlobalHotkeyListener(
        dictation_key="right_alt",
        edit_command_key="ctrl+shift+space",
        trigger_mode="push_to_talk",
        on_start=lambda: events.append("dictate_start"),
        on_stop=lambda: events.append("stop"),
        on_cancel=lambda: events.append("cancel"),
        on_edit_start=lambda: events.append("edit_start"),
    )
    listener._dispatch = lambda cb: cb()  # type: ignore[method-assign]

    # 按住 Ctrl + Shift + Space 應觸發 edit_start，放開 Space 應觸發 stop
    listener._handle_key_event(WM_KEYDOWN, 0xA2)  # Left Ctrl
    listener._handle_key_event(WM_KEYDOWN, 0xA0)  # Left Shift
    assert listener._handle_key_event(WM_KEYDOWN, 0x20) is True  # Space
    listener._handle_key_event(WM_KEYUP, 0x20)
    listener._handle_key_event(WM_KEYUP, 0xA0)
    listener._handle_key_event(WM_KEYUP, 0xA2)
    assert events == ["edit_start", "stop"]

    # Right Alt 仍正常觸發一般語音輸入
    listener._handle_key_event(WM_KEYDOWN, 0xA5)
    listener._handle_key_event(WM_KEYUP, 0xA5)
    assert events == ["edit_start", "stop", "dictate_start", "stop"]


def test_edit_text_sends_selected_and_instruction_xml() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "qwen4",
                "choices": [
                    {"message": {"content": "Please let me know if tomorrow afternoon works."}}
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(
        LLMConfig(provider="local", disable_thinking=True), client=client
    )

    res = refiner.edit_text("請問明天下午方便嗎", "幫我翻成自然簡短的英文")
    assert res.degraded is False
    assert "tomorrow afternoon" in res.text
    assert captured["chat_template_kwargs"] == {"enable_thinking": False}
    user_msg = captured["messages"][1]["content"]
    assert "<selected_text>" in user_msg
    assert "<instruction>" in user_msg


def test_edit_text_connection_failure_preserves_original() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(LLMConfig(), client=client)

    res = refiner.edit_text("原始選取文字", "改正式一點")
    assert res.degraded is True
    assert res.text == "原始選取文字"
