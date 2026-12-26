"""LLM 潤稿器介面與回傳資料模型。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(slots=True)
class LLMResult:
    text: str
    latency_ms: int
    model: str
    degraded: bool = False
    reason: str = ""


class LLMRefiner(Protocol):
    def refine(
        self,
        transcript: str,
        *,
        glossary: str = "",
        target_app: str = "",
    ) -> LLMResult: ...

    def check_health(self) -> tuple[bool, str]: ...
