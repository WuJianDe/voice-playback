# Changelog

本專案變更紀錄遵循 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/) 與 [Semantic Versioning](https://semver.org/)。

## [0.1.0] - 2026-12-26

### Added
- **極速雙層本機語音管線**：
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
