"""Silero VAD 靜音與過短音訊過濾測試。"""

import numpy as np

from voice_playback.audio.vad import VoiceActivityDetector


def test_short_audio_rejected() -> None:
    vad = VoiceActivityDetector(min_speech_ms=250)
    short = np.ones(1600, dtype=np.float32) * 0.2  # 100ms
    res = vad.process(short, sample_rate=16000)
    assert res.has_speech is False
    assert res.speech_ms == 0


def test_pure_silence_rejected() -> None:
    vad = VoiceActivityDetector(min_speech_ms=250)
    silence = np.zeros(16000 * 2, dtype=np.float32)
    res = vad.process(silence, sample_rate=16000)
    assert res.has_speech is False
    assert res.original_ms == 2000


def test_low_noise_does_not_crash_onnx() -> None:
    vad = VoiceActivityDetector(threshold=0.5, min_speech_ms=250)
    rng = np.random.default_rng(42)
    noise = (rng.normal(0, 0.005, size=16000)).astype(np.float32)
    res = vad.process(noise, sample_rate=16000)
    assert isinstance(res.has_speech, bool)
    assert res.original_ms == 1000
