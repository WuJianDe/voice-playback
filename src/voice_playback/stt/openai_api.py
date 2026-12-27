"""OpenAI-Compatible 雲端語音辨識 API 備援引擎（支援 OpenAI / Groq Whisper）。"""

from __future__ import annotations

import io
import time
import wave

import httpx
import numpy as np

from voice_playback.config import STTConfig
from voice_playback.core.hallucination import filter_hallucination
from voice_playback.secrets import get_stt_api_key
from voice_playback.stt.base import STTResult
from voice_playback.stt.text_normalizer import normalize_transcript


def _pcm_float32_to_wav_bytes(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    pcm_int16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_int16.astype("<i2", copy=False).tobytes())
    return buf.getvalue()


class OpenAICompatibleSTTEngine:
    """透過 OpenAI-Compatible `/audio/transcriptions` 執行雲端辨識。"""

    def __init__(self, config: STTConfig, client: httpx.Client | None = None) -> None:
        self._config = config
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=20.0)
        self._api_key: str | None = None

    def snapshot(self) -> OpenAICompatibleSTTEngine:
        """整次錄音共用同一組端點、模型和認證。"""
        engine = OpenAICompatibleSTTEngine(self._config.model_copy(deep=True), self._client)
        engine._api_key = get_stt_api_key() or ""
        return engine

    @property
    def is_loaded(self) -> bool:
        return True

    def update_config(self, config: STTConfig) -> None:
        self._config = config

    def warmup(self) -> None:
        return None

    def unload(self) -> None:
        return None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        *,
        initial_prompt: str = "",
        language: str = "zh",
    ) -> STTResult:
        wav_bytes = _pcm_float32_to_wav_bytes(audio, sample_rate)
        url = f"{self._config.api_base_url.rstrip('/')}/audio/transcriptions"
        api_key = get_stt_api_key() if self._api_key is None else self._api_key
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

        data: dict[str, str] = {"model": self._config.api_model}
        if language and language != "auto":
            data["language"] = language
        if initial_prompt:
            data["prompt"] = initial_prompt

        t0 = time.perf_counter()
        resp = self._client.post(
            url,
            headers=headers,
            data=data,
            files={"file": ("audio.wav", wav_bytes, "audio/wav")},
        )
        resp.raise_for_status()
        payload = resp.json()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        raw_text = str(payload.get("text", "")).strip()
        normalized = normalize_transcript(raw_text, opencc_mode=self._config.opencc_mode)
        filtered = filter_hallucination(normalized)
        return STTResult(
            text=filtered,
            raw_text=raw_text,
            language=language,
            latency_ms=latency_ms,
            engine="openai_compatible",
            model=self._config.api_model,
        )
