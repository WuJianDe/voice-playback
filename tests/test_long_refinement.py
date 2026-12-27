"""驗證分段潤稿的邊界、降級與取消，不連線至真實模型。"""

import json
from concurrent.futures import CancelledError
from types import SimpleNamespace

import httpx
import pytest

from voice_playback.config import LLMConfig
from voice_playback.llm import openai_compat as llm


def reply(text, reason="stop"):
    choice = {"finish_reason": reason, "message": {"content": text}}
    return httpx.Response(200, json={"choices": [choice]})


def refiner(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return llm.OpenAICompatibleRefiner(LLMConfig(), client=client)


def test_split_keeps_words_links_code_and_whitespace():
    atoms = ["long_variable_name", "https://example.org/a?b=1", "`a = b + c`", "```x\ny```"]
    raw = "前言。 " + "  中文\n".join(atoms) + " 結束"
    parts = llm.split_long_transcript(raw, 26)
    assert "".join(parts) == raw
    assert all(len(p) <= 26 for p in parts)
    assert all(any(atom in p for p in parts) for atom in atoms)


def test_huge_url_is_preserved_without_sending():
    calls = []
    url = "https://example.org/" + "x" * 400
    result = refiner(lambda req: calls.append(req) or reply("改")).refine(url)
    assert result.degraded and result.text == url
    assert not calls


@pytest.mark.parametrize("reason", ["length", "content_filter"])
def test_truncated_text_cannot_replace_input(reason):
    client = refiner(lambda req: reply("只剩一半", reason))
    for result in [client.refine("原文"), client.edit_text("原文", "改寫")]:
        assert result.degraded and result.text == "原文"


def test_two_failures_stop_and_preserve_all_separators():
    calls = []
    raw = "Hello world.  中英混合。\n" * 100

    def timeout(req):
        calls.append(req)
        raise httpx.ReadTimeout("test")

    result = refiner(timeout).refine(raw)
    assert result.degraded and result.text == raw.strip()
    assert len(calls) == 2


def test_partial_success_and_budget(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(
        llm, "time", SimpleNamespace(monotonic=lambda: now[0], perf_counter=lambda: now[0])
    )
    timeouts = []

    def handler(req):
        timeouts.append(req.extensions["timeout"]["read"])
        now[0] += 59 if len(timeouts) == 1 else 2
        return reply("修正")

    raw = "甲" * 319 + " " + "乙" * 800
    result = refiner(handler).refine(raw)
    assert result.degraded and result.text == "修正 " + "乙" * 800
    assert timeouts == [pytest.approx(18.76), 1.0]


def test_all_parts_use_same_endpoint_model_and_key(monkeypatch):
    requests = []
    progress = []
    key = ["first"]
    monkeypatch.setattr(llm, "get_llm_api_key", lambda: key[0])

    def handler(req):
        requests.append(
            (req.url.host, json.loads(req.content)["model"], req.headers["authorization"])
        )
        key[0] = "second"
        client.update_config(LLMConfig(base_url="https://second.invalid", model="new"))
        return reply("ok")

    client = refiner(handler)
    client.update_config(LLMConfig(provider="cloud", base_url="https://first.invalid", model="old"))
    result = client.refine("字" * 750, on_progress=lambda i, n: progress.append((i, n)))
    assert result.text == "okokok"
    assert progress == [(1, 3), (2, 3), (3, 3)]
    assert requests == [("first.invalid", "old", "Bearer first")] * 3


def test_cancel_stops_after_inflight_request():
    requests = []
    client = refiner(lambda req: requests.append(req) or reply("第一段"))
    with pytest.raises(CancelledError):
        client.refine("字" * 800, cancelled=lambda: bool(requests))
    assert len(requests) == 1
