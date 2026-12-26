"""個人詞典 Prompt 組裝與確定性替換測試。"""

from voice_playback.core.dictionary import (
    DictionaryEntry,
    apply_replacements,
    build_llm_glossary,
    build_stt_initial_prompt,
)


def test_build_stt_initial_prompt_respects_budget_and_enabled() -> None:
    entries = [
        DictionaryEntry(term="Antigravity", enabled=True),
        DictionaryEntry(term="停用詞", enabled=False),
        DictionaryEntry(term="PySide6", enabled=True),
        DictionaryEntry(term="Breeze-ASR-25", enabled=True),
    ]
    prompt = build_stt_initial_prompt(entries, prefix="繁中轉錄。", max_chars=40)
    assert "Antigravity" in prompt
    assert "停用詞" not in prompt
    assert len(prompt) <= 45


def test_build_llm_glossary_formats_variants() -> None:
    entries = [
        DictionaryEntry(term="本機", wrong_variants=["本季", "本記"]),
        DictionaryEntry(term="RTX 5060"),
    ]
    glossary = build_llm_glossary(entries)
    assert "- 本機（常見誤聽：本季、本記）" in glossary
    assert "- RTX 5060" in glossary


def test_apply_replacements_chinese_and_ascii_boundaries() -> None:
    entries = [
        DictionaryEntry(term="本機", wrong_variants=["本季"]),
        DictionaryEntry(term="轉譯", wrong_variants=["轉移"]),
        DictionaryEntry(term="API", wrong_variants=["api"]),
        DictionaryEntry(term="PySide6", wrong_variants=["派賽德"]),
    ]
    raw = "我本季有什麼可以跑的？轉移速度要快，rapid api 和派賽德要正常。"
    out = apply_replacements(raw, entries)
    assert "我本機有什麼可以跑的？" in out
    assert "轉譯速度要快" in out
    # rapid 不應被 api 誤傷，獨立單字 api 應改大寫 API
    assert "rapid API" in out
    assert "PySide6" in out


def test_apply_replacements_regex_and_invalid_regex_safe() -> None:
    entries = [
        DictionaryEntry(term="RTX 5060", wrong_variants=[r"rtx\s*5060"], is_regex=True),
        DictionaryEntry(term="壞規則", wrong_variants=["[unclosed"], is_regex=True),
    ]
    assert apply_replacements("我的顯卡是 rtx5060 筆電版", entries) == "我的顯卡是 RTX 5060 筆電版"
