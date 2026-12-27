# 參與 Voice Playback 開發

安裝與日常操作請看 [README](README.md)。以下指令在 Windows 11 x64 的 PowerShell 中執行，工作目錄為專案根目錄。

## 建立開發環境

專案使用 Python 3.12，依賴與開發工具由 `uv` 管理。若尚未安裝，執行 `winget install --id astral-sh.uv -e` 後重新開啟 PowerShell。

```powershell
uv sync --locked --python 3.12
uv run --locked voice-playback --help
```

第一行依照 [uv.lock](uv.lock) 建立或同步 `.venv`，包含 Ruff 與 pytest。第二行只列出 CLI 選項。開發時不必先跑 `--setup-fast`，這項指令會下載模型並改寫目前的設定。

如果刻意修改 [pyproject.toml](pyproject.toml) 的套件版本或依賴，執行 `uv lock`，檢查鎖檔差異後再同步環境。一般修改沿用現有鎖檔。

## 從哪裡讀程式

下列路徑都位於 [src/voice_playback/](src/voice_playback/)。

| 想修改的功能 | 建議先看 |
| --- | --- |
| CLI、啟動與單一執行個體 | `main.py` 的 `cli()` 與 `_run_gui()` |
| 口述與語音改寫 | `core/controller.py` 的 `PipelineController`，兩條流程在 `_process_audio()` 分流 |
| 收音、語音辨識與潤稿 | `audio/`、`stt/`、`llm/`，本機伺服器由 `llm/local_server.py` 管理 |
| 快捷鍵、貼上與桌面介面 | `platform/win32/`、`ui/` |
| 設定、憑證、歷史紀錄與詞典 | `config.py`、`secrets.py`、`storage/database.py`、`core/dictionary.py` |

狀態轉換與測速方法見[技術規格](docs/SPEC.md)。如果修改預覽或背景工作，請一併檢查取消錄音、切換設定和結束程式時的行為。

## 驗證變更

```powershell
uv lock --check
uv run --locked ruff check src tests
uv run --locked pytest -q
git diff --check
git status -sb
```

測試集中在 [tests/](tests/)。修正問題時，先加入能重現問題的測試，再確認原有測試仍通過。檔案、SQLite 與開機啟動腳本可使用 pytest 的 `tmp_path`，模型 API 可用 `httpx.MockTransport` 模擬成功、逾時與異常回應。範例見[資料庫測試](tests/test_database.py)及[語音改寫測試](tests/test_speak_to_edit.py)。

長錄音可單獨執行 `uv run --locked pytest -q tests/test_long_recording.py tests/test_long_pipeline.py tests/test_long_refinement.py tests/test_long_ui.py`。這組測試用模擬音訊、HTTP 回應、記憶體資料庫與無畫面 Qt，涵蓋分段、重試、取消、設定生效時機、零留存取回與送鍵前的視窗檢查。

### Windows 實機驗收建議

單元測試無法確認實際收音、跨程式貼上及 GPU 推論。依變更範圍勾選相關項目。先確認測試用的辨識引擎與潤稿端點，再用無敏感資訊的範例文字測試。若已開啟其他版本，再次啟動可能只會喚醒原視窗。

- [ ] 用 `uv run --locked voice-playback --show-settings` 開啟設定。再次啟動時，確認只有一個系統匣圖示。
- [ ] 在記事本測試開始、停止及 `Esc` 取消。取消後不應貼上文字。拔除並重接麥克風後，確認能重新選取裝置並收音。
- [ ] 在一般輸入框與終端機分別測試貼上。先放一段純文字到剪貼簿，啟用還原後確認原文字能取回。
- [ ] 測試一般口述與選取文字改寫。模擬潤稿端點無法連線時，前者應保留辨識結果並套用詞典，後者應保留原文。
- [ ] 若改動模型或 GPU 支援，記錄裝置、引擎、模型、精度與冷熱機結果。若改動長錄音，另測有停頓和連續口述，檢查是否漏字或重複。
- [ ] 將上限暫設為 5 秒，確認自動停止，測後還原。長文辨識或潤稿途中按 `Esc`，確認沒有貼上或新增歷史，下一次能正常錄音。
- [ ] 在兩個不同的記事本視窗間切換，確認不會貼到第二個視窗，並在「歷史紀錄」取回暫存。用非敏感文字分別測試剪貼簿和 Unicode 輸入。
- [ ] 從系統匣選「結束程式」，確認釋放麥克風、停止自行啟動的模型伺服器，並保留原本由使用者啟動的服務。

## 提交與 PR

- 每個提交只處理一個完整變更。提交標題採 `type(scope): English summary`，內文分 `[EN]` 和 `[ZH]` 說明內容與原因。有對應議題時在末尾加上 `Refs: #編號`。
- PR 標題採 Conventional Commits，說明用繁體中文列出改動、重現步驟、驗證結果與未測項目。回報問題時移除金鑰、錄音、個人文字與可識別資訊。
- 操作有變動就更新 [README](README.md) 和[疑難排解](docs/TROUBLESHOOTING.md)。調整設定或環境變數時同步[設定指南](docs/CONFIGURATION.md)與 [.env.example](.env.example)。資料傳輸、儲存或清除流程改變時更新[隱私說明](docs/PRIVACY.md)。
- 提交前檢查 `git diff` 與新增檔案，僅加入這次修改的路徑。確認沒有夾帶本機設定、資料庫或測試音訊。

## 發行前檢查建議

1. 對齊 `pyproject.toml` 的 `project.version` 與 [\_\_init\_\_.py](src/voice_playback/__init__.py) 的 `__version__`，以 `uv lock` 更新鎖檔，將本次發行內容和日期寫入 [CHANGELOG](CHANGELOG.md)。
2. 在乾淨的 Windows 環境依 README 安裝，重跑上述驗證與實機檢查。核對新安裝的預設值，也確認升級後能沿用舊設定。
3. 驗證桌面捷徑與登入自動啟動。現有 wheel 僅指定 `src/voice_playback` 套件，桌面捷徑另用到原始碼目錄中的 [VoicePlayback.vbs](VoicePlayback.vbs)、[捷徑腳本](scripts/create_desktop_shortcut.ps1) 和[圖示](assets/voice_playback.ico)。交付前確認使用者能按文件完成啟動。
