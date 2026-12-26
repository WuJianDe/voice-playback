"""Windows 無黑窗開機自動啟動腳本產生與移除測試。"""

from pathlib import Path

from voice_playback.platform.win32.autostart import (
    is_autostart_enabled,
    set_autostart,
)


def test_autostart_enable_and_disable_in_temp_dir(tmp_path: Path) -> None:
    startup_dir = tmp_path / "Startup"
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    assert is_autostart_enabled(startup_dir) is False

    vbs_path = set_autostart(True, project_dir=project_dir, startup_dir=startup_dir)
    assert vbs_path is not None and vbs_path.exists()
    assert is_autostart_enabled(startup_dir) is True

    content = vbs_path.read_text(encoding="utf-8")
    assert "uv run pythonw -m voice_playback" in content
    assert str(project_dir.resolve()) in content

    set_autostart(False, project_dir=project_dir, startup_dir=startup_dir)
    assert is_autostart_enabled(startup_dir) is False
