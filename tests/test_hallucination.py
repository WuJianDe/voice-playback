"""Whisper 靜音幻覺過濾測試。"""

import pytest

from voice_playback.core.hallucination import filter_hallucination, is_hallucination


@pytest.mark.parametrize(
    "phantom",
    [
        "",
        "   ",
        "...",
        "請不吝點讚訂閱轉發打賞支持明鏡與點點欄目",
        "Thank you for watching!",
        "字幕由 Amara.org 社群提供",
        "哈哈哈哈哈哈哈哈哈",
        "謝謝觀看。",
    ],
)
def test_known_hallucinations_filtered(phantom: str) -> None:
    assert is_hallucination(phantom) is True
    assert filter_hallucination(phantom) == ""


@pytest.mark.parametrize(
    "normal",
    [
        "好的",
        "謝謝",
        "幫我檢查一下 RTX 5060 的推論延遲。",
        "明天下午三點開會，確認 API 規格。",
    ],
)
def test_normal_speech_preserved(normal: str) -> None:
    assert is_hallucination(normal) is False
    assert filter_hallucination(normal) == normal
