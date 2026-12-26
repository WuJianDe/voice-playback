"""個人詞典管理：Prompt 詞彙組裝與確定性錯誤替換。"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class DictionaryEntry:
    term: str
    wrong_variants: list[str] = field(default_factory=list)
    is_regex: bool = False
    enabled: bool = True
    id: int | None = None


def build_stt_initial_prompt(
    entries: list[DictionaryEntry],
    prefix: str = "以下是台灣繁體中文與英文夾雜的語音轉錄，請使用繁體中文與正確標點。",
    max_chars: int = 220,
) -> str:
    """將啟用中的專有名詞組裝成簡潔的 Whisper initial_prompt。"""
    terms = [e.term.strip() for e in entries if e.enabled and e.term.strip()]
    base = prefix.strip()
    if not terms:
        return base

    result = f"{base} 常用詞彙：" if base else "常用詞彙："
    added: list[str] = []
    for term in terms:
        candidate = f"{result}{'、'.join(added + [term])}"
        if len(candidate) > max_chars:
            break
        added.append(term)
    if not added:
        return base
    return f"{result}{'、'.join(added)}。"


def build_llm_glossary(entries: list[DictionaryEntry], max_entries: int = 80) -> str:
    """將個人詞典整理成 LLM System Prompt 參考清單。"""
    lines: list[str] = []
    for entry in entries:
        if not entry.enabled or not entry.term.strip():
            continue
        variants = [v.strip() for v in entry.wrong_variants if v.strip()]
        if variants:
            lines.append(f"- {entry.term.strip()}（常見誤聽：{'、'.join(variants)}）")
        else:
            lines.append(f"- {entry.term.strip()}")
        if len(lines) >= max_entries:
            break
    return "\n".join(lines)


def apply_replacements(text: str, entries: list[DictionaryEntry]) -> str:
    """依詞典規則執行確定性文字替換（較長誤聽詞優先，英文比對不區分大小寫）。"""
    if not text or not entries:
        return text

    literal_rules: list[tuple[str, str]] = []
    regex_rules: list[tuple[str, str]] = []

    for entry in entries:
        if not entry.enabled or not entry.term.strip():
            continue
        target = entry.term.strip()
        for variant in entry.wrong_variants:
            cleaned = variant.strip()
            if not cleaned:
                continue
            if entry.is_regex:
                regex_rules.append((cleaned, target))
            else:
                literal_rules.append((cleaned, target))

    # 較長的字串優先替換，避免短詞先切斷長詞
    literal_rules.sort(key=lambda pair: len(pair[0]), reverse=True)

    output = text
    for wrong, correct in literal_rules:
        # 若為純 ASCII 英文單字，避免誤傷更長英文單字的子字串
        if wrong.isascii() and wrong.replace("_", "").replace("-", "").isalnum():
            pattern = re.compile(
                rf"(?<![A-Za-z0-9_]){re.escape(wrong)}(?![A-Za-z0-9_])",
                re.IGNORECASE,
            )
        else:
            pattern = re.compile(re.escape(wrong), re.IGNORECASE)
        output = pattern.sub(lambda _match, replacement=correct: replacement, output)

    for raw_pattern, correct in regex_rules:
        try:
            pattern = re.compile(raw_pattern, re.IGNORECASE)
            output = pattern.sub(lambda _match, replacement=correct: replacement, output)
        except re.error as exc:
            logger.warning("略過無效的詞典正則規則 %r: %s", raw_pattern, exc)

    return output
