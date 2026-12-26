"""輕量記憶體合成提示音（透過 winsound 非同步播放，免外部音檔）。"""

from __future__ import annotations

import io
import math
import struct
import sys
import wave

import numpy as np


def _synthesize_wav(
    tones: list[tuple[float, float]], volume: float = 0.4, sample_rate: int = 22050
) -> bytes:
    """合成柔滑淡入淡出的雙音或多音 WAV 位元組串流。"""
    vol = max(0.0, min(1.0, volume))
    segments: list[np.ndarray] = []
    for freq_hz, duration_sec in tones:
        n_samples = max(1, int(sample_rate * duration_sec))
        t = np.linspace(0.0, duration_sec, n_samples, endpoint=False)
        wave_data = np.sin(2.0 * math.pi * freq_hz * t)
        # 套用平滑淡入淡出避免爆音
        fade_len = min(n_samples // 4, int(sample_rate * 0.012))
        if fade_len > 1:
            fade_in = np.linspace(0.0, 1.0, fade_len)
            fade_out = np.linspace(1.0, 0.0, fade_len)
            wave_data[:fade_len] *= fade_in
            wave_data[-fade_len:] *= fade_out
        segments.append(wave_data * vol * 0.45)

    pcm = np.concatenate(segments) if segments else np.zeros(1)
    pcm_int16 = np.clip(pcm * 32767.0, -32768, 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(pcm_int16)}h", *pcm_int16.tolist()))
    return buf.getvalue()


class SoundFeedback:
    """非同步播放開始／結束／取消提示音。"""

    def __init__(self, *, enabled: bool = True, volume: float = 0.4) -> None:
        self.enabled = enabled
        self._volume = volume
        self._cache: dict[str, bytes] = {}
        self._rebuild_cache()

    def configure(self, *, enabled: bool, volume: float) -> None:
        self.enabled = enabled
        if abs(volume - self._volume) > 1e-3:
            self._volume = volume
            self._rebuild_cache()

    def _rebuild_cache(self) -> None:
        self._cache = {
            "start": _synthesize_wav([(540.0, 0.045), (760.0, 0.055)], volume=self._volume),
            "stop": _synthesize_wav([(700.0, 0.04), (520.0, 0.055)], volume=self._volume),
            "cancel": _synthesize_wav([(360.0, 0.05), (260.0, 0.07)], volume=self._volume),
        }

    def play(self, kind: str) -> None:
        if not self.enabled or sys.platform != "win32":
            return
        data = self._cache.get(kind)
        if not data:
            return
        try:
            import winsound

            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC)
        except Exception:
            pass
