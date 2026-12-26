"""LLM 潤稿客戶端防幻覺護欄、關閉思考模式與超時降級測試。"""

import json

import httpx

from voice_playback.config import LLMConfig
from voice_playback.llm.openai_compat import OpenAICompatibleRefiner, sanitize_llm_output


def test_sanitize_strips_think_and_transcript_tags() -> None:
    raw = "<think>我先思考一下...</think>\n<transcript>我本機有什麼模型可以跑？</transcript>"
    assert sanitize_llm_output(raw) == "我本機有什麼模型可以跑？"


def test_local_qwen4_sends_disable_thinking_and_xml_wrapper() -> None:
    captured_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "Qwen4-35B-A3B",
                "choices": [
                    {"message": {"content": "我本機有什麼可以跑的？因為我想要轉譯速度快一點。"}}
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cfg = LLMConfig(enabled=True, provider="local", disable_thinking=True)
    refiner = OpenAICompatibleRefiner(cfg, client=client)

    res = refiner.refine("呃我本季有什麼可以跑的因為我想要轉移速度快一點")
    assert res.degraded is False
    assert res.text == "我本機有什麼可以跑的？因為我想要轉譯速度快一點。"
    assert captured_body["chat_template_kwargs"] == {"enable_thinking": False}
    assert "<transcript>" in captured_body["messages"][1]["content"]


def test_length_explosion_guardrail_falls_back_to_raw() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        long_answer = (
            "這是一個超長的自動回答，模擬模型沒有遵守潤稿規則反而直接開始長篇大論回答使用者問題。"
            * 8
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": long_answer}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(LLMConfig(enabled=True, max_length_ratio=2.0), client=client)

    original = "請問明天台北天氣如何"
    res = refiner.refine(original)
    assert res.degraded is True
    assert res.text == original


def test_timeout_gracefully_degrades_to_raw() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(LLMConfig(enabled=True, timeout_seconds=2.0), client=client)

    original = "測試超時自動降級輸出原文"
    res = refiner.refine(original)
    assert res.degraded is True
    assert res.text == original
    assert "超時" in res.reason


def test_health_check_parses_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "Qwen4-35B-A3B-Q4_K_M"}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(LLMConfig(), client=client)
    ok, msg = refiner.check_health()
    assert ok is True
    assert "Qwen4-35B-A3B-Q4_K_M" in msg
