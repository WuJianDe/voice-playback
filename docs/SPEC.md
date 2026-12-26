# 即時語音轉文字桌面軟體 — 完整產品與技術規格書

> 本規格書以 **Windows 11 + NVIDIA RTX 5060 Laptop 8GB VRAM** 本機環境為基準，整合 **Handy**（本機隱私、全域快捷鍵、零延遲感自動貼上）與 **Typeless**（AI 語意潤稿、去贅詞、自我修正、情境語氣、個人詞典）的核心能力，並針對**台灣繁體中文與中英夾雜工作流**深度最佳化。

---

## 1. 產品定位與設計目標

### 1.1 專案基本資訊
- **工作目錄**：`d:\vibe-code\voice-playback`
- **套件命名**：`voice_playback`
- **核心價值**：在 Windows 任何可輸入文字的軟體中，透過單一全域快捷鍵開口說話，於 1～2 秒內完成**本機高準確率繁中辨識**與**本機／雲端 AI 智慧潤稿**，自動貼上至游標所在處，不打斷現有工作流程。

### 1.2 實測基準環境
- **作業系統**：Windows 11（開啟 Smart App Control）
- **GPU**：NVIDIA GeForce RTX 5060 Laptop GPU（Blackwell 架構 `sm_120`，8,151 MiB VRAM，驅動 `610.74` 支援 CUDA 12.8+）
- **Python 工具鏈**：`uv 0.13.13`
- **本機 LLM 推論伺服器**：`D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe`（預設 `http://127.0.0.1:8080/v1`）

### 1.3 設計原則
1. **MVP 優先、分階段交付**：先完成穩定的「快捷鍵錄音 → 本機辨識 → 可選 LLM 潤稿 → 自動貼上」閉環，再迭代進階情境與即時預覽。
2. **隱私預設本機**：語音辨識（STT）預設 100% 在本機 GPU 運行，音訊不離開電腦；LLM 潤稿預設對接本機 `llama-server`（Qwen4），亦可切換關閉或雲端 API。
3. **不搶焦點、不破壞剪貼簿**：懸浮狀態窗絕不搶奪目前視窗焦點；透過剪貼簿貼上後自動還原使用者原本的剪貼簿內容。
4. **避開 Windows 環境地雷**：以 `uv` 管理 Python 執行環境，避免自行編譯未數位簽署的 `.exe` 遭到 Smart App Control 攔截。

---

## 2. 使用者體驗與核心互動流程

### 2.1 運作狀態機

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Recording : 按下全域快捷鍵
    Recording --> Idle : 按下 Esc 取消或錄音過短
    Recording --> Transcribing : 放開按鍵或再次切換
    Transcribing --> Idle : 無有效語音或辨識為空
    Transcribing --> Refining : 已啟用 LLM 潤稿
    Transcribing --> Injecting : 未啟用 LLM 潤稿
    Refining --> Injecting : 潤稿完成或超時降級為原文
    Injecting --> Idle : 自動貼上並還原剪貼簿
    Transcribing --> Error : 推論失敗
    Injecting --> Error : 權限受限或無法貼上
    Error --> Idle : 顯示提示並寫入歷史紀錄
