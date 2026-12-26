# Voice Playback

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform Windows 11](https://img.shields.io/badge/Platform-Windows%2011-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E.svg)](LICENSE)

**Windows 11 本機優先的即時語音轉文字與 AI 智慧潤稿桌面工具** — 結合 [Handy](https://github.com/cjpais/Handy) 的本機隱私與跨軟體秒貼體驗，以及 Typeless 風格的 AI 同音糾錯、去贅詞、句中自我修正、情境感知與語音改寫能力，針對 **台灣繁體中文與中英技術混講工作流** 最佳化。

> 在 **NVIDIA RTX 5060 Laptop (8GB VRAM)** 實測：以 **SenseVoiceSmall ONNX（0 VRAM）＋ 純 GPU Qwen3-4B** 全離線運作，從停止說話到潤稿完成貼上僅需 **0.27 ～ 0.46 秒**。

---

## 核心特色

- **跨軟體全域快捷鍵**：在任何輸入框（瀏覽器、LINE、VS Code、Word、Windows Terminal）觸發語音輸入；支援 **按一下切換（Toggle，預設）**、**按住說話（Push-to-Talk）**、**混合智慧**三種模式，錄音中按 `Esc` 立即取消。
- **Speak-to-Edit 語音改寫**：先選取任意軟體中的文字，再按 `Ctrl + Shift + Space` 口述指令（如「翻成自然英文」「改正式一點」「整理成條列」），自動擷取、改寫並覆蓋貼回原處。
- **無焦點懸浮波形窗＋即時字幕預覽**：透明置頂絕不搶焦點，支援多螢幕自動跟隨滑鼠所在螢幕，即時繪製 30 FPS 音量波形並在錄音中顯示即時文字草稿。
- **雙本機語音引擎熱切換**：
  - `SenseVoiceSmall INT8`（`sherpa-onnx`，CPU 推論、0 VRAM，5 秒音訊 ~110 ms）
  - `faster-whisper`（CTranslate2 + CUDA 12.9／cuDNN 9 DLL 自動註冊，支援 `turbo`、`breeze-asr-25` 聯發科台灣微調版、`medium`、`large-v3`、`small`）
  - 另支援 OpenAI / Groq Whisper 雲端 API 備援。
- **AI 智慧潤稿（預設 100% 離線）**：
  - 內建本機純 GPU `llama-server` 背景無黑窗自動啟停與 KV 快取預熱（預設對接 `Qwen3-4B-Instruct-2507 Q4_K_M`，關閉軟體自動釋放顯存）。
  - 亦可一鍵切換 Ollama、LM Studio 或雲端 OpenAI-Compatible API（Gemini / OpenAI / Groq），並具備 XML 防注入隔離、長度異常防幻覺與超時自動降級保護。
- **App 情境感知與個人詞典**：依目前焦點視窗進程與標題（含瀏覽器分頁如 Gmail／Notion）自動切換潤稿風格與貼上按鍵；個人詞典同時強化語音辨識、LLM 提示詞與確定性後處理替換。
- **零等待音訊與安全注入**：麥克風常駐預熱環形緩衝（<1 ms 開錄、180 ms 防吃首字）、USB 麥克風熱插拔自動重整、背景非同步剪貼簿還原、終端機自動 `Ctrl+Shift+V` 與系統管理員視窗（UIPI）偵測提醒。
- **相容 Windows 11 Smart App Control**：透過 `uv` 執行已簽署 Python runtime 與 `wscript.exe` 無黑窗啟動器，免打包未簽署 `.exe`。

---

## 系統架構

```mermaid
flowchart LR
    HK["Win32 全域快捷鍵"] --> CTRL["PipelineController 狀態機"]
    MIC["預熱麥克風環形緩衝"] --> VAD["Silero VAD ONNX"]
    VAD --> STT["SenseVoiceSmall / faster-whisper"]
    STT --> NORM["OpenCC 繁體校正與幻覺過濾"]
    NORM --> LLM["純 GPU 4B / OpenAI-Compat 潤稿"]
    CTX["焦點視窗 App 情境規則"] --> LLM
    DICT["個人詞典"] --> STT
    DICT --> LLM
    LLM --> INJ["Win32 SendInput 貼上與非同步還原"]
    CTRL --> HUD["無焦點懸浮波形與預覽窗"]
    INJ --> DB["SQLite 歷史與使用統計"]
```

---

## 實機效能參考（Windows 11 + RTX 5060 Laptop 8GB）

| 模組／模型 | 裝置與記憶體 | 實測耗時 | 備註 |
| :--- | :--- | :--- | :--- |
| **`SenseVoiceSmall INT8`**（預設 STT） | CPU (ONNX)／**0 MB VRAM** | **110 ms**（5 秒音訊） | 載入 1.02s，極速不佔顯卡 |
| **`faster-whisper turbo`** | RTX 5060 (`float16`, `beam=1`)／~1.6 GB VRAM | **235 ms**（5 秒音訊） | 載入 2.08s，中英原生準度穩 |
| **`Qwen3-4B-Instruct-2507 Q4_K_M`**（預設 LLM） | RTX 5060 全 GPU／~2.8 GB VRAM | **164～351 ms**（熱機） | Prompt 1,548 tok/s，生成 83 tok/s |
| **Speak-to-Edit 語音改寫** | RTX 5060 全 GPU | **163 ms** | 選取翻譯／改寫 |
| **端到端總延遲（預設組合）** | ~2.8 GB VRAM | **0.27 ～ 0.46 秒** | 含背景非同步剪貼簿還原 |

---

## 快速開始

### 系統需求
- Windows 11（64-bit）
- [`uv`](https://docs.astral.sh/uv/)（安裝指令：`winget install --id=astral-sh.uv -e`）
- 選配：NVIDIA GPU（支援 CUDA 12.x，供 `faster-whisper` GPU 加速與純 GPU `llama-server` 潤稿）

### 1. 下載與安裝依賴
```powershell
git clone git@github.com:WuJianDe/voice-playback.git
cd voice-playback
uv sync --python 3.12
```

### 2. 一鍵下載極速本機模型（SenseVoiceSmall + Qwen3-4B）
```powershell
uv run voice-playback --setup-fast
```
> 若僅需下載特定 `faster-whisper` 模型（例如 `turbo` 或聯發科台灣微調版 `breeze-asr-25`），可執行 `uv run voice-playback --download turbo` 或在主視窗「語音模型（STT）」分頁一鍵下載。

### 3. 建立桌面一鍵圖示捷徑
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\create_desktop_shortcut.ps1
```

### 4. 一鍵啟用
雙擊桌面上的 **「Voice Playback」** 圖示即可無黑窗啟動並自動常駐系統匣（執行中再點一次會直接喚醒主視窗，不會重複啟動）。

---

## 日常操作指南

1. **語音輸入**：將游標點進任意輸入框 → 按一下快捷鍵（預設 `Right Alt`，可於設定頁錄製自訂鍵）開始錄音 → 講完再按一下結束，文字即自動潤稿並貼上；錄音中按 `Esc` 立即取消。
2. **語音改寫（Speak-to-Edit）**：反白選取任意文字 → 按 `Ctrl + Shift + Space` 口述修改指令 → 放開／再按結束即可直接取代原文。
3. **本機純 GPU 4B 潤稿**：若有安裝 CUDA 版 `llama-server.exe`（可至設定頁「AI 潤稿」指定路徑），啟用「自動無黑窗啟停」後會隨軟體自動啟動並於結束時釋放 VRAM；亦可在同分頁切換為 Ollama、LM Studio、雲端 API 或關閉潤稿（純轉錄）。
4. **越用越準**：在「個人詞典」新增專有名詞與常見誤聽替換（內建「載入台灣開發範例詞典」）；在「一般與快捷鍵」可隨時點「測試麥克風」確認收音狀態或開啟「登入 Windows 自動啟動」。

---

## CLI 診斷與開發指令

```powershell
# 檢查 CUDA DLL 與 CTranslate2 GPU 狀態
uv run voice-playback --check-gpu

# 測試目前設定的 LLM 潤稿端點連線與回應
uv run voice-playback --check-llm

# 執行交錯 A/B 實機測速（SenseVoice vs turbo + 純 GPU 4B）
uv run voice-playback --benchmark-ab

# 程式碼檢查與自動化測試（50 項單元測試）
uv run ruff check src tests
uv run pytest -v
```

---

## 資料與隱私設計

- **音訊全程駐留記憶體**：錄音資料預設僅存於 RAM，辨識完成立刻釋放，不寫入硬碟。
- **設定與本機紀錄**：存放於 `%APPDATA%\VoicePlayback\config.toml` 與 `history.db`（支援於設定中將保留天數設為 `0` 啟用零留存模式）；日誌寫入 `%APPDATA%\VoicePlayback\app.log`。
- **憑證安全**：雲端 API Key 一律儲存於 Windows 認證管理員（Credential Manager）或環境變數（見 `.env.example`），絕不寫入設定檔與日誌。

---

## 專案文件

- 完整產品與技術規格書：[docs/SPEC.md](docs/SPEC.md)
- 版本變更紀錄：[CHANGELOG.md](CHANGELOG.md)
- 授權條款：[MIT License](LICENSE)
