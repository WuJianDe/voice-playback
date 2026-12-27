"""應用程式設定模型與 TOML 讀寫管理。"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

import tomli_w
from pydantic import BaseModel, Field

TriggerMode = Literal["push_to_talk", "toggle", "hybrid"]
STTEngineType = Literal["sensevoice", "faster_whisper", "openai_compatible"]
OpenCCMode = Literal["off", "s2tw", "s2twp"]
LLMProviderType = Literal["local", "cloud"]
LLMStrength = Literal["light", "standard", "structured"]
InjectionMethod = Literal["clipboard_paste", "unicode_typing"]


class GeneralConfig(BaseModel):
    language: str = "zh-TW"
    start_on_boot: bool = False
    context_profiles_enabled: bool = True
    play_sound_effects: bool = True
    sound_volume: float = Field(default=0.4, ge=0.0, le=1.0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class HotkeyConfig(BaseModel):
    trigger_mode: TriggerMode = "toggle"
    dictation_key: str = "right_alt"
    edit_command_key: str = "ctrl+shift+space"
    cancel_key: str = "escape"
    hybrid_hold_ms: int = Field(default=350, ge=100, le=1500)


class AudioConfig(BaseModel):
    device_id: str = "default"
    sample_rate: int = 16000
    vad_enabled: bool = True
    vad_threshold: float = Field(default=0.5, ge=0.05, le=0.95)
    min_speech_ms: int = Field(default=250, ge=50, le=3000)
    max_record_seconds: int = Field(default=600, ge=5, le=1800)
    streaming_preview: bool = True
    preview_interval_ms: int = Field(default=1600, ge=500, le=5000)
    prewarm_stream: bool = True
    pre_roll_ms: int = Field(default=180, ge=0, le=500)


class STTConfig(BaseModel):
    engine: STTEngineType = "sensevoice"
    model_id: str = "turbo"
    device: Literal["cuda", "cpu", "auto"] = "cuda"
    compute_type: str = "float16"
    language: str = "zh"
    beam_size: int = Field(default=1, ge=1, le=10)
    opencc_mode: OpenCCMode = "s2tw"
    idle_unload_minutes: int = Field(default=10, ge=0, le=240)
    sensevoice_threads: int = Field(default=6, ge=1, le=32)
    api_base_url: str = "https://api.openai.com/v1"
    api_model: str = "whisper-1"
    initial_prompt_prefix: str = (
        "以下是台灣繁體中文與英文夾雜的語音轉錄，請使用繁體中文與正確標點。"
    )


class LLMConfig(BaseModel):
    enabled: bool = True
    provider: LLMProviderType = "local"
    base_url: str = "http://127.0.0.1:18181/v1"
    model: str = "qwen3-4b-fast"
    disable_thinking: bool = True
    strength: LLMStrength = "standard"
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    timeout_seconds: float = Field(default=8.0, ge=1.0, le=60.0)
    max_length_ratio: float = Field(default=2.5, ge=1.2, le=10.0)
    custom_system_prompt: str = ""
    auto_start_local_server: bool = True
    local_server_bin: str = r"D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe"
    local_model_path: str = (
        r"D:\Local-LLM\voice-playback-models\llm\Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    )
    local_server_port: int = Field(default=18181, ge=1024, le=65535)


class InjectionConfig(BaseModel):
    method: InjectionMethod = "clipboard_paste"
    restore_clipboard: bool = True
    restore_delay_ms: int = Field(default=220, ge=50, le=2000)
    terminal_apps: list[str] = Field(
        default_factory=lambda: [
            "WindowsTerminal.exe",
            "powershell.exe",
            "pwsh.exe",
            "cmd.exe",
            "mintty.exe",
            "wezterm-gui.exe",
            "alacritty.exe",
        ]
    )


class PrivacyConfig(BaseModel):
    history_retention_days: int = Field(default=30, ge=0, le=3650)
    save_debug_audio: bool = False


class AppConfig(BaseModel):
    general: GeneralConfig = Field(default_factory=GeneralConfig)
    hotkey: HotkeyConfig = Field(default_factory=HotkeyConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    injection: InjectionConfig = Field(default_factory=InjectionConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)


def get_app_data_dir() -> Path:
    """回傳本機使用者資料目錄（預設 %APPDATA%\\VoicePlayback）。"""
    override = os.environ.get("VOICE_PLAYBACK_DATA_DIR")
    if override:
        path = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        if appdata:
            path = Path(appdata) / "VoicePlayback"
        else:
            path = Path.home() / ".voice_playback"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_config_path() -> Path:
    """回傳設定檔路徑，可透過 VOICE_PLAYBACK_CONFIG 覆寫。"""
    override = os.environ.get("VOICE_PLAYBACK_CONFIG")
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return get_app_data_dir() / "config.toml"


def get_database_path() -> Path:
    """回傳 SQLite 歷史與詞典資料庫路徑。"""
    return get_app_data_dir() / "history.db"


def get_models_dir() -> Path:
    """回傳本機專用模型儲存目錄（優先 D:\\Local-LLM\\voice-playback-models）。"""
    override = os.environ.get("VOICE_PLAYBACK_MODELS_DIR")
    if override:
        path = Path(override)
    else:
        local_llm_root = Path(r"D:\Local-LLM")
        if local_llm_root.is_dir():
            path = local_llm_root / "voice-playback-models"
        else:
            path = get_app_data_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_config(path: Path | None = None, *, create_if_missing: bool = True) -> AppConfig:
    """讀取並驗證設定檔；檔案不存在時建立並回傳預設設定。"""
    try:
        cfg_path = path or get_config_path()
    except OSError:
        return AppConfig()

    if not cfg_path.exists():
        cfg = AppConfig()
        if create_if_missing:
            try:
                save_config(cfg, cfg_path)
            except OSError:
                pass
        return cfg

    with cfg_path.open("rb") as f:
        raw = tomllib.load(f)
    return AppConfig.model_validate(raw)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """以 UTF-8 TOML 格式寫入設定檔。"""
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    data = config.model_dump(mode="python")
    content = tomli_w.dumps(data)
    cfg_path.write_text(content, encoding="utf-8")
    return cfg_path
