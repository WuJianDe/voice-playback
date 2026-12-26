"""STT 語音辨識引擎抽象介面。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(slots=True)
class STTResult:
    text: str
    raw_text: str
    language: str
    latency_ms: int
    engine: str
    model: str


class STTEngine(Protocol):
    @property
    def is_loaded(self) -> bool: ...

    def warmup(self) -> None: ...

    def unload(self) -> None: ...

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        *,
        initial_prompt: str = "",
        language: str = "zh",
    ) -> STTResult: ...
