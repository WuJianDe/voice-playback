"""長錄音穩定性與效能保護測試：O(1) 尾部快照、≤25s VAD 自然分段、長文分段潤稿與 4096 上下文。"""

from pathlib import Path

import httpx
import numpy as np

from voice_playback.audio.recorder import AudioRecorder
from voice_playback.audio.vad import group_speech_chunks
from voice_playback.config import LLMConfig
from voice_playback.llm.local_server import build_llama_server_args
from voice_playback.llm.openai_compat import OpenAICompatibleRefiner, split_long_transcript


def test_recorder_snapshot_uses_tail_slice_only() -> None:
    rec = AudioRecorder(sample_rate=16000)
    rec._recording = True
    # 模擬 60 秒錄音（2000 個 30ms chunk，每塊 480 samples）
    rec._chunks = [np.full(480, float(i), dtype=np.float32) for i in range(2000)]

    tail, total_ms = rec.get_audio_snapshot(max_tail_seconds=5.0)
    assert total_ms == 60_000
    assert len(tail) == 16000 * 5
    # 最後一個取樣應來自最後一塊 chunk (1999.0)
    assert tail[-1] == 1999.0


def test_vad_group_speech_chunks_respects_25s_cap() -> None:
    sr = 16000
    # 4 段各 10 秒語音 -> 應合併為 [20s, 20s]
    segs = [np.ones(sr * 10, dtype=np.float32) for _ in range(4)]
    grouped = group_speech_chunks(segs, sample_rate=sr, max_chunk_seconds=25.0)
    assert [len(g) // sr for g in grouped] == [20, 20]

    # 單段 60 秒無停頓 -> 安全切分為 [25s, 25s, 10s]
    continuous = [np.ones(sr * 60, dtype=np.float32)]
    split = group_speech_chunks(continuous, sample_rate=sr, max_chunk_seconds=25.0)
    assert [len(g) // sr for g in split] == [25, 25, 10]


def test_split_long_transcript_and_chunked_llm_refinement() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "model": "qwen3-4b-fast",
                "choices": [{"message": {"content": f"已潤稿第{calls}段。"}}],
            },
        )

    long_text = "這是一段很長的測試語音內容用來驗證長錄音分段潤稿功能。" * 25  # ~650 chars
    parts = split_long_transcript(long_text, max_chars=320)
    assert len(parts) >= 2
    assert all(len(p) <= 320 for p in parts)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    refiner = OpenAICompatibleRefiner(LLMConfig(enabled=True), client=client)
    res = refiner.refine(long_text)
    assert res.degraded is False
    assert calls == len(parts)
    assert "已潤稿第1段。" in res.text
    assert f"已潤稿第{calls}段。" in res.text


def test_llama_server_uses_4096_ctx_for_long_recordings() -> None:
    args = build_llama_server_args(
        server_bin=Path("llama-server.exe"),
        model_path=Path("model.gguf"),
        port=18181,
    )
    idx = args.index("--ctx-size")
    assert args[idx + 1] == "4096"


def test_vad_uses_real_pause_boundaries(monkeypatch) -> None:
    from faster_whisper import vad

    from voice_playback.audio.vad import VoiceActivityDetector

    sr = 16000
    stamps = [{"start": i * sr, "end": (i + 10) * sr} for i in range(0, 44, 11)]
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda *a, **kw: stamps)
    source = np.arange(sr * 44, dtype=np.float32)
    result = VoiceActivityDetector().process(source)
    assert [len(c) for c in result.chunks] == [20 * sr, 20 * sr]
    assert result.speech_ms == 40000
    expected = np.concatenate([source[t["start"] : t["end"]] for t in stamps])
    np.testing.assert_array_equal(result.audio, expected)


def test_vad_failure_rebalances_short_tail_without_losing_samples(monkeypatch) -> None:
    from faster_whisper import vad

    from voice_playback.audio.vad import VoiceActivityDetector

    def fail(*args, **kwargs):
        raise RuntimeError("VAD offline")

    monkeypatch.setattr(vad, "get_speech_timestamps", fail)
    source = np.arange(16000 * 50 + 100, dtype=np.float32)
    result = VoiceActivityDetector().process(source)
    assert [len(c) for c in result.chunks] == [400000, 200050, 200050]
    np.testing.assert_array_equal(result.audio, source)


def test_thirty_minutes_without_full_buffer_copy() -> None:
    source = np.broadcast_to(np.float32(1), 16000 * 1800)
    parts = group_speech_chunks([source])
    assert len(parts) == 72
    assert all(len(c) == 400000 and np.shares_memory(c, source) for c in parts)


def test_cancel_does_not_assemble_long_audio(monkeypatch):
    from unittest.mock import Mock

    rec = AudioRecorder()
    rec._recording = True
    rec._callbacks_in_session = 60000
    rec._chunks = [np.zeros(480, dtype=np.float32)] * 60000
    concat = Mock(side_effect=AssertionError("取消時不需合併音訊"))
    monkeypatch.setattr(np, "concatenate", concat)
    rec.cancel()
    assert not rec.is_recording and not rec._chunks
    concat.assert_not_called()


def test_recording_limit_is_triggered_once(monkeypatch):
    import threading

    from voice_playback.audio import recorder

    finished = threading.Event()
    callbacks = []

    def stop():
        callbacks.append(True)
        finished.set()

    rec = AudioRecorder(max_seconds=5, on_max_duration=stop)
    rec._recording = True
    rec._started_at = 10.0
    sample = np.zeros((480, 1), dtype=np.float32)
    monkeypatch.setattr(recorder.time, "monotonic", lambda: 14.9)
    rec._audio_callback(sample, 480, None, 0)
    assert not rec._max_triggered
    monkeypatch.setattr(recorder.time, "monotonic", lambda: 15.0)
    rec._audio_callback(sample, 480, None, 0)
    rec._audio_callback(sample, 480, None, 0)
    assert finished.wait(2) and callbacks == [True]
