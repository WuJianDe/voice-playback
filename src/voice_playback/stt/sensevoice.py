"""SenseVoiceSmall（sherpa-onnx INT8）極速非自回歸語音辨識引擎。

不佔用任何 GPU VRAM（約 230 MB RAM），5 秒語音在 CPU 上即可於 ~40–80ms 完成辨識。
"""

from __future__ import annotations

import gc
import logging
import os
import re
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from voice_playback.config import STTConfig, get_models_dir
from voice_playback.core.hallucination import filter_hallucination
from voice_playback.stt.base import STTResult
from voice_playback.stt.text_normalizer import normalize_transcript

logger = logging.getLogger(__name__)

SENSEVOICE_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
)
SENSEVOICE_DIR_NAME = "sensevoice-small-int8"
_META_TOKEN_RE = re.compile(r"<\|[^|]+?\|>")


def get_sensevoice_dir(models_root: Path | None = None) -> Path:
    root = models_root or get_models_dir()
    return root / SENSEVOICE_DIR_NAME


def is_sensevoice_downloaded(models_root: Path | None = None) -> tuple[bool, float]:
    model_dir = get_sensevoice_dir(models_root)
    model_file = model_dir / "model.int8.onnx"
    tokens_file = model_dir / "tokens.txt"
    if not (model_file.is_file() and tokens_file.is_file()):
        return False, 0.0
    total_bytes = sum(f.stat().st_size for f in model_dir.rglob("*") if f.is_file())
    return True, round(total_bytes / (1024 * 1024), 1)


def download_sensevoice_model(models_root: Path | None = None) -> Path:
    """下載並安全解壓官方 SenseVoiceSmall INT8 ONNX 模型。"""
    dest_dir = get_sensevoice_dir(models_root)
    ok, _ = is_sensevoice_downloaded(models_root)
    if ok:
        return dest_dir

    dest_dir.mkdir(parents=True, exist_ok=True)
    logger.info("開始下載 SenseVoiceSmall INT8 ONNX 模型至 %s", dest_dir)

    with tempfile.NamedTemporaryFile(suffix=".tar.bz2", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        with httpx.Client(follow_redirects=True, timeout=180.0) as client:
            with client.stream("GET", SENSEVOICE_ARCHIVE_URL) as resp:
                resp.raise_for_status()
                with tmp_path.open("wb") as out_f:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        out_f.write(chunk)

        with tarfile.open(tmp_path, "r:bz2") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                name = Path(member.name).name
                if name not in ("model.int8.onnx", "tokens.txt"):
                    continue
                src = tf.extractfile(member)
                if src is None:
                    continue
                target_file = dest_dir / name
                with src, target_file.open("wb") as dst:
                    dst.write(src.read())

        ok_after, _ = is_sensevoice_downloaded(models_root)
        if not ok_after:
            raise RuntimeError("解壓後缺少 model.int8.onnx 或 tokens.txt")
        logger.info("SenseVoiceSmall 模型下載與解壓完成：%s", dest_dir)
        return dest_dir
    finally:
        tmp_path.unlink(missing_ok=True)


def strip_sensevoice_meta(text: str) -> str:
    """移除 SenseVoice 偶發殘留的語種／情緒標記（如 <|zh|><|NEUTRAL|>）。"""
    return _META_TOKEN_RE.sub("", text).strip()


class SenseVoiceEngine:
    """基於 sherpa-onnx 的極速非自回歸 SenseVoiceSmall 引擎（零 VRAM）。"""

    def __init__(self, config: STTConfig, models_root: Path | None = None) -> None:
        self._config = config
        self._models_root = models_root
        self._lock = threading.RLock()
        self._recognizer: Any = None
        self._last_used_monotonic: float = 0.0

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._recognizer is not None

    @property
    def active_device(self) -> str:
        return "cpu-onnx"

    def update_config(self, config: STTConfig) -> None:
        with self._lock:
            threads_changed = config.sensevoice_threads != self._config.sensevoice_threads
            lang_changed = config.language != self._config.language
            self._config = config
            if self._recognizer is not None and (threads_changed or lang_changed):
                self.unload()

    def warmup(self) -> None:
        self._ensure_loaded()

    def _ensure_loaded(self) -> Any:
        with self._lock:
            if self._recognizer is not None:
                self._last_used_monotonic = time.monotonic()
                return self._recognizer

            ok, _ = is_sensevoice_downloaded(self._models_root)
            if not ok:
                download_sensevoice_model(self._models_root)

            model_dir = get_sensevoice_dir(self._models_root)
            import sherpa_onnx

            t0 = time.perf_counter()
            lang = "" if self._config.language == "auto" else self._config.language
            threads = min(self._config.sensevoice_threads, os.cpu_count() or 4)
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model_dir / "model.int8.onnx"),
                tokens=str(model_dir / "tokens.txt"),
                num_threads=threads,
                language=lang,
                use_itn=True,
                debug=False,
            )
            self._last_used_monotonic = time.monotonic()
            logger.info("SenseVoiceSmall ONNX 載入完成，耗時 %.2f 秒", time.perf_counter() - t0)
            return self._recognizer

    def unload(self) -> None:
        with self._lock:
            if self._recognizer is not None:
                self._recognizer = None
                gc.collect()

    def unload_if_idle(self, idle_minutes: int) -> bool:
        if idle_minutes <= 0:
            return False
        with self._lock:
            if self._recognizer is None or self._last_used_monotonic <= 0:
                return False
            if time.monotonic() - self._last_used_monotonic >= idle_minutes * 60:
                self.unload()
                return True
            return False

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        *,
        initial_prompt: str = "",
        language: str = "zh",
    ) -> STTResult:
        del initial_prompt, language
        recognizer = self._ensure_loaded()
        samples = audio.astype(np.float32, copy=False)

        with self._lock:
            t0 = time.perf_counter()
            stream = recognizer.create_stream()
            stream.accept_waveform(sample_rate, samples)
            recognizer.decode_stream(stream)
            raw_text = strip_sensevoice_meta(str(stream.result.text or ""))
            latency_ms = int((time.perf_counter() - t0) * 1000)
            self._last_used_monotonic = time.monotonic()

        normalized = normalize_transcript(raw_text, opencc_mode=self._config.opencc_mode)
        filtered = filter_hallucination(normalized)
        return STTResult(
            text=filtered,
            raw_text=raw_text,
            language=self._config.language,
            latency_ms=latency_ms,
            engine="sensevoice",
            model="sensevoice-small-int8",
        )
