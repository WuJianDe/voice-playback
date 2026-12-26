"""Whisper 常見靜音幻覺句過濾器。"""

from __future__ import annotations

import re

# 已知 Whisper 在環境雜音或靜音片段常產出的幻覺樣板（正規化後比對）
_EXACT_HALLUCINATIONS: frozenset[str] = frozenset(
    {
        "請不吝點讚訂閱轉發打賞支持明鏡與點點欄目",
        "请不吝点赞订阅转发打赏支持明镜与点点栏目",
        "請訂閱我的頻道",
        "感謝觀看",
        "謝謝觀看",
        "謝謝收看",
        "感謝收看",
        "謝謝大家的觀看",
        "感謝大家的收看",
        "謝謝大家收看",
        "字幕由amaraorg社群提供",
        "字幕由社群提供",
        "中文字幕由",
        "thankyouforwatching",
        "thanksforwatching",
        "pleaseSubscribe".lower(),
        "subscribetomychannel",
        "subtitlesbytheamaracommunity",
        "amaraorg",
        "you",
        "mbc뉴스이덕영입니다",
        "ご視聴ありがとうございました",
    }
)

_SUBSTRING_HALLUCINATIONS: tuple[str, ...] = (
    "點讚訂閱轉發打賞",
    "点赞订阅转发打赏",
    "明鏡與點點欄目",
    "明镜与点点栏目",
    "字幕由 amara",
    "字幕由amara",
    "amara.org",
    "由 yandex 翻譯",
    "本期視頻就到這裡",
    "本集影片就到這裡",
)

_PUNCT_SPACE_RE = re.compile(r"[\s\W_]+", re.UNICODE)
_REPEAT_LOOP_RE = re.compile(r"^(.{1,8}?)\1{4,}$")


def _normalize_for_match(text: str) -> str:
    return _PUNCT_SPACE_RE.sub("", text).lower()


def is_hallucination(text: str) -> bool:
    """判斷辨識結果是否屬於典型 Whisper 靜音幻覺或無意義雜訊。"""
    stripped = text.strip()
    if not stripped:
        return True

    normalized = _normalize_for_match(stripped)
    if not normalized:
        return True

    if normalized in _EXACT_HALLUCINATIONS:
        return True

    lowered = stripped.lower()
    if any(marker in lowered for marker in _SUBSTRING_HALLUCINATIONS):
        return True

    # 連續重複同一短片語 5 次以上（常見於雜音迴圈幻覺）
    if len(normalized) >= 6 and _REPEAT_LOOP_RE.match(normalized):
        return True

    return False


def filter_hallucination(text: str) -> str:
    """若判定為幻覺回傳空字串，否則回傳去前後空白的文字。"""
    return "" if is_hallucination(text) else text.strip()
