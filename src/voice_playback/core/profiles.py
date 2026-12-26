"""App 情境感知規則（依焦點視窗自動切換潤稿語氣與貼上方式）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Literal

from voice_playback.config import LLMStrength
from voice_playback.platform.win32.window import ForegroundWindowInfo

PasteShortcutMode = Literal["auto", "ctrl+v", "ctrl+shift+v", "unicode"]


@dataclass(slots=True)
class AppProfile:
    name: str
    process_patterns: list[str] = field(default_factory=list)
    title_patterns: list[str] = field(default_factory=list)
    llm_strength: LLMStrength = "standard"
    custom_prompt: str = ""
    paste_shortcut: PasteShortcutMode = "auto"
    enabled: bool = True
    id: int | None = None


DEFAULT_APP_PROFILES: tuple[AppProfile, ...] = (
    AppProfile(
        name="程式開發與終端機",
        process_patterns=[
            "Code.exe",
            "Cursor.exe",
            "WindowsTerminal.exe",
            "powershell.exe",
            "pwsh.exe",
            "cmd.exe",
            "pycharm64.exe",
            "idea64.exe",
        ],
        title_patterns=[],
        llm_strength="standard",
        custom_prompt="保留程式碼識別字、指令參數、API 名稱與英文技術術語大小寫，語氣簡潔精準。",
        paste_shortcut="auto",
        enabled=True,
    ),
    AppProfile(
        name="即時通訊聊天",
        process_patterns=[
            "LINE.exe",
            "Discord.exe",
            "Slack.exe",
            "ms-teams.exe",
            "Telegram.exe",
            "Messenger.exe",
        ],
        title_patterns=["*LINE*", "*Discord*", "*Slack*", "*Messenger*"],
        llm_strength="standard",
        custom_prompt="保持自然親切的台灣口語聊天風格，積極修正同音錯字並去掉冗贅口語，單句結尾不需要加句號。",
        paste_shortcut="ctrl+v",
        enabled=True,
    ),
    AppProfile(
        name="正式書信與文件",
        process_patterns=["OUTLOOK.EXE", "olk.exe", "WINWORD.EXE", "Notion.exe", "Obsidian.exe"],
        title_patterns=["*Gmail*", "*Outlook*", "*Google 文件*", "*Google Docs*", "*Notion*"],
        llm_strength="structured",
        custom_prompt="使用得體清晰的台灣繁體書面語氣，若含多個重點請自動分段或整理成條列清單。",
        paste_shortcut="ctrl+v",
        enabled=True,
    ),
)


def _match_any(value: str, patterns: list[str]) -> bool:
    if not value or not patterns:
        return False
    lowered = value.lower()
    for pat in patterns:
        cleaned = pat.strip().lower()
        if not cleaned:
            continue
        if "*" in cleaned or "?" in cleaned:
            if fnmatch(lowered, cleaned):
                return True
        elif cleaned == lowered or cleaned in lowered:
            return True
    return False


def match_app_profile(
    target: ForegroundWindowInfo,
    profiles: list[AppProfile],
) -> AppProfile | None:
    """根據焦點視窗的進程名稱與標題比對最佳情境 Profile。

    標題規則優先於泛用瀏覽器進程，方便在 Chrome/Edge 內依分頁（如 Gmail / Notion）自動切換。
    """
    enabled_profiles = [p for p in profiles if p.enabled]
    if not enabled_profiles:
        return None

    # 1. 優先比對視窗標題命中（精準區分瀏覽器內不同網頁應用）
    for profile in enabled_profiles:
        if profile.title_patterns and _match_any(target.title, profile.title_patterns):
            return profile

    # 2. 次優先比對進程名稱
    for profile in enabled_profiles:
        if profile.process_patterns and _match_any(target.process_name, profile.process_patterns):
            return profile

    return None
