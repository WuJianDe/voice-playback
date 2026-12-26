"""設定檔載入、驗證與儲存測試。"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from voice_playback.config import AppConfig, load_config, save_config


def test_load_creates_default_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg = load_config(cfg_path)
    assert cfg_path.exists()
    assert cfg.stt.engine == "sensevoice"
    assert cfg.stt.model_id == "turbo"
    assert cfg.stt.beam_size == 1
    assert cfg.audio.prewarm_stream is True
    assert cfg.llm.provider == "local"
    assert cfg.llm.base_url == "http://127.0.0.1:18181/v1"
    assert cfg.llm.auto_start_local_server is True
    assert cfg.llm.disable_thinking is True


def test_save_and_reload_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "custom.toml"
    cfg = AppConfig()
    cfg.hotkey.dictation_key = "ctrl+win"
    cfg.hotkey.trigger_mode = "hybrid"
    cfg.stt.model_id = "breeze-asr-25"
    cfg.llm.enabled = False
    cfg.privacy.history_retention_days = 0

    save_config(cfg, cfg_path)
    reloaded = load_config(cfg_path)
    assert reloaded == cfg


def test_partial_toml_fills_defaults(tmp_path: Path) -> None:
    cfg_path = tmp_path / "partial.toml"
    cfg_path.write_text('[stt]\nmodel_id = "medium"\n', encoding="utf-8")
    cfg = load_config(cfg_path)
    assert cfg.stt.model_id == "medium"
    assert cfg.stt.opencc_mode == "s2tw"
    assert cfg.llm.base_url == "http://127.0.0.1:18181/v1"


def test_invalid_values_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"stt": {"beam_size": 99}})
