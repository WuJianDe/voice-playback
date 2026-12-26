# 即時語音轉文字桌面軟體 — 完整產品與技術規格書

> 本規格書以 **Windows 11 + NVIDIA RTX 5060 Laptop 8GB VRAM** 本機環境為基準，整合 **Handy**（本機隱私、全域快捷鍵、零延遲自動貼上）與 **Typeless**（AI 語意潤稿、去贅詞、自我修正、情境感知、個人詞典與語音改寫）的核心能力，並針對**台灣繁體中文與中英夾雜工作流**深度最佳化。

---

## 1. 產品定位與設計目標

### 1.1 核心價值
在 Windows 任何可輸入文字的軟體中，透過單一全域快捷鍵開口說話，於 **0.3～0.5 秒**內完成**本機高準確率繁中辨識**與**本機純 GPU AI 智慧潤稿**，自動貼上至游標所在處，不打斷現有工作流程。

### 1.2 實測基準環境
- **作業系統**：Windows 11（支援開啟 Smart App Control）
- **GPU**：NVIDIA GeForce RTX 5060 Laptop GPU（Blackwell 架構 `sm_120`，8 GB VRAM，CUDA 12.8+）
- **Python 工具鏈**：Python 3.12 + `uv`

### 1.3 設計原則
1. **隱私預設 100% 本機**：音訊僅留存於記憶體，語音辨識（STT）與 AI 潤稿（LLM）預設完全離線運行，亦保留切換雲端 API 的彈性。
2. **單一入口一鍵啟用**：透過 `VoicePlayback.vbs` 搭配桌面捷徑無黑窗啟動，支援 `QLocalServer` 單一實例喚醒。
3. **不搶焦點、不破壞剪貼簿**：懸浮狀態窗採用 `WS_EX_NOACTIVATE` 絕不搶焦點；文字貼上後於背景非同步還原原剪貼簿內容。
4. **相容 Smart App Control**：以已簽署的 `uv` 與 `wscript.exe` 驅動，不編譯未簽署獨立 `.exe`。

---

## 2. 使用者體驗與狀態機

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Recording : 觸發語音輸入或 Speak-to-Edit 快捷鍵
    Recording --> Idle : 按下 Esc 取消、過短或麥克風無訊號
    Recording --> Transcribing : 結束錄音（Toggle 再按或 Push-to-Talk 放開）
    Transcribing --> Idle : 無有效語音或幻覺過濾後為空
    Transcribing --> Refining : 已啟用 AI 潤稿或 Speak-to-Edit 模式
    Transcribing --> Injecting : 純轉錄模式
    Refining --> Injecting : 潤稿完成或超時／異常安全降級回原文
    Injecting --> Idle : Win32 SendInput 自動貼上並背景還原剪貼簿
    Transcribing --> Error : 推論例外
    Injecting --> Error : UIPI 管理員權限受限（保留文字於剪貼簿）
    Error --> Idle : 顯示明確提示並寫入歷史紀錄與日誌
