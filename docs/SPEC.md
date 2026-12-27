# Voice Playback 產品與技術規格

Voice Playback 是 Windows 11 x64 的語音輸入桌面工具，使用 Python 3.12、uv 和 PySide6。主要情境是繁體中文口述、中英技術詞彙混講，以及在目前的編輯器中改寫選取文字。預設在本機辨識、連線到本機文字模型，使用者也可分別指定外部服務。

本文描述目前原始碼的行為，與 0.1.0 的差異見[長錄音處理](#長錄音處理)。日常操作見 [README](../README.md)，欄位、模型與 CLI 見[設定指南](CONFIGURATION.md)。

## 程式架構

```mermaid
flowchart TD
    HK["Win32 全域快捷鍵"] --> CTRL["PipelineController"]
    CTRL --> HUD["系統匣、懸浮窗與設定視窗"]
    CTRL --> MIC["麥克風與前置緩衝"]
    MIC --> VAD["檢查長度、選用 Silero VAD"]
    VAD --> STT["SenseVoice、faster-whisper 或音訊 API"]
    STT --> TXT["OpenCC 轉換與常見幻覺過濾"]
    TXT --> MODE{"工作模式"}
    MODE -->|純轉錄| REP["套用詞典替換"]
    MODE -->|一般潤稿| REF["辨識稿與情境指示"]
    MODE -->|語音改寫| EDIT["選取文字與口述指令"]
    REF -->|成功或退回辨識稿| REP
    EDIT -->|成功| REP
    EDIT -->|失敗| KEEP["保留原文，停止處理"]
    REP --> INJ["剪貼簿貼上或 Unicode 輸入"]
    INJ --> DB["依保留設定寫入 SQLite"]
```

[main.py](../src/voice_playback/main.py) 分派 CLI 指令與桌面啟動流程。桌面模式透過 Windows 具名互斥鎖判斷是否已有執行個體，偵測到時會嘗試用 `QLocalSocket` 通知原視窗。桌面捷徑會傳入 `--show-settings`，登入自動啟動使用另一份啟動腳本，預設只常駐系統匣。

[PipelineController](../src/voice_playback/core/controller.py) 負責流程與狀態。Qt 主執行緒處理介面、狀態訊號與計時器。三個單一工作執行緒的工作佇列分別處理辨識與模型操作（`vp-worker`）、錄音預覽（`vp-preview`）、本機 LLM 伺服器啟動（`vp-bg`）。預覽工作會檢查錄音序號與狀態，避免上一段字幕出現在下一次錄音。

## 狀態與失敗處理

以下是主要狀態轉換。`loading` 表示本機模型尚未載入。載入和首次推論可能在同一次呼叫裡完成，畫面可直接進入潤稿或貼上。

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> paused : 暫停全域快捷鍵
    paused --> idle : 恢復監聽
    idle --> recording : 口述開始或已擷取選取文字
    recording --> idle : 取消
    recording --> transcribing : 結束錄音
    transcribing --> idle : 取消、無有效音訊、無文字或失敗
    transcribing --> loading : 本機模型尚未載入
    loading --> idle : 取消、無文字或失敗
    loading --> transcribing : 分段辨識
    loading --> refining : 需潤稿或改寫
    loading --> injecting : 純轉錄
    transcribing --> refining : 需潤稿或改寫
    transcribing --> injecting : 純轉錄
    refining --> injecting : 成功或一般潤稿退回辨識稿
    refining --> idle : 取消、改寫失敗或結果為空
    injecting --> idle : 完成或顯示貼上失敗提示
```

| 情況 | 使用者看到的結果 |
| --- | --- |
| 語音改寫時無法取得選取文字 | 不開始錄音，提示先選取文字。 |
| 錄音太短、沒有有效語音或單段辨識結果為空 | 不貼上，這些提早結束的情況不新增歷史。 |
| 多段辨識缺漏或貼上前視窗不符 | 不自動貼上。可用的結果暫存在「歷史紀錄」供手動複製。 |
| 一般口述潤稿逾時、連線失敗、輸出為空、遭截斷或過長 | 該段改用原始辨識稿，套用詞典後繼續貼上，並顯示警告。 |
| 語音改寫失敗 | 保留選取原文，不把口述指令貼回去。即使一般潤稿關閉，改寫仍會嘗試使用設定的端點。 |
| 目標視窗權限較高或直接輸入失敗 | 嘗試把結果放到剪貼簿，提示手動貼上。 |
| 處理過程拋出未預期的例外 | 記錄日誌，依保留設定寫入錯誤紀錄，回到待機並顯示提示。 |

`ok`、`copied_only` 和 `error` 是轉錄紀錄的處理結果。`error` 也用於通知，控制器沒有獨立的錯誤狀態。`ok` 表示注入層回報成功，不保證目標軟體已接受文字。

## 核心模組

### 收音、快捷鍵與預覽

- [快捷鍵監聽](../src/voice_playback/platform/win32/hotkey.py)使用 Win32 低階鍵盤掛鉤。兩組快捷鍵共用切換、按住說話或混合模式。混合模式預設以 350 毫秒區分長短按。錄音、載入、辨識與潤稿中預設按 `Esc` 可取消。
- [錄音器](../src/voice_playback/audio/recorder.py)預設擷取 16 kHz、單聲道、float32，每次回呼約 30 毫秒。預熱時保留最近約 180 毫秒。若串流從未收到回呼，停止時會嘗試 `abort()`、關閉並重整 PortAudio。設定頁可進行約 0.6 秒的收音測試。
- [Silero VAD](../src/voice_playback/audio/vad.py)使用 faster-whisper 附帶的 ONNX 模型排除靜音。控制器會先略過短於 `min_speech_ms` 的錄音。VAD 執行異常會記錄警告並退回原音訊。
- [懸浮窗](../src/voice_playback/ui/overlay.py)依滑鼠所在螢幕定位，使用 Qt 無焦點設定和 Win32 `WS_EX_NOACTIVATE`，以約 33 毫秒間隔更新動畫。本機引擎已載入時，預設每隔 1,600 毫秒嘗試辨識最近 5 秒的音訊。預覽只供參考，停止後會重新辨識。雲端 STT 不提供錄音中預覽。

### 語音辨識與詞典

| 引擎 | 實作 | 詞典的作用 |
| --- | --- | --- |
| [SenseVoiceSmall](../src/voice_playback/stt/sensevoice.py) | sherpa-onnx INT8，CPU 推論，移除語言與情緒標記 | 忽略 `initial_prompt`，可在潤稿與最終替換階段生效。 |
| [faster-whisper](../src/voice_playback/stt/faster_whisper.py) | CTranslate2，CPU 或 CUDA。啟動時會嘗試註冊虛擬環境的 NVIDIA DLL 路徑 | 正式辨識時把常用詞放入 `initial_prompt`。 |
| [OpenAI 相容音訊 API](../src/voice_playback/stt/openai_api.py) | 在記憶體轉為 16 位元 WAV，送到 `/audio/transcriptions` | 有提示時一併送出，可能包含詞典內容。 |

各引擎會整理文字、依設定套用 OpenCC，並過濾已知的靜音幻覺及重複片語。這些規則可能略過與清單相同的真實口述。歷史中的「原始辨識」是經過上述處理的文字，還沒有經過 LLM 潤稿或最後一輪詞典替換。

[詞典](../src/voice_playback/core/dictionary.py)依順序加入辨識提示，加入新詞時以 220 字為預算，另提供最多 80 筆啟用的詞條給 LLM。最終替換先套用較長的一般誤聽詞，再套用正規表示式。範例與匯入規則見[個人詞典](CONFIGURATION.md#個人詞典)。

### 潤稿、改寫與本機伺服器

- [情境規則](../src/voice_playback/core/profiles.py)只用於一般口述，先比對錄音開始時的視窗標題，再比對程式名稱。預設情境為程式開發與終端機、即時通訊聊天、正式書信與文件。命中後可調整潤稿強度、附加指示及貼上方式。
- [文字模型用戶端](../src/voice_playback/llm/openai_compat.py)透過 `/chat/completions` 發送請求。[提示詞](../src/voice_playback/llm/prompts.py)用 XML 標籤區分逐字稿、選取內容與指令。輸出會清除思考標記和部分外層標籤。這些措施無法保證模型完全遵循指示。
- 一般潤稿的連線逾時為本機 0.6 秒、雲端 4 秒，單段逾時以設定值為下限，預設 8 秒，另依字數與剩餘預算調整。若輸出長度超過「原長乘上 `max_length_ratio`」和「原長加 40 字」兩者中較大者，會退回辨識稿。改寫使用獨立提示詞，逾時設定至少 12 秒，不套用一般潤稿的長度限制。
- [本機伺服器管理器](../src/voice_playback/llm/local_server.py)預設使用 `127.0.0.1:18181`。已啟用本機潤稿與自動啟動，且網址包含管理埠時，才會檢查 `/health`。若服務有回應就沿用，否則確認執行檔和 GGUF 存在後再啟動子程序。程式會嘗試用一個輸出 token 預熱新啟動的服務。
- 啟動參數包含 `--ctx-size 4096`、`--n-gpu-layers 99`、`--flash-attn on` 和 `--parallel 1`。實際 GPU 使用量依伺服器版本、硬體與模型而異。系統匣的「立即釋放 GPU 顯存」會卸載兩個本機語音模型並停止自行啟動的 LLM 子程序。閒置卸載只處理語音模型。

### 文字輸入與歷史

[文字注入器](../src/voice_playback/platform/win32/injector.py)使用 `SendInput` 模擬貼上或 Unicode 輸入。預設一般程式用 `Ctrl+V`，列在終端機清單的程式用 `Ctrl+Shift+V`。貼上前與實際送鍵前都會核對錄音開始時的視窗代碼（HWND）與處理程序 ID。不同或無法確認就不送鍵。同一視窗內換分頁、移動游標或變更選取範圍無法偵測，請等文字出現後再操作。還原功能在預設 220 毫秒後嘗試回填先前的純文字，不保證還原圖片、檔案或格式。語音改寫另用 `Ctrl+C` 擷取選取內容。

[SQLite 儲存層](../src/voice_playback/storage/database.py)將歷史、詞典、情境規則分表保存在 `history.db`。保留天數大於 0 時，啟動會清理過期紀錄。設為 0 會停止新增，也略過清理。詳見[隱私與備份](PRIVACY.md)。

統計排除 `error`，包含 `copied_only`。平均延遲僅採計大於零的對應耗時。節省時間以最終字數除以每分鐘 45 字，再減去錄音分鐘數，最低為零。清空歷史會影響統計。

## 長錄音處理

下表比較 0.1.0 與目前原始碼。舊設定檔已指定的值會沿用，缺少欄位才套用新預設。

| 項目 | 0.1.0 | 目前原始碼 |
| --- | --- | --- |
| 錄音預設／可設上限 | 180／600 秒 | 600／1,800 秒 |
| 預覽間隔與取樣範圍 | 1,100 毫秒，最近 10 秒 | 1,600 毫秒，最近 5 秒。只複製尾段音訊。 |
| 本機預覽引擎 | 使用目前的辨識引擎 | Whisper 模式優先用已載入的 SenseVoice 預覽，退回 Whisper 預覽時超過 15 秒暫停字幕，錄音仍繼續。 |
| 語音分段 | 控制器將音訊一次送交辨識 | 優先依 VAD 時間戳分組。連續語音過長、停用 VAD 或偵測出錯時按長度切分，每段最多 25 秒。 |
| 一般口述潤稿 | 一次請求 | 超過 380 字依句讀、空白及字元邊界分段，每次最多送出 320 字。保留分段處的空白與換行。過長的單一網址或反引號程式碼直接沿用原文。 |
| 程式自動啟動的 4B 上下文長度 | 2,048 tokens | 4,096 tokens |

啟用分段時，雲端 STT 或 LLM 可能收到多次請求。預覽不會取代最後的辨識。錄音上限也不代表外部服務能接受同樣長度或大小的輸入。

### 分段失敗與取消

1. 開錄時固定本次 STT 與 LLM 的設定和認證，回到待機後才套用新設定。若原設定或處理結束時的新設定停用歷史，這次不寫入歷史。
2. 各段依序辨識。網路錯誤、逾時或 HTTP 502、503、504 最多重試一次。HTTP 401、403、429 或連續兩段拋出例外時，停止其餘辨識。多段中有空白結果也視為缺段。若有缺段，保留成功文字與段號標記，略過潤稿、改寫及貼上。
3. 潤稿單段逾時取設定值與 `min(35, 6 + 字數 × 0.04)` 秒的較大值，再受剩餘預算限制。一般潤稿共用 60 秒預算，連續兩次失敗或預算耗盡就不再發出請求。已完成部分保留，其餘沿用原文。HTTP 逾時分別作用於連線與讀寫，進行中的請求可能晚於預算結束才返回，過期結果會捨棄。
4. 一般潤稿與改寫遇到 `finish_reason` 為 `length` 或 `content_filter` 時都不採用該回應。改寫使用單次請求，失敗時不覆蓋選取內容。
5. 取消鍵與設定視窗的「取消處理」會要求中止作業。已開始的推論或請求可能要等到返回才結束，取消後不貼上、不新增歷史或暫存。已進入 `injecting` 就不再受理取消。

## 測速方法

### 如何讀取數字

舊版在 Windows 11、NVIDIA RTX 5060 Laptop 8 GB 的分項紀錄如下。這些數字只供比較，實際時間會受模型、硬體、文字長度和預熱狀態影響。

| 項目 | 既有紀錄 | 條件 |
| --- | --- | --- |
| SenseVoiceSmall INT8 | 載入 1.02 秒，推論約 110 毫秒 | CPU，5 秒測試音訊 |
| faster-whisper turbo | 載入 2.08 秒，推論約 235 毫秒 | CUDA、float16、beam 1，約 1.6 GB 顯存 |
| Qwen3-4B-Instruct-2507 Q4_K_M | 熱機潤稿 164～351 毫秒，改寫範例 163 毫秒 | GPU，約 2.8 GB 顯存 |

懸浮窗的耗時是 STT 和 LLM 回報值的總和。把上表的 110 毫秒和 164～351 毫秒相加，約為 0.27～0.46 秒。這個加總未涵蓋停止收音、工作排隊、VAD、模型載入、送鍵到文字出現等完整流程，也不包含非同步剪貼簿還原。

### 重跑分項測試

在專案目錄執行。`--benchmark-ab` 需要 CUDA、SenseVoice、Whisper turbo，以及可用的本機 4B 執行檔與 GGUF。缺少語音模型時可能會下載。執行前請確認測試埠 `18199` 未被其他服務使用，以免測到既有端點。

```powershell
uv run voice-playback --check-gpu
uv run voice-playback --benchmark sensevoice
uv run voice-playback --benchmark turbo --compute-type float16 --local-only
uv run voice-playback --benchmark-ab
```

- [單模型測速](../src/voice_playback/stt/model_manager.py)分開記錄載入、第一次和第二次推論。Whisper 的 `--local-only` 需要已快取的模型。
- [交錯 A/B 測速](../src/voice_playback/main.py)先各預熱一次，預設做三輪 AB、BA、AB。兩種測速都以 5 秒、16 kHz、440 Hz 的正弦波當輸入，無法用來評估真實語音準確率。
- A/B 指令卸載辨識模型後，另測三句固定文字和一次選取文字改寫。熱機平均只取後兩次潤稿。確認 `degraded` 和實際輸出，避免把快速失敗當成推論加速。

### 量測完整貼上時間

建議固定 Windows 版本、硬體、模型、設定、目標編輯器與一組不含個資的真實口述樣本。以「觸發結束錄音」為起點、「目標編輯器顯示完整文字」為終點，透過同步錄影或額外計時工具記錄。若要測「最後一個語音結束」起算的時間，須同步錄音定位語音終點，兩種結果分開報告。

區分冷啟動和熱機，交錯測試 A/B 方案，保留每輪結果、樣本長度、輪次、失敗與退回原文的次數，再彙整中位數和範圍。現有 CLI 未自動量測這項時間。開發環境與實機驗收項目見[開發指南](../CONTRIBUTING.md)。
