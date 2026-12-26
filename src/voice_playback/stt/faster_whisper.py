"""本機 faster-whisper (CTranslate2) GPU/CPU 語音辨識引擎。"""

from __future__ import annotations

import gc
import logging
import threading
import time
from typing import Any

import numpy as np

from voice_playback.config import STTConfig
from voice_playback.core.hallucination import filter_hallucination
from voice_playback.platform.win32.cuda_dll import register_cuda_dll_directories
from voice_playback.stt.base import STTResult
from voice_playback.stt.text_normalizer import normalize_transcript

logger = logging.getLogger(__name__)

# 常用模型別名對照
MODEL_ALIASES: dict[str, str] = {
    "turbo": "turbo",
    "breeze-asr-25": "phate334/Breeze-ASR-25-int8-CT2",
    "medium": "medium",
    "large-v3": "large-v3",
    "small": "small",
}


def resolve_model_id(model_id: str) -> str:
    cleaned = model_id.strip()
    return MODEL_ALIASES.get(cleaned.lower(), cleaned)


class FasterWhisperEngine:
    """基於 CTranslate2 的高效能本機 Whisper 引擎，支援 CUDA 加速與閒置釋放 VRAM。"""

    def __init__(self, config: STTConfig) -> None:
        self._config = config
        self._lock = threading.RLock()
        self._model: Any = None
        self._loaded_signature: tuple[str, str, str] | None = None
        self._last_used_monotonic: float = 0.0
        self._active_device: str = config.device

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._model is not None

    @property
    def last_used_monotonic(self) -> float:
        with self._lock:
            return self._last_used_monotonic

    @property
    def active_device(self) -> str:
        return self._active_device

    def update_config(self, config: STTConfig) -> None:
        with self._lock:
            old_sig = self._loaded_signature
            new_sig = (resolve_model_id(config.model_id), config.device, config.compute_type)
            self._config = config
            if old_sig is not None and old_sig != new_sig:
                self.unload()

    def _select_device_and_compute(self) -> tuple[str, str]:
        register_cuda_dll_directories()
        import ctranslate2

        device = self._config.device
        compute_type = self._config.compute_type

        if device == "auto":
            if ctranslate2.get_cuda_device_count() > 0:
                device = "cuda"
            else:
                device = "cpu"

        if device == "cpu" and "float16" in compute_type:
            compute_type = "int8"

        return device, compute_type

    def warmup(self) -> None:
        self._ensure_loaded()

    def _ensure_loaded(self) -> Any:
        with self._lock:
            model_id = resolve_model_id(self._config.model_id)
            device, compute_type = self._select_device_and_compute()
            sig = (model_id, device, compute_type)
            if self._model is not None and self._loaded_signature == sig:
                self._last_used_monotonic = time.monotonic()
                return self._model

            if self._model is not None:
                self.unload()

            from faster_whisper import WhisperModel

            t0 = time.perf_counter()
            logger.info(
                "載入語音模型 %s (device=%s, compute_type=%s)...", model_id, device, compute_type
            )
            try:
                self._model = WhisperModel(model_id, device=device, compute_type=compute_type)
                self._active_device = device
            except Exception as exc:
                if device == "cuda" and self._config.device == "auto":
                    logger.warning("CUDA 載入失敗，自動降級至 CPU int8: %s", exc)
                    self._model = WhisperModel(model_id, device="cpu", compute_type="int8")
                    self._active_device = "cpu"
                    sig = (model_id, "cpu", "int8")
                else:
                    raise

            self._loaded_signature = sig
            self._last_used_monotonic = time.monotonic()
            logger.info("語音模型載入完成，耗時 %.2f 秒", time.perf_counter() - t0)
            return self._model

    def unload(self) -> None:
        with self._lock:
            if self._model is not None:
                logger.info("卸載語音模型並釋放記憶體/VRAM")
                self._model = None
                self._loaded_signature = None
                gc.collect()

    def unload_if_idle(self, idle_minutes: int) -> bool:
        """若超過指定閒置分鐘數則卸載模型釋放 VRAM，有執行卸載時回傳 True。"""
        if idle_minutes <= 0:
            return False
        with self._lock:
            if self._model is None or self._last_used_monotonic <= 0:
                return False
            idle_sec = time.monotonic() - self._last_used_monotonic
            if idle_sec >= idle_minutes * 60:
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
        del sample_rate  # faster-whisper 內部預期 16kHz float32
        model = self._ensure_loaded()
        model_id = resolve_model_id(self._config.model_id)

        with self._lock:
            t0 = time.perf_counter()
            lang_arg = None if not language or language == "auto" else language
            segments, info = model.transcribe(
                audio,
                language=lang_arg,
                beam_size=self._config.beam_size,
                best_of=1,
                temperature=0.0,
                condition_on_previous_text=False,
                without_timestamps=True,
                vad_filter=False,
                initial_prompt=initial_prompt or None,
            )
            raw_parts = [seg.text.strip() for seg in segments if seg.text and seg.text.strip()]
            latency_ms = int((time.perf_counter() - t0) * 1000)
            self._last_used_monotonic = time.monotonic()

        raw_text = " ".join(raw_parts).strip()
        normalized = normalize_transcript(raw_text, opencc_mode=self._config.opencc_mode)
        filtered = filter_hallucination(normalized)
        detected_lang = getattr(info, "language", language) or language

        return STTResult(
            text=filtered,
            raw_text=raw_text,
            language=detected_lang,
            latency_ms=latency_ms,
            engine="faster_whisper",
            model=model_id,
        )
