# 設定指南與指令參考

初次安裝請從[快速開始](../README.md)進入。本頁的 PowerShell 指令都在專案根目錄執行。

[選擇模型](#選擇模型) · [設定檔與環境變數](#設定檔與環境變數) · [欄位參考](#欄位參考) · [個人詞典](#個人詞典) · [App 情境規則](#app-情境規則) · [命令列](#命令列)

## 選擇模型

先選語音辨識（STT），再決定要不要用文字模型（LLM）。這兩個選項互相獨立。例如，可以在本機用 SenseVoice 辨識，只把文字交給外部服務潤稿。傳送哪些資料請看[隱私說明](PRIVACY.md)。

| 需求 | 語音模型（STT） | AI 潤稿 |
| --- | --- | --- |
| 不用獨立顯示卡，只要語音輸入 | SenseVoiceSmall，CPU | 關閉一般潤稿，清空改寫快捷鍵 |
| 想試不同的中英辨識模型 | faster-whisper，依硬體選 CUDA 或 CPU | 可先關閉，方便比較辨識稿 |
| 本機辨識與改寫 | SenseVoiceSmall，CPU | Qwen3-4B 搭配另備的 llama-server，或自行管理的本機服務 |
| 使用外部服務 | 本機辨識或相容的音訊 API | 相容的聊天 API，請分別確認兩個網址 |

### 純轉錄

執行 `uv run voice-playback --download sensevoice`。在「語音模型（STT）」選 SenseVoiceSmall，在「AI 潤稿（4B / Qwen4）」關閉一般潤稿。若不需要改寫，清空「一般與快捷鍵」的改寫鍵。按「儲存設定」後，用記事本測試。

以下是對應的 TOML 片段。各範例用來替換同名欄位，已有相同區段時不要重複貼上區段標頭。

```toml
[stt]
engine = "sensevoice"

[llm]
enabled = false

[hotkey]
edit_command_key = ""
```

### 改用 faster-whisper

在「語音模型（STT）」選取模型並按「下載選取模型」。下載只準備檔案，按「設為使用模型」才會切換並儲存設定。選好裝置和精度後，儲存再按「立即預熱模型」。

- 支援的預設代號為 `turbo`、`breeze-asr-25`、`medium`、`large-v3`、`small`。也可以填入相容的 CTranslate2 模型。`breeze-asr-25` 對應 `phate334/Breeze-ASR-25-int8-CT2`。
- NVIDIA GPU 可先執行 `uv run voice-playback --check-gpu`，依結果選擇支援的精度。只有裝置選 `auto` 時，CUDA 模型載入失敗才會嘗試切回 CPU。選 `cuda` 不會自動改用 CPU。
- CPU 可從 `small` 和 `int8` 開始。下例使用自動偵測裝置，有 CUDA 時優先使用 GPU。

```toml
[stt]
engine = "faster_whisper"
model_id = "small"
device = "auto"
compute_type = "int8"
beam_size = 1
```

### 本機 4B 潤稿

1. 本方案使用 NVIDIA GPU 加速。請從 [llama.cpp 官方發行頁](https://github.com/ggml-org/llama.cpp/releases)選擇適合驅動程式的 Windows x64 CUDA 版本及對應 DLL。解壓縮至同一個目錄，保留執行檔旁的相依檔案。已有可用版本可沿用。
2. 在 PowerShell 驗證執行檔能啟動。以下用專案預設位置示範，請換成實際安裝路徑。若 Windows 阻擋執行，請保留系統防護，先使用純轉錄或已可用的服務。

```powershell
& 'D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe' --version
```

3. 從系統匣結束程式。用 `uv run voice-playback --config-path` 找到設定檔，若已存在，先備份。執行 `uv run voice-playback --setup-fast` 下載 SenseVoiceSmall 和 Qwen3-4B-Instruct-2507 Q4_K_M。指令估計兩者分別約 230 MB 和 2.5 GB，另需套件、伺服器與暫存空間。
4. 打開設定檔，確認 `local_server_bin` 指向剛才驗證的執行檔。`local_model_path` 保留指令實際寫入的 GGUF 路徑。下例示範預設配置。路徑中的 `Qwen4` 是資料夾名稱，載入的模型由 GGUF 檔案決定。

```toml
[llm]
enabled = true
provider = "local"
auto_start_local_server = true
base_url = "http://127.0.0.1:18181/v1"
model = "qwen3-4b-fast"
local_server_bin = 'D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe'
local_model_path = 'D:\Local-LLM\voice-playback-models\llm\Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
local_server_port = 18181
```

5. 執行 `uv run voice-playback --show-settings`。等服務就緒後，在同一專案目錄另開 PowerShell，執行 `uv run voice-playback --check-llm`。成功時會顯示 `degraded=False`。若先前清空過改寫鍵，想使用語音改寫時須重新設定。

**執行 `--setup-fast` 會改動現有偏好。** 它開啟麥克風預熱、切換為 SenseVoice、啟用本機潤稿與自動啟動，依管理埠重設網址，寫入模型名稱、下載路徑、關閉思考模式的選項及 8 秒逾時值。它會保留 `local_server_bin` 和現有的管理埠，不會安裝或啟動伺服器。

### 自行管理的服務與雲端 API

- **Ollama、LM Studio 或自行啟動的 llama-server**。先啟動服務並載入模型，再到「AI 潤稿」選本機伺服器，取消自動啟停，填入實際的 API Base URL 與模型名稱。介面的 Ollama 預設為 `http://127.0.0.1:11434/v1` 和 `qwen3:4b`。使用其他服務時請依該服務提供的值調整。
- **雲端 STT**。在「語音模型（STT）」選「雲端 OpenAI-Compatible Audio API」，填入服務根網址、音訊模型和對應金鑰。程式會自行接上 `/audio/transcriptions`，並在結束錄音後傳送音訊。
- **雲端 LLM**。在「AI 潤稿」選「雲端 OpenAI-Compatible API」，填入服務根網址、聊天模型和對應金鑰。程式會接上 `/models` 檢查連線，用 `/chat/completions` 潤稿或改寫。確認提供者支援這些路徑與請求格式。部分服務即使支援聊天，也可能不提供模型清單。

若先前選了純轉錄，要使用一般潤稿時，請重新勾選「啟用 AI 語意校對與潤稿」。若要改寫，請確認「一般與快捷鍵」的改寫鍵有值。按「儲存設定」後，再用無敏感資訊的短句測試。

下例示範兩個 API 的欄位位置。把範例網址和模型名稱換成服務實際提供的值。若只要雲端潤稿，保留原有的本機 `[stt]` 設定。

```toml
[stt]
engine = "openai_compatible"
api_base_url = "https://speech.example.invalid/v1"
api_model = "speech-model"

[llm]
enabled = true
provider = "cloud"
base_url = "https://text.example.invalid/v1"
model = "text-model"
auto_start_local_server = false
```

## 設定檔與環境變數

日常調整用設定視窗即可。「儲存設定」會一起儲存各分頁的設定。錄音及處理期間更改辨識或潤稿設定，會在本次作業結束後套用。此時請等回到待機再測試連線。「設為使用模型」和「測試 LLM 連線」也會先儲存。若要手改，先從系統匣結束程式，用 `uv run voice-playback --config-path` 查詢路徑，將檔案存成 UTF-8（無 BOM）再重啟。第一次載入時若無檔案，程式會嘗試建立預設檔。缺少的欄位會套用預設值，儲存時會重寫整份 TOML，註解不會保留。

[.env.example](../.env.example) 是變數清單，程式不會自行讀取 `.env`。若用 PowerShell 臨時指定位置，請在同一個視窗啟動程式。桌面捷徑和登入啟動不會繼承這個視窗的臨時設定。

```powershell
$env:VOICE_PLAYBACK_MODELS_DIR = 'D:\Local-LLM\voice-playback-models'
uv run voice-playback --show-settings
```

| 變數 | 用途及優先順序 |
| --- | --- |
| `VOICE_PLAYBACK_DATA_DIR` | 設定、資料庫及日誌的資料夾，預設為 `%APPDATA%\VoicePlayback`。沒有 `APPDATA` 時改用家目錄下的 `.voice_playback`。 |
| `VOICE_PLAYBACK_CONFIG` | 單一設定檔的完整路徑，優先於資料夾下的 `config.toml`。不影響 `history.db`、`app.log`。 |
| `VOICE_PLAYBACK_MODELS_DIR` | SenseVoice 和 `--setup-fast` 的模型根目錄。未指定且 `D:\Local-LLM` 存在時使用 `D:\Local-LLM\voice-playback-models`，否則使用資料夾下的 `models`。 |
| `VP_STT_API_KEY` | 雲端辨識金鑰。非空值優先於 Windows 認證管理員。 |
| `VP_LLM_API_KEY` | 雲端 LLM 金鑰，非空值優先於 Windows 認證管理員。本機模式也會帶上這個環境變數的值，請先核對端點。 |

SenseVoice 使用模型根目錄下的 `sensevoice-small-int8`，GGUF 下載到 `llm`。變更根目錄不會移動舊檔或修改已儲存的 `local_model_path`。Whisper 另用 Hugging Face 快取，程式的快取清單固定掃描 `%USERPROFILE%\.cache\huggingface\hub`，自訂快取位置可能使清單和實際載入狀態不同。

## 欄位參考

以下依 [config.py](../src/voice_playback/config.py) 整理。標示「檔案」的項目沒有獨立的介面欄位。已有設定檔會沿用原值。例如舊版的錄音上限若為 180 秒，更新後仍為 180 秒。

### `[general]` 與 `[hotkey]`

| 欄位 | 預設值 | 說明 |
| --- | --- | --- |
| `general.language` | `"zh-TW"` | 檔案。保留欄位，目前不切換介面或辨識語言。 |
| `general.start_on_boot` | `false` | 請透過介面儲存，才會同步 Windows 啟動資料夾的腳本。 |
| `general.context_profiles_enabled` | `true` | 一般口述套用 App 情境規則。 |
| `general.play_sound_effects` | `true` | 開始、結束、取消的提示音開關。 |
| `general.sound_volume` | `0.4` | 檔案。提示音音量 0～1。 |
| `general.log_level` | `"INFO"` | 檔案。`DEBUG`、`INFO`、`WARNING` 或 `ERROR`。 |
| `hotkey.trigger_mode` | `"toggle"` | `toggle` 按兩次、`push_to_talk` 放開結束、`hybrid` 短按切換或長按說話。 |
| `hotkey.dictation_key` | `"right_alt"` | 一般口述。 |
| `hotkey.edit_command_key` | `"ctrl+shift+space"` | 選取文字後改寫。空字串停用。 |
| `hotkey.cancel_key` | `"escape"` | 可在錄音、載入、辨識、潤稿及改寫時取消。已開始貼上時無法取消。 |
| `hotkey.hybrid_hold_ms` | `350` | 檔案。混合模式的長按門檻，100～1,500 毫秒。 |

可用「錄製按鍵」或用 `+` 串接鍵名，例如 `ctrl+shift+f9`。支援左右修飾鍵、英文字母、數字和 F1～F12 等，完整清單見 [KEY_NAME_TO_VKS](../src/voice_playback/platform/win32/hotkey.py)。請避開日常打字會用到的單鍵。

### `[audio]`

| 欄位 | 預設值 | 說明 |
| --- | --- | --- |
| `device_id` | `"default"` | 可選 Windows 預設裝置或裝置名稱。檔案也接受字串形式的索引，但介面再儲存時可能改回預設裝置。 |
| `sample_rate` | `16000` | 檔案。請維持 16 kHz，Whisper 輸入預期此取樣率。 |
| `vad_enabled` | `true` | 以 Silero VAD 偵測語音、略過靜音。 |
| `vad_threshold` | `0.5` | 檔案。偵測門檻 0.05～0.95。 |
| `min_speech_ms` | `250` | 檔案。50～3,000 毫秒。即使關閉 VAD，過短錄音仍會略過。 |
| `max_record_seconds` | `600` | 「一般與快捷鍵」的「單次錄音上限」可設 5～1,800 秒。到時自動停止並辨識。 |
| `streaming_preview` | `true` | 已載入的本機模型可預覽字幕。 |
| `preview_interval_ms` | `1600` | 檔案。可設 500～5,000 毫秒。每次只取最後 5 秒，若上次預覽尚未完成就跳過。 |
| `prewarm_stream` | `true` | 待機時保持麥克風串流。 |
| `pre_roll_ms` | `180` | 檔案。0～500 毫秒，設 0 不帶入開錄前音訊。 |

### `[stt]`

| 欄位 | 預設值 | 說明 |
| --- | --- | --- |
| `engine` | `"sensevoice"` | 可選 `faster_whisper` 或 `openai_compatible`。 |
| `model_id` | `"turbo"` | 只指定 Whisper 模型，不會切換引擎。 |
| `device` | `"cuda"` | Whisper 可選 `cuda`、`auto` 或 `cpu`。SenseVoice 固定使用 CPU。 |
| `compute_type` | `"float16"` | Whisper 介面提供 `float16`、`int8_float16`、`int8`、`bfloat16`。 |
| `language` | `"zh"` | 介面另提供 `auto` 和 `en`。 |
| `beam_size` | `1` | Whisper 搜尋寬度。介面可設 1～5，設定檔接受 1～10。大於 5 時，從介面儲存可能改回 5。 |
| `opencc_mode` | `"s2tw"` | 台灣正體字轉換。`s2twp` 另轉換慣用詞，`off` 關閉轉換。 |
| `idle_unload_minutes` | `10` | 本機辨識模型閒置卸載，0～240 分鐘，0 關閉。這項設定不管理 LLM。 |
| `sensevoice_threads` | `6` | 檔案。1～32，實際使用數目還受 CPU 限制。 |
| `api_base_url` | `"https://api.openai.com/v1"` | 雲端語音 API 根網址。 |
| `api_model` | `"whisper-1"` | 雲端語音模型名稱。 |
| `initial_prompt_prefix` | `"以下是台灣繁體中文與英文夾雜的語音轉錄，請使用繁體中文與正確標點。"` | 檔案。供 Whisper 和雲端辨識使用。 |

### `[llm]`

| 欄位 | 預設值 | 說明 |
| --- | --- | --- |
| `enabled` | `true` | 控制一般潤稿。改寫鍵另由 `hotkey.edit_command_key` 控制。 |
| `provider` | `"local"` | `local` 或 `cloud`。實際傳送位置由網址決定。 |
| `base_url` | `"http://127.0.0.1:18181/v1"` | 文字模型 API 根網址。 |
| `model` | `"qwen3-4b-fast"` | 請求中的模型名稱。 |
| `disable_thinking` | `true` | 本機模式下請求關閉思考模式，實際支援取決於服務。 |
| `strength` | `"standard"` | `light` 輕度清理、`standard` 標準潤稿、`structured` 結構排版。 |
| `temperature` | `0.1` | 檔案。0～1，改寫另有取樣設定。 |
| `timeout_seconds` | `8.0` | 1～60 秒。一般潤稿依字數延長單段逾時，共用 60 秒[時間預算](SPEC.md#長錄音處理)。改寫的請求逾時至少 12 秒。 |
| `max_length_ratio` | `2.5` | 檔案。一般潤稿輸出過長時改用辨識稿，範圍 1.2～10，短句另有容許長度。 |
| `custom_system_prompt` | `""` | 一般口述的額外指示，會與符合的情境指示合併。 |
| `auto_start_local_server` | `true` | 需啟用本機潤稿，且網址須配合管理埠。自行管理服務時請關閉。 |
| `local_server_bin` | `'D:\Local-LLM\Qwen4\llama.cpp\llama-server.exe'` | 檔案。自動啟動用的執行檔。 |
| `local_model_path` | `'D:\Local-LLM\voice-playback-models\llm\Qwen3-4B-Instruct-2507-Q4_K_M.gguf'` | 檔案。`--setup-fast` 會改成實際下載位置。 |
| `local_server_port` | `18181` | 檔案。1,024～65,535。改動時一併更新 `base_url`。 |

### `[injection]` 與 `[privacy]`

| 欄位 | 預設值 | 說明 |
| --- | --- | --- |
| `injection.method` | `"clipboard_paste"` | 亦可選 `unicode_typing` 直接輸入。情境規則可覆寫。 |
| `injection.restore_clipboard` | `true` | 貼上後嘗試還原先前的純文字。 |
| `injection.restore_delay_ms` | `220` | 檔案。50～2,000 毫秒。目標程式讀取剪貼簿太慢時可試著調高。 |
| `injection.terminal_apps` | 見下方清單 | 檔案。自動選擇貼上快捷鍵時，依程式檔名比對，不區分大小寫。 |
| `privacy.history_retention_days` | `30` | 0～3,650 天。設 0 停止新增，不清除已有資料。 |
| `privacy.save_debug_audio` | `false` | 檔案。保留欄位，目前未實作將偵錯音訊寫入磁碟。 |

終端機清單的預設值如下。自訂時整份取代，清單內的程式預設使用 `Ctrl+Shift+V`。

```toml
[injection]
terminal_apps = [
    "WindowsTerminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
    "mintty.exe", "wezterm-gui.exe", "alacritty.exe"
]
```

## 個人詞典

在「個人詞典」輸入正確詞彙，多個誤聽詞用逗號隔開，按「新增／更新」。只填正確詞彙可提供模型參考。若要讓 SenseVoice 純轉錄也能修正常見誤聽，請填入誤聽詞。

「匯入 JSON」接受 UTF-8 的 JSON 陣列。同名 `term` 會更新該詞條，包含誤聽清單、正規表示式及啟用狀態。建議匯入或載入內建範例前先「匯出 JSON」備份。

```json
[
  {
    "term": "GitHub",
    "wrong_variants": ["給特哈布", "Git Hub"],
    "is_regex": false,
    "enabled": true
  },
  {
    "term": "VS Code",
    "wrong_variants": ["\\bvs\\s*code\\b"],
    "is_regex": true,
    "enabled": true
  }
]
```

`term` 必須有值。其餘欄位省略時，`wrong_variants` 為空陣列、`is_regex` 為 `false`、`enabled` 為 `true`。一般替換會先比對較長的詞，再套用正規表示式。上例會把 `Git Hub` 改成 `GitHub`，把 `vscode` 改成 `VS Code`。請避免把本來就常用的詞設為無條件替換，以免誤改其他句子。

## App 情境規則

一般口述時，程式先依序比對已啟用規則的視窗標題，全部未命中才比對程式名稱。兩欄各自就能觸發規則，不必同時符合。相同類別取第一個符合的規則。比對不分大小寫，普通文字採包含比對，`*` 和 `?` 可用於萬用字元比對。

例如，只想在特定專案的瀏覽器分頁調整語氣，可在「App 情境規則」新增「產品週報」，標題填 `*產品週報*`，程式名稱留空，強度選結構排版，貼上選自動，按「儲存情境」。若程式名稱另填 `chrome.exe`，其他 Chrome 分頁也可能套用這條規則。

- 規則可指定 `auto`、`ctrl+v`、`ctrl+shift+v` 或 `unicode`。關閉一般潤稿後，符合的貼上方式仍可生效。選取文字改寫不套用這些情境規則。
- 以逗號分隔多個條件。同名規則會更新，按「補回預設台灣情境」會寫回三個預設情境，可能覆蓋同名自訂內容。

## 命令列

指令格式為 `uv run voice-playback` 加上下列選項。一次執行一種診斷、下載或測速操作。未選擇這些操作時，程式會啟動桌面介面。

| 選項 | 用途與限制 |
| --- | --- |
| `-h`、`--help` | 顯示選項後結束。 |
| `--config-path` | 顯示本次程序使用的設定檔路徑，檔案本身可能還沒建立。 |
| `--show-settings` | 啟動並開啟設定視窗。 |
| `--no-warmup` | 略過啟動時的語音模型預熱，仍依設定處理麥克風和本機 LLM 自動啟動。 |
| `--download MODEL` | 下載單一語音模型，例如 `--download sensevoice` 或 `--download turbo`，不切換使用中的引擎。 |
| `--setup-fast` | 下載兩個模型並寫入[本機 4B 設定](#本機-4b-潤稿)。 |
| `--check-gpu` | 檢查 CUDA DLL 與 CTranslate2 裝置和精度，未偵測到 GPU 時回傳 1。 |
| `--check-llm` | 查詢模型清單並試跑例句，即使關閉一般潤稿仍會測試。須先啟動服務，結束碼見[故障排除](TROUBLESHOOTING.md)。 |
| `--llm-url URL` | 只搭配 `--check-llm` 臨時替換網址。沿用既有模型、提供者及認證方式，請確認目的地。 |
| `--benchmark MODEL` | 量測單一模型載入與兩次推論。Whisper 固定用 CUDA，SenseVoice 用 CPU。 |
| `--compute-type TYPE` | 搭配 `--benchmark` 指定 Whisper 精度，預設 `float16`。 |
| `--local-only` | 只限制 `--benchmark` 的 Whisper 模型從本機快取載入。其他操作與 SenseVoice 仍可能下載模型。 |
| `--benchmark-ab` | 交錯測試兩個辨識引擎，再另外測本機 4B。需要 CUDA、模型與伺服器，詳見[測速方法](SPEC.md#測速方法)。 |

[返回首頁](../README.md) · [隱私與備份](PRIVACY.md) · [故障排除](TROUBLESHOOTING.md)
