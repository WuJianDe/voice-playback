"""App 情境感知比對、資料庫 CRUD 與使用統計測試。"""

from pathlib import Path

from voice_playback.core.profiles import DEFAULT_APP_PROFILES, AppProfile, match_app_profile
from voice_playback.platform.win32.window import ForegroundWindowInfo
from voice_playback.storage.database import Database


def test_match_app_profile_process_and_browser_title_priority() -> None:
    profiles = list(DEFAULT_APP_PROFILES)

    vscode = ForegroundWindowInfo(1, "main.py - Visual Studio Code", "Code.exe", 100, False)
    matched_code = match_app_profile(vscode, profiles)
    assert matched_code is not None
    assert matched_code.name == "程式開發與終端機"

    line = ForegroundWindowInfo(2, "LINE", "LINE.exe", 101, False)
    matched_line = match_app_profile(line, profiles)
    assert matched_line is not None
    assert matched_line.name == "即時通訊聊天"
    assert matched_line.llm_strength == "standard"

    # Chrome 開 Gmail 時應透過視窗標題命中「正式書信與文件」
    gmail = ForegroundWindowInfo(3, "收件匣 - Gmail - Google Chrome", "chrome.exe", 102, False)
    matched_gmail = match_app_profile(gmail, profiles)
    assert matched_gmail is not None
    assert matched_gmail.name == "正式書信與文件"
    assert matched_gmail.llm_strength == "structured"


def test_disabled_profile_is_skipped() -> None:
    prof = AppProfile(name="停用情境", process_patterns=["notepad.exe"], enabled=False)
    win = ForegroundWindowInfo(4, "未命名 - 記事本", "notepad.exe", 103, False)
    assert match_app_profile(win, [prof]) is None


def test_database_profiles_and_usage_stats(tmp_path: Path) -> None:
    db = Database(tmp_path / "stats.db")
    try:
        seeded = db.seed_default_app_profiles()
        assert seeded == len(DEFAULT_APP_PROFILES)
        # 重複呼叫不重複寫入
        assert db.seed_default_app_profiles() == 0

        db.add_transcription(
            audio_duration_ms=4000,
            stt_latency_ms=260,
            llm_latency_ms=400,
            target_app="Code.exe",
            profile_name="程式開發與終端機",
            stt_engine="faster_whisper",
            stt_model="turbo",
            raw_text="測試原文一",
            final_text="這是九十個字以上的輸出內容" * 4,
            llm_model="qwen4",
            retention_days=30,
        )
        db.add_transcription(
            audio_duration_ms=2000,
            stt_latency_ms=340,
            llm_latency_ms=0,
            target_app="Code.exe",
            profile_name="default",
            stt_engine="faster_whisper",
            stt_model="turbo",
            raw_text="短句",
            final_text="短句。",
            retention_days=30,
        )

        stats = db.get_usage_stats()
        assert stats.total_count == 2
        assert stats.avg_stt_ms == 300
        assert stats.avg_llm_ms == 400
        assert stats.total_audio_ms == 6000
        assert stats.estimated_saved_minutes > 0
        assert stats.top_apps == [("Code.exe", 2)]
    finally:
        db.close()
