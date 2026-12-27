"""Silero VAD（ONNX）語音活動偵測、靜音裁切與長音訊自然停頓分段（≤ 25 秒）。

直接使用 faster-whisper 內建的 Silero VAD ONNX 模型，在 CPU 上執行且不佔用 VRAM；
支援啟動背景預熱，消除首次辨識 ~2 秒的 ONNX 冷啟動延遲。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class VADResult:
    has_speech: bool
    speech_ms: int
    original_ms: int
    chunks: list[np.ndarray] = field(default_factory=list)

    @property
    def audio(self) -> np.ndarray:
        """只在呼叫端需要完整音訊時才合併。"""
        if not self.chunks:
            return np.zeros(0, dtype=np.float32)
        return self.chunks[0] if len(self.chunks) == 1 else np.concatenate(self.chunks)


def group_speech_chunks(
    segments: list[np.ndarray],
    sample_rate: int = 16000,
    max_chunk_seconds: float = 25.0,
) -> list[np.ndarray]:
    """將 Silero VAD 切出的語音片段依自然停頓合併為不超過 25 秒的區塊。

    使每一段皆落在 Whisper 原生 30 秒注意力視窗內，避免長錄音飄移或重複。
    """
    if not segments:
        return []

    max_samples = int(max_chunk_seconds * sample_rate)
    if max_samples <= 0:
        raise ValueError("分段長度須大於零")
    grouped: list[np.ndarray] = []
    current: list[np.ndarray] = []
    current_len = 0

    def flush() -> None:
        if current:
            grouped.append(current[0] if len(current) == 1 else np.concatenate(current))
            current.clear()

    for seg in segments:
        if not len(seg):
            continue
        seg = seg.astype(np.float32, copy=False)
        if current_len + len(seg) > max_samples:
            flush()
            current_len = 0
        while len(seg) > max_samples:
            # 若硬切會留下不到一秒的尾音，平分最後兩段。
            cut = max_samples
            if len(seg) - cut < min(sample_rate, max_samples):
                cut = len(seg) // 2
            grouped.append(seg[:cut])
            seg = seg[cut:]
        current.append(seg)
        current_len += len(seg)
    flush()
    return grouped


class VoiceActivityDetector:
    """過濾頭尾靜音、略過過短誤觸並為長錄音產生 ≤25s 自然分段的 VAD 處理器。"""

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        min_speech_ms: int = 250,
        min_silence_ms: int = 400,
        speech_pad_ms: int = 250,
        max_chunk_seconds: float = 25.0,
    ) -> None:
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.min_silence_ms = min_silence_ms
        self.speech_pad_ms = speech_pad_ms
        self.max_chunk_seconds = max_chunk_seconds

    def warmup(self) -> None:
        """背景預熱 Silero VAD ONNX 模型，消除首次錄音的冷載入延遲。"""
        try:
            from faster_whisper.vad import VadOptions, get_speech_timestamps

            dummy = np.zeros(16000, dtype=np.float32)
            get_speech_timestamps(dummy, vad_options=VadOptions(), sampling_rate=16000)
        except Exception as exc:
            logger.debug("Silero VAD 預熱略過: %s", exc)

    def process(self, audio: np.ndarray, sample_rate: int = 16000) -> VADResult:
        """裁切靜音區段、產生自然分段並判斷是否包含有效語音。"""
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        audio = audio.astype(np.float32, copy=False)
        original_ms = int(len(audio) / sample_rate * 1000)

        if original_ms < self.min_speech_ms:
            return VADResult(
                has_speech=False,
                speech_ms=0,
                original_ms=original_ms,
                chunks=[],
            )

        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if peak < 1e-4:
            return VADResult(
                has_speech=False,
                speech_ms=0,
                original_ms=original_ms,
                chunks=[],
            )

        try:
            from faster_whisper.vad import VadOptions, get_speech_timestamps

            options = VadOptions(
                threshold=self.threshold,
                min_speech_duration_ms=self.min_speech_ms,
                min_silence_duration_ms=self.min_silence_ms,
                speech_pad_ms=self.speech_pad_ms,
            )
            timestamps = get_speech_timestamps(
                audio,
                vad_options=options,
                sampling_rate=sample_rate,
            )
            if not timestamps:
                return VADResult(
                    has_speech=False,
                    speech_ms=0,
                    original_ms=original_ms,
                    chunks=[],
                )

            # collect_chunks 預設會先合併所有區間，導致丟失可用的停頓位置。
            raw_segments = [audio[t["start"] : t["end"]] for t in timestamps]
            grouped_chunks = group_speech_chunks(
                raw_segments,
                sample_rate=sample_rate,
                max_chunk_seconds=self.max_chunk_seconds,
            )
            speech_ms = sum(map(len, grouped_chunks)) * 1000 // sample_rate
            has_speech = speech_ms >= self.min_speech_ms
            return VADResult(
                has_speech=has_speech,
                speech_ms=speech_ms,
                original_ms=original_ms,
                chunks=grouped_chunks if has_speech else [],
            )
        except Exception as exc:
            logger.warning("Silero VAD 執行失敗，降級回原始音訊: %s", exc)
            fallback_chunks = group_speech_chunks(
                [audio],
                sample_rate=sample_rate,
                max_chunk_seconds=self.max_chunk_seconds,
            )
            return VADResult(
                has_speech=True,
                speech_ms=original_ms,
                original_ms=original_ms,
                chunks=fallback_chunks,
            )
