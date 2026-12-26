"""繁體中文校正（OpenCC）與文字正規化工具。"""

from __future__ import annotations

import re
from functools import lru_cache

from opencc import OpenCC

from voice_playback.config import OpenCCMode

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff]")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


@lru_cache(maxsize=4)
def _get_converter(mode: str) -> OpenCC:
    return OpenCC(mode)


def normalize_transcript(text: str, opencc_mode: OpenCCMode = "s2tw") -> str:
    """移除零寬字元、整理多餘空白並套用可選的繁體中文轉換。"""
    if not text:
        return ""

    cleaned = _ZERO_WIDTH_RE.sub("", text).strip()
    if not cleaned:
        return ""

    if opencc_mode != "off":
        cleaned = _get_converter(opencc_mode).convert(cleaned)

    # 壓縮連續半形空白，但保留換行
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line)
