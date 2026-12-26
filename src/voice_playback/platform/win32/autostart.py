"""Windows 無黑窗開機自動啟動管理（透過使用者啟動資料夾 VBScript 呼叫 uv run pythonw）。

無需管理員權限，亦不產生未數位簽署 .exe，完全相容 Windows 11 Smart App Control。
"""

from __future__ import annotations

import os
from pathlib import Path

STARTUP_SCRIPT_NAME = "VoicePlayback.vbs"


def get_startup_dir(override: Path | None = None) -> Path:
    if override is not None:
        return override
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return (
        Path.home()
        / "AppData"
        / "Roaming"
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
    )


def get_project_root() -> Path:
    # src/voice_playback/platform/win32/autostart.py -> 專案根目錄（往上 5 層）
    return Path(__file__).resolve().parents[4]


def get_startup_script_path(startup_dir: Path | None = None) -> Path:
    return get_startup_dir(startup_dir) / STARTUP_SCRIPT_NAME


def is_autostart_enabled(startup_dir: Path | None = None) -> bool:
    return get_startup_script_path(startup_dir).exists()


def build_vbs_content(project_dir: Path) -> str:
    escaped = str(project_dir.resolve()).replace('"', '""')
    return (
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.CurrentDirectory = "{escaped}"\n'
        'WshShell.Run "uv run pythonw -m voice_playback", 0, False\n'
    )


def set_autostart(
    enabled: bool,
    *,
    project_dir: Path | None = None,
    startup_dir: Path | None = None,
) -> Path | None:
    """啟用或停用 Windows 無黑窗開機自動啟動。"""
    script_path = get_startup_script_path(startup_dir)
    if not enabled:
        if script_path.exists():
            script_path.unlink()
        return None

    script_path.parent.mkdir(parents=True, exist_ok=True)
    target_dir = project_dir or get_project_root()
    script_path.write_text(build_vbs_content(target_dir), encoding="utf-8")
    return script_path