```

### 2.2 快捷鍵與觸發模式
| 模式 | 操作方式 | 適用場景 |
| :--- | :--- | :--- |
| **Push-to-Talk（按住說話，預設）** | 按住快捷鍵（預設 `Right Alt` 或自訂組合鍵）說話，放開即結束 | 短句回覆、聊天、快速輸入提示詞 |
| **Toggle（切換開關）** | 按一下開始錄音，再按一下結束 | 長段口述、寫文章或筆記 |
| **混合智慧模式（選用）** | 長按超過 350ms 視為 Push-to-Talk；短按放開視為 Toggle | 單一快捷鍵兼顧兩種習慣 |
| **取消錄音** | 錄音期間按下 `Esc` | 講錯想重來，立即中止不送辨識 |
| **語音指令改寫（Phase 3）** | 選取文字後按第二組快捷鍵（如 `Ctrl+Shift+Space`）口述指令 | 「翻成自然英文」「改正式一點」「整理成三點」 |

### 2.3 視覺回饋（Floating Overlay HUD & System Tray）
- **懸浮膠囊視窗（Overlay HUD）**：置頂、透明背景、無邊框、不可取得焦點（`Qt.WindowDoesNotAcceptFocus` + Win32 `WS_EX_NOACTIVATE` + `WS_EX_TOOLWINDOW`），於主螢幕底部中央顯示錄音波形、辨識／潤稿狀態、完成預覽與錯誤提示。
- **系統匣（System Tray）**：常駐圖示依狀態變色（灰待機、紅錄音、藍處理、黃暫停）；右鍵選單支援開設定、切潤稿模式、手動釋放 VRAM、暫停監聽、結束程式。

---

## 3. 功能規格詳述

### 3.1 音訊擷取與前處理（Audio & VAD）
- 16,000 Hz、單聲道（Mono）、32-bit float PCM（`sounddevice` + `numpy`）。
- 內建 Silero VAD（ONNX via `faster-whisper.vad`，CPU 執行）裁切頭尾靜音並忽略 `< 0.3s` 誤觸。
- 記憶體生成輕量開始／結束／取消提示音，透過 `winsound` 非同步播放，免外部音檔且不搶麥克風串流。

### 3.2 語音辨識引擎（STT Abstraction Layer）
| 引擎代號 | 模型／服務 | 定位與速度 |
| :--- | :--- | :--- |
| `faster_whisper` (`turbo`) | `faster-whisper` `turbo` (`large-v3-turbo`, `int8_float16`, `beam_size=1`) | **預設極速高準**，4 層 decoder，10 秒語音約 0.15～0.3 秒 |
| `faster_whisper` (`breeze`) | `phate334/Breeze-ASR-25-int8-CT2` (`int8_float16`, `beam_size=1`) | 台灣口音＋中英技術混講專攻，約 0.35～0.55 秒 |
| `faster_whisper` (`medium`/`large-v3`) | 本機已快取 `Systran/faster-whisper-medium` / `large-v3` | 零額外下載即可執行，供離線備用與測速對照 |
| `openai_compatible` | OpenAI / Groq Whisper API | 雲端備援模式 |

- 搭配個人詞典 `initial_prompt`、OpenCC（`s2tw` / `s2twp`）繁體校正、Whisper 靜音幻覺句過濾。

### 3.3 AI 智慧潤稿引擎（LLM Post-Processing）
- **Local LLM（預設，完全離線）**：預設對接 `http://127.0.0.1:8080/v1`（本機 `D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe`，亦可改接 Ollama / LM Studio 或輕量 4B 模型），請求自動帶入 `chat_template_kwargs: {"enable_thinking": false}` 強制關閉思考模式壓低延遲。
- **Off（純轉錄 / Handy 模式）**：跳過 LLM，僅跑 OpenCC 與個人詞典替換。
- **Cloud LLM（省 VRAM 備援）**：任何 OpenAI-Compatible 端點（Gemini / OpenAI / Groq）。
- 支援三級潤稿強度（`light` / `standard` / `structured`）、XML 標籤隔離防 Prompt Injection、超時與長度暴增自動降級回 STT 原文。

### 3.4 個人詞典、文字注入與歷史紀錄
- **個人詞典**：名詞強化清單（注入 STT & LLM Prompt）＋ 強制替換表（支援正則與大小寫不敏感）。
- **Win32 文字注入**：剪貼簿文字備份 → 寫入輸出文字 → `SendInput` 送出 `Ctrl+V`（終端機名單自動改送 `Ctrl+Shift+V`）→ 延遲 220ms 還原原剪貼簿；遇系統管理員視窗（UIPI）自動偵測並保留於剪貼簿提示使用者。
- **SQLite 紀錄與隱私**：儲存時間、耗時拆解、目標 App、原文與潤稿文；支援搜尋、一鍵複製、保留天數清理與零留存模式（`history_retention_days = 0`）。音訊全程只存於記憶體。

---

## 4. 階段路線圖與驗收標準

- **Phase 1（MVP）**：全域快捷鍵（Push-to-Talk / Toggle / Hybrid / Esc 取消）＋ 錄音與 Silero VAD ＋ `faster-whisper` GPU 推論與測速工具 ＋ Qwen4 / OpenAI-Compatible 潤稿與降級防護 ＋ 個人詞典 ＋ Win32 自動貼上與剪貼簿還原 ＋ PySide6 系統匣、無焦點懸浮膠囊、設定與歷史紀錄視窗 ＋ 自動化單元測試。
- **Phase 2**：App 情境感知多 Profile、懸浮窗即時分段字幕預覽、模型下載管理 UI、SenseVoiceSmall ONNX 引擎。
- **Phase 3**：Speak-to-Edit 選取文字語音改寫、無黑窗開機自啟動、節省時間統計儀表板。
