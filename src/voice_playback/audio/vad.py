"""Silero VAD（ONNX）語音活動偵測與靜音裁切。

直接使用 faster-whisper 內建的 Silero VAD ONNX 模型，在 CPU 上快速執行且不佔用 VRAM。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class VADResult:
    audio: np.ndarray
    has_speech: bool
    speech_ms: int
    original_ms: int


class VoiceActivityDetector:
    """過濾頭尾靜音與過短誤觸的 VAD 處理器。"""

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        min_speech_ms: int = 250,
        min_silence_ms: int = 400,
        speech_pad_ms: int = 250,
    ) -> None:
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.min_silence_ms = min_silence_ms
        self.speech_pad_ms = speech_pad_ms

    def process(self, audio: np.ndarray, sample_rate: int = 16000) -> VADResult:
        """裁切靜音區段並判斷是否包含有效語音。"""
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        audio = audio.astype(np.float32, copy=False)
        original_ms = int(len(audio) / sample_rate * 1000)

        if original_ms < self.min_speech_ms:
            return VADResult(
                audio=np.zeros(0, dtype=np.float32),
                has_speech=False,
                speech_ms=0,
                original_ms=original_ms,
            )

        # 快速靜音能量預檢：完全無聲直接略過 ONNX
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if peak < 1e-4:
            return VADResult(
                audio=np.zeros(0, dtype=np.float32),
                has_speech=False,
                speech_ms=0,
                original_ms=original_ms,
            )

        try:
            from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps

            options = VadOptions(
                threshold=self.threshold,
                min_speech_duration_ms=self.min_speech_ms,
                min_silence_duration_ms=self.min_silence_ms,
                speech_pad_ms=self.speech_pad_ms,
            )
            timestamps = get_speech_timestamps(
                audio, vad_options=options, sampling_rate=sample_rate
            )
            if not timestamps:
                return VADResult(
                    audio=np.zeros(0, dtype=np.float32),
                    has_speech=False,
                    speech_ms=0,
                    original_ms=original_ms,
                )

            chunks, _ = collect_chunks(audio, timestamps, sampling_rate=sample_rate)
            trimmed = (
                np.concatenate(chunks).astype(np.float32, copy=False)
                if chunks
                else np.zeros(0, dtype=np.float32)
            )
            speech_ms = int(len(trimmed) / sample_rate * 1000)
            return VADResult(
                audio=trimmed,
                has_speech=speech_ms >= self.min_speech_ms,
                speech_ms=speech_ms,
                original_ms=original_ms,
            )
        except Exception as exc:
            logger.warning("Silero VAD 執行失敗，降級回原始音訊: %s", exc)
            return VADResult(
                audio=audio,
                has_speech=True,
                speech_ms=original_ms,
                original_ms=original_ms,
            )
