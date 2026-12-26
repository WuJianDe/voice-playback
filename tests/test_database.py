"""SQLite 歷史紀錄與個人詞典資料庫測試。"""

from pathlib import Path

from voice_playback.storage.database import Database


def test_transcriptions_crud_and_zero_retention(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        # 零留存模式不應寫入任何紀錄
        skipped = db.add_transcription(
            audio_duration_ms=1000,
            stt_latency_ms=250,
            llm_latency_ms=0,
            target_app="Code.exe",
            stt_engine="faster_whisper",
            stt_model="turbo",
            raw_text="機密內容",
            final_text="機密內容",
            retention_days=0,
        )
        assert skipped is None
        assert db.list_transcriptions() == []

        rec_id = db.add_transcription(
            audio_duration_ms=3200,
            stt_latency_ms=310,
            llm_latency_ms=420,
            target_app="WindowsTerminal.exe",
            stt_engine="faster_whisper",
            stt_model="turbo",
            raw_text="本季轉移速度",
            final_text="本機轉譯速度",
            llm_model="qwen4",
            retention_days=30,
        )
        assert rec_id is not None
        assert len(db.list_transcriptions(query="轉譯")) == 1
        assert len(db.list_transcriptions(query="查無此詞")) == 0

        db.delete_transcription(rec_id)
        assert db.list_transcriptions() == []
    finally:
        db.close()


def test_dictionary_upsert_and_json_export_import(tmp_path: Path) -> None:
    db = Database(tmp_path / "dict.db")
    try:
        db.upsert_dictionary_entry("本機", ["本季"])
        db.upsert_dictionary_entry("本機", ["本季", "本記"])
        entries = db.list_dictionary_entries()
        assert len(entries) == 1
        assert entries[0].wrong_variants == ["本季", "本記"]

        exported = db.export_dictionary_json()
        db.delete_dictionary_entry(entries[0].id or 0)
        assert db.list_dictionary_entries() == []

        imported_count = db.import_dictionary_json(exported)
        assert imported_count == 1
        assert db.list_dictionary_entries()[0].term == "本機"
    finally:
        db.close()
