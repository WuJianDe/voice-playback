# Changelog

本專案變更紀錄遵循 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/) 與 [Semantic Versioning](https://semver.org/)。

## [Unreleased]

### Added

- 「一般與快捷鍵」可調整單次錄音上限。分段辨識與潤稿顯示進度，處理中可按取消鍵。辨識缺段或焦點改變時，可在「歷史紀錄」取回未貼上的文字。
- 新增[設定與 CLI 參考](docs/CONFIGURATION.md)、[隱私與備份](docs/PRIVACY.md)、[故障排除](docs/TROUBLESHOOTING.md)與[開發指南](CONTRIBUTING.md)。
- 在 [.env.example](.env.example) 補列 `VOICE_PLAYBACK_DATA_DIR` 與 `VOICE_PLAYBACK_MODELS_DIR`，說明環境變數的讀取方式。

### Changed

- [快速開始](README.md)分開說明 CPU 純轉錄和本機 AI 潤稿。補充 `--setup-fast` 寫入的設定、需另備的 `llama-server.exe` 和連線驗證方式。
- [技術規格](docs/SPEC.md)修正狀態圖、語音改寫失敗時的處理、詞典支援範圍、剪貼簿還原限制和分項測速的解讀。
- [長錄音](docs/SPEC.md#長錄音處理)預設上限改為 600 秒，最長 1,800 秒。預覽只取尾端 5 秒，辨識每段最多 25 秒，長文分段潤稿。自動啟動的 4B 伺服器上下文改為 4,096 tokens。
- 每次錄音固定辨識和潤稿設定。部分辨識失敗時不自動貼上。潤稿遭截斷、連續失敗或用完時間預算時保留未完成段落的原文。

## [0.1.0] - 2026-12-26

### Added

- 「一般與快捷鍵」可調整單次錄音上限。分段辨識與潤稿顯示進度，處理中可按取消鍵。辨識缺段或焦點改變時，可在「歷史紀錄」取回未貼上的文字。- **極速雙層本機語音管線**：
  - 內建 `SenseVoiceSmall INT8`（`sherpa-onnx`，CPU 推論、零 VRAM，5 秒音訊實測 ~110 ms）與 `faster-whisper`（CTranslate2 + CUDA 12.9／cuDNN 9 DLL 自動註冊，支援 `turbo`、`breeze-asr-25`、`medium`、`large-v3`、`small`），並提供 OpenAI-Compatible 雲端 STT 備援。
  - 內建 Silero VAD（ONNX）靜音裁切、OpenCC 繁體校正（`s2tw`／`s2twp`）與 Whisper 幻覺句過濾。
- **AI 智慧潤稿與 Speak-to-Edit 語音改寫**：
  - 統一對接 OpenAI-Compatible API（支援本機 `llama-server`／Ollama／LM Studio 與雲端 Gemini／OpenAI／Groq）。
  - 整合本機純 GPU `Qwen3-4B-Instruct-2507 (Q4_K_M)` 背景無黑窗自動啟停與 KV 快取預熱（RTX 5060 實測熱機潤稿 164～351 ms、Speak-to-Edit 163 ms）。
  - 針對台灣繁體中文與中英技術混講設計 Few-Shot 校對 Prompt，內建 XML 標籤隔離、思考模式關閉、防幻覺長度保護與超時自動降級。
- **零等待音訊與 Windows 系統整合**：
  - 麥克風常駐預熱環形緩衝（<1 ms 開錄、180 ms 防吃首字）、USB 麥克風熱插拔自動重整與死串流 `abort()` 防卡死偵測。
  - Win32 低階全域快捷鍵（支援 `toggle`／`push_to_talk`／`hybrid`、第二組 Speak-to-Edit 快捷鍵、`Esc` 取消，完整支援 `A`–`Z`、`F1`–`F12` 與左右修飾鍵）。
  - Win32 安全文字注入（終端機自動 `Ctrl+Shift+V`、背景非同步剪貼簿還原、系統管理員視窗 UIPI 偵測提醒）。
  - 相容 Windows 11 Smart App Control 的無黑窗啟動器（`VoicePlayback.vbs`）、單一實例 IPC 視窗喚醒與開機自動啟動。
- **PySide6 桌面介面**：
  - 無焦點透明置頂懸浮波形膠囊（支援多螢幕滑鼠跟隨與錄音即時分段字幕預覽）。
  - 系統匣常駐選單與七頁式主視窗（一般與快捷鍵／語音模型管理與測速／AI 潤稿／App 情境感知規則／個人詞典／歷史紀錄／使用統計儀表板）。
- **測試與文件**：50 項自動化單元測試（`pytest`）、Ruff 靜態檢查、完整規格書（`docs/SPEC.md`）與一鍵建立桌面捷徑腳本。
