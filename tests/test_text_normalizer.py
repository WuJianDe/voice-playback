"""OpenCC 繁體轉換與文字正規化測試。"""

from voice_playback.stt.text_normalizer import normalize_transcript


def test_s2tw_converts_simplified_to_traditional() -> None:
    out = normalize_transcript("这个语音转文字软件\u200b很快  而且准确", opencc_mode="s2tw")
    assert "這個語音轉文字" in out
    assert "\u200b" not in out
    assert "  " not in out


def test_s2twp_converts_taiwan_phrases() -> None:
    out = normalize_transcript("这个软件支持显卡加速", opencc_mode="s2twp")
    assert "軟體" in out
    assert "支援" in out


def test_off_mode_preserves_original_script() -> None:
    assert normalize_transcript("简体测试", opencc_mode="off") == "简体测试"
