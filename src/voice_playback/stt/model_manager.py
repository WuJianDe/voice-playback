"""本機語音模型快取盤點、下載與實機測速管理模組（支援 SenseVoice ONNX 與 faster-whisper）。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from voice_playback.config import STTConfig
from voice_playback.platform.win32.cuda_dll import register_cuda_dll_directories
from voice_playback.stt.faster_whisper import resolve_model_id
from voice_playback.stt.sensevoice import (
    SenseVoiceEngine,
    download_sensevoice_model,
    is_sensevoice_downloaded,
)


@dataclass(frozen=True, slots=True)
class ModelPreset:
    alias: str
    display_name: str
    repo_id: str
    description: str


@dataclass(slots=True)
class ModelCacheStatus:
    preset: ModelPreset
    downloaded: bool
    size_mb: float


@dataclass(slots=True)
class BenchmarkResult:
    model_id: str
    resolved_id: str
    device: str
    compute_type: str
    load_sec: float
    cold_ms: int
    warm_ms: int


MODEL_PRESETS: tuple[ModelPreset, ...] = (
    ModelPreset(
        alias="sensevoice",
        display_name="SenseVoiceSmall INT8（實測 ~110ms，零 GPU 顯存）",
        repo_id="sherpa-onnx/sense-voice-small-int8",
        description="非自回歸 ONNX 引擎，幾乎瞬間出字且完全不佔 VRAM，搭純 GPU 4B 潤稿最順",
    ),
    ModelPreset(
        alias="turbo",
        display_name="Whisper Large-v3-Turbo（GPU 實測 ~235ms）",
        repo_id="mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        description="完整 large-v3 編碼器 + 4 層解碼器，中英技術混講原生準度極佳",
    ),
    ModelPreset(
        alias="breeze-asr-25",
        display_name="Breeze-ASR-25（台灣口音＋中英技術混講）",
        repo_id="phate334/Breeze-ASR-25-int8-CT2",
        description="聯發科研究微調，原生台灣繁體輸出與重度中英夾雜準度極高",
    ),
    ModelPreset(
        alias="medium",
        display_name="Whisper Medium（輕量快速）",
        repo_id="Systran/faster-whisper-medium",
        description="1.46 GB，RTX 5060 5 秒音訊約 260ms",
    ),
    ModelPreset(
        alias="large-v3",
        display_name="Whisper Large-v3（完整高精度）",
        repo_id="Systran/faster-whisper-large-v3",
        description="2.95 GB，多語言高精度",
    ),
    ModelPreset(
        alias="small",
        display_name="Whisper Small（極輕量省顯存）",
        repo_id="Systran/faster-whisper-small",
        description="464 MB，極省 VRAM 與 CPU 友善",
    ),
)


def _hf_hub_cache_dir() -> Path:
    return Path.home() / ".cache" / "huggingface" / "hub"


def _repo_cache_size_mb(repo_id: str) -> tuple[bool, float]:
    folder_name = "models--" + repo_id.replace("/", "--")
    repo_dir = _hf_hub_cache_dir() / folder_name
    if not repo_dir.is_dir():
        return False, 0.0
    total_bytes = sum(f.stat().st_size for f in repo_dir.rglob("*") if f.is_file())
    has_model_bin = any(f.name == "model.bin" for f in repo_dir.rglob("model.bin"))
    return has_model_bin and total_bytes > 10 * 1024 * 1024, round(total_bytes / (1024 * 1024), 1)


def list_model_statuses() -> list[ModelCacheStatus]:
    """掃描本機快取並回傳各預設模型的下載狀態與占用空間。"""
    statuses: list[ModelCacheStatus] = []
    for preset in MODEL_PRESETS:
        if preset.alias == "sensevoice":
            downloaded, size_mb = is_sensevoice_downloaded()
        else:
            downloaded, size_mb = _repo_cache_size_mb(preset.repo_id)
        statuses.append(ModelCacheStatus(preset=preset, downloaded=downloaded, size_mb=size_mb))
    return statuses


def download_stt_model(model_id: str) -> str:
    """下載指定語音模型至本機並回傳路徑。"""
    if model_id.strip().lower() == "sensevoice":
        return str(download_sensevoice_model())

    register_cuda_dll_directories()
    from faster_whisper.utils import download_model

    resolved = resolve_model_id(model_id)
    return str(download_model(resolved))


def benchmark_stt_model(
    model_id: str,
    *,
    device: str = "cuda",
    compute_type: str = "float16",
    local_only: bool = False,
) -> BenchmarkResult:
    """在指定裝置上實測模型載入、首次與熱機推論延遲（5 秒測試音訊）。"""
    audio = (
        np.sin(2 * np.pi * 440 * np.linspace(0, 5, 16000 * 5, dtype=np.float32)) * 0.03
    ).astype(np.float32)

    if model_id.strip().lower() == "sensevoice":
        engine = SenseVoiceEngine(STTConfig(engine="sensevoice"))
        t0 = time.perf_counter()
        engine.warmup()
        load_sec = time.perf_counter() - t0
        r1 = engine.transcribe(audio, 16000)
        r2 = engine.transcribe(audio, 16000)
        engine.unload()
        return BenchmarkResult(
            model_id="sensevoice",
            resolved_id="sensevoice-small-int8",
            device="cpu-onnx",
            compute_type="int8",
            load_sec=round(load_sec, 2),
            cold_ms=r1.latency_ms,
            warm_ms=r2.latency_ms,
        )

    register_cuda_dll_directories()
    from faster_whisper import WhisperModel

    resolved = resolve_model_id(model_id)
    t0 = time.perf_counter()
    model = WhisperModel(
        resolved,
        device=device,
        compute_type=compute_type,
        local_files_only=local_only,
    )
    load_sec = time.perf_counter() - t0

    times_ms: list[int] = []
    for _ in range(2):
        ta = time.perf_counter()
        segs, _ = model.transcribe(
            audio,
            language="zh",
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
        )
        list(segs)
        times_ms.append(int((time.perf_counter() - ta) * 1000))

    return BenchmarkResult(
        model_id=model_id,
        resolved_id=resolved,
        device=device,
        compute_type=compute_type,
        load_sec=round(load_sec, 2),
        cold_ms=times_ms[0],
        warm_ms=times_ms[1],
    )
