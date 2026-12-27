# Voice Playback

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform Windows 11](https://img.shields.io/badge/Platform-Windows%2011-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E.svg)](LICENSE)

在 Windows 11 的輸入框按一下 **右 Alt**，說完再按一次，Voice Playback 就會把辨識結果貼到游標所在處。也可以先選取一段文字，用語音指示 AI 翻譯或改寫。

預設的 SenseVoiceSmall 在 CPU 上辨識，支援台灣繁體中文與中英混講。**只用語音輸入時，不需要獨立顯示卡或 API 金鑰。** AI 潤稿預設開啟，使用前需另外準備本機模型伺服器，或設定其他服務。

[設定與指令](docs/CONFIGURATION.md) · [隱私與備份](docs/PRIVACY.md) · [故障排除](docs/TROUBLESHOOTING.md) · [技術規格](docs/SPEC.md) · [參與開發](CONTRIBUTING.md)

## 快速開始

### 1. 安裝工具與套件

使用 Windows 11 x64 和 PowerShell。初次安裝套件、下載模型需要連網。已安裝 [Git](https://git-scm.com/install/windows) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 的人可以跳過這兩行。

```powershell
winget install --id Git.Git -e --source winget
winget install --id astral-sh.uv -e
```

重新開啟 PowerShell，在要存放專案的資料夾執行下列指令。若已有原始碼，直接在專案根目錄執行 `uv sync` 那一行即可。uv 會準備 Python 3.12 和虛擬環境。

```powershell
git clone https://github.com/WuJianDe/voice-playback.git
Set-Location .\voice-playback
uv sync --locked --python 3.12
```

### 2. 先用 CPU 試一次語音輸入

```powershell
uv run voice-playback --download sensevoice
uv run voice-playback --show-settings
```

1. 在「語音模型（STT）」確認選用 SenseVoiceSmall。第一次載入可能需要等幾秒。
2. 在「AI 潤稿（4B / Qwen4）」取消勾選「啟用 AI 語意校對與潤稿」。不需要語音改寫時，也可在「一般與快捷鍵」清空「選取文字語音改寫鍵」。按「儲存設定」。
3. 到「一般與快捷鍵」選擇麥克風，邊說話邊按「測試麥克風」。若更換裝置，記得再儲存。
4. 打開記事本，按一下右 Alt，說「今天下午三點開會」，再按一次右 Alt。等文字貼上後再切換視窗。若沒有文字，請看[故障排除](docs/TROUBLESHOOTING.md)。

關閉設定視窗後，程式會留在系統匣。要結束程式並釋放麥克風，請在系統匣圖示按右鍵選「結束程式」。

### 3. 選用本機 AI 潤稿

如果想讓 AI 移除贅詞、修正口誤，或改寫選取文字，可搭配 Qwen3-4B。已有 Ollama、LM Studio 或其他相容服務時，可跳過本機 4B 的安裝，依[設定指南](docs/CONFIGURATION.md#自行管理的服務與雲端-api)填入端點和模型名稱，重新勾選潤稿並儲存。若先前清空了改寫鍵，請一併重新設定。

使用專案的本機 4B 方案時，先準備可執行的 [llama-server.exe](https://github.com/ggml-org/llama.cpp/releases)。從系統匣結束程式，用下列指令找到設定檔。若已自訂設定，請先備份該檔。

```powershell
uv run voice-playback --config-path
```

接著下載 SenseVoiceSmall 和 Qwen3-4B 模型。**這個指令會改寫部分音訊、辨識及潤稿設定，不會安裝 `llama-server.exe`。**

```powershell
uv run voice-playback --setup-fast
```

在剛才查到的 `config.toml` 中，把 `[llm]` 下的 `local_server_bin` 改成實際執行檔路徑。這個欄位只能在設定檔修改。

再次執行 `uv run voice-playback --show-settings`。若要使用語音改寫，確認「一般與快捷鍵」已設定改寫鍵。等伺服器就緒後，在專案目錄另開 PowerShell，執行 `uv run voice-playback --check-llm`。看到 `degraded=False` 代表範例潤稿成功。完整步驟見[本機 4B 設定](docs/CONFIGURATION.md#本機-4b-潤稿)。

### 4. 建立桌面捷徑（選用）

在專案目錄執行下列指令，會建立或更新桌面上的「Voice Playback」捷徑。

```powershell
.\scripts\create_desktop_shortcut.ps1
```

捷徑透過 [VoicePlayback.vbs](VoicePlayback.vbs) 啟動並顯示設定視窗。若只想常駐系統匣，可在專案目錄執行 `uv run voice-playback`，或在「一般與快捷鍵」勾選登入 Windows 時自動啟動並儲存。搬移專案後請重新建立捷徑及儲存登入啟動設定。

## 日常操作

| 想做的事 | 預設操作 |
| --- | --- |
| 口述輸入 | 右 Alt 按一下開始，再按一次結束。錄音、載入、辨識或潤稿中都可按 `Esc` 取消。 |
| 改成按住說話 | 「一般與快捷鍵」可選按住說話、按一下切換或混合模式，兩組快捷鍵共用觸發模式。 |
| 語音改寫 | 選取文字後按 `Ctrl+Shift+Space`，說「翻成自然的英文」，再按一次。改寫失敗會保留原文。 |
| 修正常見誤聽 | 在「個人詞典」新增正確詞彙與誤聽寫法。SenseVoice 會在辨識後套用替換，Whisper 還能接收詞彙提示。 |
| 依軟體調整語氣與貼上方式 | 在「App 情境規則」設定視窗標題或程式名稱。一般口述會優先比對標題。 |
| 找回上一段文字 | 有保留歷史時，在「歷史紀錄」搜尋並複製原始辨識或最終文字。 |

## 長錄音

在「一般與快捷鍵」調整「單次錄音上限」，範圍為 5～1,800 秒。新設定預設錄 10 分鐘，到上限會自動停止並開始辨識。舊設定會沿用原值。錄音途中改模型、端點或金鑰，會從下次錄音生效。

停止後，懸浮窗會顯示分段進度，例如「潤稿中（3/12）」。貼上前可按預設的 `Esc` 或設定視窗的「取消處理」。已送出的請求可能要等回應或逾時才會結束。

**若辨識缺段，或貼上前切換到別的視窗，程式會停止自動貼上。** 到「歷史紀錄」查看最近一次未貼上的文字，核對缺段標記後按「複製暫存文字」。即使保留天數設為 0，也能在結束程式、清除暫存或下一次暫存覆蓋前取回。詳細規則見[長錄音處理](docs/SPEC.md#長錄音處理)。

## 資料會留在哪裡

- 本機辨識可選 SenseVoice 或 faster-whisper。若改用雲端辨識，音訊與辨識提示會送到指定服務。文字潤稿與改寫另有自己的端點。**即使關閉一般潤稿，觸發語音改寫仍可能送出選取文字與指令。**
- 預設會預熱麥克風，在記憶體中保留最近約 180 毫秒的音訊。暫停快捷鍵不會關閉預熱。剪貼簿還原只適用於部分純文字情況，圖片或格式可能遺失。
- 預設資料夾為 `%APPDATA%\VoicePlayback`，歷史保留 30 天。設為 `0` 只會停止新增，舊資料請到「歷史紀錄」另行清空。詞典、情境規則也在 `history.db` 中。詳見[隱私與資料管理](docs/PRIVACY.md)。

## 效能與開發

在 Windows 11、RTX 5060 Laptop 8 GB 的既有紀錄中，5 秒測試音訊的 SenseVoice 辨識約 110 毫秒，faster-whisper turbo 約 235 毫秒。Qwen3-4B 熱機潤稿另需約 164～351 毫秒。這些是分項參考值。懸浮窗的耗時只加總辨識和模型請求，未涵蓋從停止錄音到文字出現的全部時間。

[技術規格與測速方法](docs/SPEC.md) · [開發與測試流程](CONTRIBUTING.md) · [版本紀錄](CHANGELOG.md) · [MIT 授權](LICENSE)

本專案的操作方式參考 [Handy](https://github.com/cjpais/Handy) 與 Typeless。
