"""支援 `uv run python -m voice_playback` 與 `uv run pythonw -m voice_playback` 啟動。"""

from voice_playback.main import cli

if __name__ == "__main__":
    raise SystemExit(cli())
