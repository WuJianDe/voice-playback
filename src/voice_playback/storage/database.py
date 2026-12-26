"""SQLite 本機資料庫管理：轉錄歷史、個人詞典與 App 情境規則。"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from voice_playback.core.dictionary import DictionaryEntry
from voice_playback.core.profiles import DEFAULT_APP_PROFILES, AppProfile

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS transcriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    audio_duration_ms INTEGER NOT NULL DEFAULT 0,
    stt_latency_ms INTEGER NOT NULL DEFAULT 0,
    llm_latency_ms INTEGER NOT NULL DEFAULT 0,
    target_app TEXT NOT NULL DEFAULT '',
    profile_name TEXT NOT NULL DEFAULT 'default',
    stt_engine TEXT NOT NULL DEFAULT '',
    stt_model TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL DEFAULT '',
    final_text TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok',
    error_message TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_transcriptions_created_at
    ON transcriptions (created_at DESC);

CREATE TABLE IF NOT EXISTS dictionary_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL UNIQUE,
    wrong_variants TEXT NOT NULL DEFAULT '[]',
    is_regex INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    process_patterns TEXT NOT NULL DEFAULT '[]',
    title_patterns TEXT NOT NULL DEFAULT '[]',
    llm_strength TEXT NOT NULL DEFAULT 'standard',
    custom_prompt TEXT NOT NULL DEFAULT '',
    paste_shortcut TEXT NOT NULL DEFAULT 'ctrl+v',
    enabled INTEGER NOT NULL DEFAULT 1
);
"""


@dataclass(slots=True)
class TranscriptionRecord:
    id: int
    created_at: str
    audio_duration_ms: int
    stt_latency_ms: int
    llm_latency_ms: int
    target_app: str
    profile_name: str
    stt_engine: str
    stt_model: str
    raw_text: str
    final_text: str
    llm_model: str
    status: str
    error_message: str


@dataclass(slots=True)
class UsageStats:
    total_count: int
    total_chars: int
    total_audio_ms: int
    avg_stt_ms: int
    avg_llm_ms: int
    estimated_saved_minutes: float
    top_apps: list[tuple[str, int]]


