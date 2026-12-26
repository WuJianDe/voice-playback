$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$vbsPath = Join-Path $repoRoot "VoicePlayback.vbs"
$iconPath = Join-Path $repoRoot "assets\voice_playback.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktop "Voice Playback.lnk"

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = "wscript.exe"
$sc.Arguments = "//nologo `"$vbsPath`""
$sc.WorkingDirectory = $repoRoot
if (Test-Path $iconPath) {
    $sc.IconLocation = "$iconPath,0"
}
$sc.Description = "Voice Playback - 即時語音轉文字與 AI 智慧潤稿"
$sc.Save()

Write-Output "已建立桌面捷徑：$lnkPath"
