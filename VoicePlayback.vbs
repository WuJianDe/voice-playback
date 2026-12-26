Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\vibe-code\voice-playback"
WshShell.Run "uv run pythonw -m voice_playback --show-settings", 0, False