class Database:
    """執行緒安全的 SQLite 儲存層。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Transcriptions
    # ------------------------------------------------------------------
    def add_transcription(
        self,
        *,
        audio_duration_ms: int,
        stt_latency_ms: int,
        llm_latency_ms: int,
        target_app: str,
        stt_engine: str,
        stt_model: str,
        raw_text: str,
        final_text: str,
        llm_model: str = "",
        profile_name: str = "default",
        status: str = "ok",
        error_message: str = "",
        retention_days: int = 30,
    ) -> int | None:
        """新增轉錄紀錄；當 retention_days == 0 時啟用零留存模式不寫入。"""
        if retention_days <= 0:
            return None

        now_iso = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO transcriptions (
                    created_at, audio_duration_ms, stt_latency_ms, llm_latency_ms,
                    target_app, profile_name, stt_engine, stt_model,
                    raw_text, final_text, llm_model, status, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_iso,
                    audio_duration_ms,
                    stt_latency_ms,
                    llm_latency_ms,
                    target_app,
                    profile_name,
                    stt_engine,
                    stt_model,
                    raw_text,
                    final_text,
                    llm_model,
                    status,
                    error_message,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid) if cur.lastrowid is not None else None

    def list_transcriptions(self, query: str = "", limit: int = 100) -> list[TranscriptionRecord]:
        q = query.strip()
        with self._lock:
            if q:
                like = f"%{q}%"
                rows = self._conn.execute(
                    """
                    SELECT * FROM transcriptions
                    WHERE raw_text LIKE ? OR final_text LIKE ? OR target_app LIKE ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM transcriptions ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()

        return [
            TranscriptionRecord(
                id=row["id"],
                created_at=row["created_at"],
                audio_duration_ms=row["audio_duration_ms"],
                stt_latency_ms=row["stt_latency_ms"],
                llm_latency_ms=row["llm_latency_ms"],
                target_app=row["target_app"],
                profile_name=row["profile_name"],
                stt_engine=row["stt_engine"],
                stt_model=row["stt_model"],
                raw_text=row["raw_text"],
                final_text=row["final_text"],
                llm_model=row["llm_model"],
                status=row["status"],
                error_message=row["error_message"],
            )
            for row in rows
        ]

    def delete_transcription(self, record_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM transcriptions WHERE id = ?", (record_id,))
            self._conn.commit()

    def clear_transcriptions(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM transcriptions")
            self._conn.commit()

    def prune_old_transcriptions(self, retention_days: int) -> int:
        """清除超過保留天數的歷史紀錄並回傳刪除筆數。"""
        if retention_days <= 0:
            return 0
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat(timespec="seconds")
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM transcriptions WHERE created_at < ?",
                (cutoff,),
            )
            self._conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------------
    # Personal Dictionary
    # ------------------------------------------------------------------
    def list_dictionary_entries(self, enabled_only: bool = False) -> list[DictionaryEntry]:
        with self._lock:
            if enabled_only:
                rows = self._conn.execute(
                    "SELECT * FROM dictionary_entries WHERE enabled = 1 ORDER BY id ASC"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM dictionary_entries ORDER BY id ASC"
                ).fetchall()

        entries: list[DictionaryEntry] = []
        for row in rows:
            try:
                variants = json.loads(row["wrong_variants"])
                if not isinstance(variants, list):
                    variants = []
            except json.JSONDecodeError:
                variants = []
            entries.append(
                DictionaryEntry(
                    id=row["id"],
                    term=row["term"],
                    wrong_variants=[str(v) for v in variants],
                    is_regex=bool(row["is_regex"]),
                    enabled=bool(row["enabled"]),
                )
            )
        return entries

    def upsert_dictionary_entry(
        self,
        term: str,
        wrong_variants: list[str] | None = None,
        *,
        is_regex: bool = False,
        enabled: bool = True,
    ) -> int:
        cleaned_term = term.strip()
        if not cleaned_term:
            raise ValueError("詞典詞彙不得為空")
        variants_json = json.dumps(
            [v.strip() for v in (wrong_variants or []) if v.strip()],
            ensure_ascii=False,
        )
        now_iso = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dictionary_entries (term, wrong_variants, is_regex, enabled, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(term) DO UPDATE SET
                    wrong_variants = excluded.wrong_variants,
                    is_regex = excluded.is_regex,
                    enabled = excluded.enabled
                """,
                (cleaned_term, variants_json, int(is_regex), int(enabled), now_iso),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id FROM dictionary_entries WHERE term = ?", (cleaned_term,)
            ).fetchone()
            return int(row["id"])

    def delete_dictionary_entry(self, entry_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM dictionary_entries WHERE id = ?", (entry_id,))
            self._conn.commit()

    def export_dictionary_json(self) -> str:
        payload = [
            {
                "term": e.term,
                "wrong_variants": e.wrong_variants,
                "is_regex": e.is_regex,
                "enabled": e.enabled,
            }
            for e in self.list_dictionary_entries()
        ]
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def import_dictionary_json(self, raw_json: str) -> int:
        items = json.loads(raw_json)
        if not isinstance(items, list):
            raise ValueError("匯入格式須為 JSON 陣列")
        count = 0
        for item in items:
            if not isinstance(item, dict) or not str(item.get("term", "")).strip():
                continue
            self.upsert_dictionary_entry(
                str(item["term"]),
                [str(v) for v in item.get("wrong_variants", [])],
                is_regex=bool(item.get("is_regex", False)),
                enabled=bool(item.get("enabled", True)),
            )
            count += 1
        return count

    # ------------------------------------------------------------------
    # App Profiles
    # ------------------------------------------------------------------
    def seed_default_app_profiles(self) -> int:
        """若情境規則表為空，寫入預設台灣情境規則並回傳寫入筆數。"""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM app_profiles").fetchone()
            if row and int(row["cnt"]) > 0:
                return 0
        for profile in DEFAULT_APP_PROFILES:
            self.upsert_app_profile(profile)
        return len(DEFAULT_APP_PROFILES)

    def list_app_profiles(self, enabled_only: bool = False) -> list[AppProfile]:
        with self._lock:
            sql = (
                "SELECT * FROM app_profiles WHERE enabled = 1 ORDER BY id ASC"
                if enabled_only
                else "SELECT * FROM app_profiles ORDER BY id ASC"
            )
            rows = self._conn.execute(sql).fetchall()
        result: list[AppProfile] = []
        for row in rows:
            try:
                proc_pats = json.loads(row["process_patterns"])
            except json.JSONDecodeError:
                proc_pats = []
            try:
                title_pats = json.loads(row["title_patterns"])
            except json.JSONDecodeError:
                title_pats = []
            result.append(
                AppProfile(
                    id=row["id"],
                    name=row["name"],
                    process_patterns=[str(x) for x in proc_pats if str(x).strip()],
                    title_patterns=[str(x) for x in title_pats if str(x).strip()],
                    llm_strength=row["llm_strength"],
                    custom_prompt=row["custom_prompt"],
                    paste_shortcut=row["paste_shortcut"],
                    enabled=bool(row["enabled"]),
                )
            )
        return result

    def upsert_app_profile(self, profile: AppProfile) -> int:
        name = profile.name.strip()
        if not name:
            raise ValueError("情境名稱不可為空")
        proc_json = json.dumps(
            [p.strip() for p in profile.process_patterns if p.strip()],
            ensure_ascii=False,
        )
        title_json = json.dumps(
            [p.strip() for p in profile.title_patterns if p.strip()],
            ensure_ascii=False,
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO app_profiles (
                    name, process_patterns, title_patterns, llm_strength,
                    custom_prompt, paste_shortcut, enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    process_patterns = excluded.process_patterns,
                    title_patterns = excluded.title_patterns,
                    llm_strength = excluded.llm_strength,
                    custom_prompt = excluded.custom_prompt,
                    paste_shortcut = excluded.paste_shortcut,
                    enabled = excluded.enabled
                """,
                (
                    name,
                    proc_json,
                    title_json,
                    profile.llm_strength,
                    profile.custom_prompt.strip(),
                    profile.paste_shortcut,
                    int(profile.enabled),
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id FROM app_profiles WHERE name = ?", (name,)
            ).fetchone()
            return int(row["id"])

    def delete_app_profile(self, profile_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM app_profiles WHERE id = ?", (profile_id,))
            self._conn.commit()

    # ------------------------------------------------------------------
    # Usage Statistics
    # ------------------------------------------------------------------
    def get_usage_stats(self) -> UsageStats:
        """彙整累計口述字數、平均延遲與預估節省打字時間（以 45 字/分鐘估算）。"""
        with self._lock:
            summary = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS cnt,
                    COALESCE(SUM(LENGTH(final_text)), 0) AS total_chars,
                    COALESCE(SUM(audio_duration_ms), 0) AS total_audio_ms,
                    COALESCE(
                        AVG(CASE WHEN stt_latency_ms > 0 THEN stt_latency_ms END), 0
                    ) AS avg_stt,
                    COALESCE(
                        AVG(CASE WHEN llm_latency_ms > 0 THEN llm_latency_ms END), 0
                    ) AS avg_llm
                FROM transcriptions
                WHERE status != 'error'
                """
            ).fetchone()
            app_rows = self._conn.execute(
                """
                SELECT target_app, COUNT(*) AS cnt
                FROM transcriptions
                WHERE target_app != '' AND status != 'error'
                GROUP BY target_app
                ORDER BY cnt DESC
                LIMIT 5
                """
            ).fetchall()

        total_count = int(summary["cnt"]) if summary else 0
        total_chars = int(summary["total_chars"]) if summary else 0
        total_audio_ms = int(summary["total_audio_ms"]) if summary else 0
        avg_stt_ms = int(round(float(summary["avg_stt"]))) if summary else 0
        avg_llm_ms = int(round(float(summary["avg_llm"]))) if summary else 0

        typing_minutes = total_chars / 45.0
        speaking_minutes = total_audio_ms / 60_000.0
        saved_minutes = max(0.0, typing_minutes - speaking_minutes)

        return UsageStats(
            total_count=total_count,
            total_chars=total_chars,
            total_audio_ms=total_audio_ms,
            avg_stt_ms=avg_stt_ms,
            avg_llm_ms=avg_llm_ms,
            estimated_saved_minutes=round(saved_minutes, 1),
            top_apps=[(str(r["target_app"]), int(r["cnt"])) for r in app_rows],
        )
