"""極速方案 B 單元測試：SenseVoice 清理、純 GPU 4B 參數組裝、預熱緩衝與非同步剪貼簿還原。"""

from pathlib import Path

import numpy as np

from voice_playback.audio.recorder import AudioRecorder
from voice_playback.llm.local_server import build_llama_server_args, is_fast_4b_downloaded
from voice_playback.stt.sensevoice import is_sensevoice_downloaded, strip_sensevoice_meta


def test_strip_sensevoice_meta_tokens() -> None:
    raw = "<|zh|><|NEUTRAL|><|Speech|><|withitn|>這個轉譯速度很快"
    assert strip_sensevoice_meta(raw) == "這個轉譯速度很快"


def test_sensevoice_cache_check_empty_dir(tmp_path: Path) -> None:
    ok, size_mb = is_sensevoice_downloaded(tmp_path)
    assert ok is False
    assert size_mb == 0.0


def test_pure_gpu_llama_server_args_no_cpu_moe() -> None:
    args = build_llama_server_args(
        server_bin=Path(r"D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe"),
        model_path=Path(r"D:\Local-LLM\voice-playback-models\llm\model.gguf"),
        port=18181,
    )
    assert "--n-gpu-layers" in args
    assert "99" in args
    assert "--cpu-moe" not in args
    assert "--flash-attn" in args
    assert "18181" in args


def test_fast_4b_download_check_missing(tmp_path: Path) -> None:
    ok, size_mb = is_fast_4b_downloaded(tmp_path / "missing.gguf")
    assert ok is False
    assert size_mb == 0.0


def test_audio_recorder_pre_roll_buffer_preserved_on_start() -> None:
    recorder = AudioRecorder(sample_rate=16000, prewarm_stream=True, pre_roll_ms=90)
    # 模擬常駐串流已開啟並持續寫入 pre_roll
    recorder._stream = object()  # type: ignore[assignment]
    chunk = np.ones((480, 1), dtype=np.float32) * 0.25
    recorder._audio_callback(chunk, 480, None, 0)  # type: ignore[arg-type]
    recorder._audio_callback(chunk, 480, None, 0)  # type: ignore[arg-type]

    recorder.start()
    recorder._audio_callback(chunk, 480, None, 0)  # type: ignore[arg-type]
    audio, duration_ms = recorder.stop()
    assert len(audio) == 480 * 3
    assert duration_ms == 90
    recorder._stream = None


def test_audio_recorder_aborts_dead_stream_without_hanging() -> None:
    events: list[str] = []

    class _FakeDeadStream:
        def stop(self) -> None:
            events.append("stop")

        def abort(self) -> None:
            events.append("abort")

        def close(self) -> None:
            events.append("close")

    recorder = AudioRecorder(sample_rate=16000, prewarm_stream=True)
    recorder._stream = _FakeDeadStream()  # type: ignore[assignment]
    recorder.start()
    # 模擬整個錄音期間 0 個 callback（麥克風休眠／斷線）
    audio, duration_ms = recorder.stop()
    assert len(audio) == 0
    assert duration_ms == 0
    assert events == ["abort", "close"]
    assert recorder._stream is None