```

### 2.1 快捷鍵與視覺回饋
- **三種觸發模式**：`toggle`（預設，按一下開始、再按一下結束）、`push_to_talk`（按住說、放開結束）、`hybrid`（短按切換、長按按住說）；錄音中按 `Esc` 立即取消。
- **第二組快捷鍵（Speak-to-Edit）**：預設 `ctrl+shift+space`，自動擷取目前反白選取的文字並依口述指令改寫覆蓋。
- **無焦點懸浮膠囊（Overlay HUD）**：自動定位於滑鼠所在螢幕底部中央，顯示 30 FPS 音量波形、秒數、模式標籤與即時分段字幕預覽，完成後短暫顯示輸出預覽與毫秒耗時。
- **系統匣與七頁式主視窗**：含頂部快速控制列與「一般與快捷鍵」「語音模型（STT）」「AI 潤稿」「App 情境規則」「個人詞典」「歷史紀錄」「使用統計」七個分頁。

---

## 3. 核心技術模組規格

### 3.1 音訊擷取、預熱與熱插拔（`audio/`）
- **取樣格式**：16,000 Hz、Mono、float32 PCM（`sounddevice` + `numpy`）。
- **零等待預熱環形緩衝**：常駐開啟麥克風串流並保存 180 ms 前置音訊，按鍵 `<1 ms` 立即開錄不吃首字。
- **斷線與熱插拔防呆**：偵測到 `0 callbacks`（麥克風休眠或拔除）時改用 `stream.abort()` 避免阻塞 10 秒，自動重整 PortAudio 後端並跳出明確警告；設定頁提供 0.6 秒「測試麥克風」功能。
- **Silero VAD**：直接複用 `faster-whisper` 內建 Silero VAD ONNX（CPU 執行、零 VRAM），裁切頭尾靜音並略過誤觸。

### 3.2 語音辨識引擎抽象層（`stt/`）
| 引擎 | 模型 | 裝置／VRAM | 5 秒音訊實測耗時 | 定位 |
| :--- | :--- | :--- | :--- | :--- |
| `sensevoice`（預設） | `SenseVoiceSmall INT8` (`sherpa-onnx`) | CPU (ONNX)／**0 VRAM** | **110 ms** | 極速、零顯存、搭純 GPU 4B 最順 |
| `faster_whisper` | `turbo` (`large-v3-turbo`, `float16`, `beam=1`) | RTX 5060／~1.6 GB | **235 ms** | 高準度中英混講首選 |
| `faster_whisper` | `breeze-asr-25`（CT2 `int8_float16`） | RTX 5060／~2.0 GB | ~350～550 ms（預估） | 聯發科台灣口音＋中英技術詞專攻 |
| `faster_whisper` | `medium` / `large-v3` / `small` | GPU / CPU | 256～259 ms（`medium`/`large-v3` 實測） | 多模型自由切換 |
| `openai_compatible` | OpenAI / Groq Whisper API | 雲端／0 VRAM | 視網路 | 省電備援 |

- 內建 Windows CUDA 12.9／cuDNN 9 DLL 目錄自動註冊（`cuda_dll.py`）、OpenCC 繁體校正（`s2tw`／`s2twp`）與靜音幻覺句過濾。

### 3.3 AI 潤稿與純 GPU 4B 伺服器管理（`llm/`）
- **背景無黑窗自動啟停（`local_server.py`）**：獨立埠號 `18181`（不干擾使用者其他 `llama-server`），全層放進 RTX 5060 VRAM（`--n-gpu-layers 99 --flash-attn on`，不開 `--cpu-moe`），啟動後自動做 1-token KV 快取預熱，關閉軟體自動結束子進程釋放顯存。
- **預設模型**：`Qwen3-4B-Instruct-2507 (Q4_K_M)`（~2.8 GB VRAM，RTX 5060 實測 Prompt Eval 1,548 tok/s、生成 83 tok/s、熱機潤稿 164～351 ms、Speak-to-Edit 163 ms）。
- **防幻覺與降級護欄**：帶台灣實戰範例的 Few-Shot System Prompt、`<transcript>`／`<selected_text>` XML 標籤隔離、`enable_thinking: false`、`cache_prompt: true`、輸出長度暴增檢查與 0.6s 本機快速連線超時降級。

### 3.4 App 情境感知、個人詞典與文字注入（`core/`, `platform/win32/`, `storage/`）
- **App 情境規則**：依焦點視窗標題與進程名稱比對（標題優先，可區分瀏覽器分頁如 Gmail／Notion），自動套用對應潤稿強度、提示詞與貼上按鍵；內建「程式開發與終端機」「即時通訊聊天」「正式書信與文件」三組台灣預設。
- **個人詞典**：同時注入 STT `initial_prompt`、LLM 詞典參考與最終確定性替換（支援中英文邊界保護與正則，提供 JSON 匯入匯出）。
- **Win32 文字注入**：支援剪貼簿貼上（終端機自動 `Ctrl+Shift+V`）與 Unicode 逐字輸入；貼上後背景非同步還原原剪貼簿文字（0 ms 阻塞）；遇系統管理員權限視窗（UIPI）自動保留文字於剪貼簿並提醒使用者。
- **SQLite 持久化與統計**：儲存轉錄歷史、詞典、情境規則與使用統計（累計字數、平均 STT／LLM 耗時、預估節省打字時間、常用軟體排行），支援零留存隱私模式（`history_retention_days = 0`）。

---

## 4. 測試與驗證清單

- 自動化單元測試（`pytest`，共 50 項）：涵蓋設定驗證、SQLite CRUD 與零留存、詞典替換、幻覺過濾、OpenCC、Silero VAD、雙快捷鍵與 `A`–`Z` 虛擬鍵碼、LLM 護欄與 Speak-to-Edit、App 情境比對、開機自啟動、預熱環形緩衝與死串流 `abort()` 保護。
- 靜態檢查：`ruff check src tests` 零錯誤。
- CLI 實機基準測試：`--check-gpu`、`--check-llm`、`--benchmark`、`--benchmark-ab`（交錯 A/B 實測）。
