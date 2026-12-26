# Voice Playback

Windows 11 極速本機語音轉文字與 AI 智慧潤稿桌面軟體（**SenseVoiceSmall ONNX + 純 GPU Qwen3-4B**，RTX 5060 實測端到端 **0.27～0.46 秒**）。

完整產品與技術規格請見 [docs/SPEC.md](docs/SPEC.md)。

## 一鍵啟用

直接雙擊桌面上的 **「Voice Playback」** 圖示即可無黑窗啟動並自動完成所有準備：

- 啟動時自動預熱麥克風（0ms 開錄不吃首字）、載入 `SenseVoiceSmall`（~110ms、零顯存）並在背景無黑窗啟動純 GPU `Qwen3-4B` 潤稿伺服器（~164～351ms，關閉軟體時自動釋放顯存）。
- 在任何軟體輸入框 **按住 `Right Alt` 說話、放開即自動貼上**（錄音中按 `Esc` 取消）。
- 選取任意文字後按 **`Ctrl+Shift+Space`** 可口述改寫指令（翻譯、改語氣、整理條列，實測約 163ms）。
- 執行中再次雙擊桌面圖示，會直接叫出主設定視窗（不會重複啟動）。

## 開發者指令

```powershell
uv sync --python 3.12
uv run ruff check src tests
uv run pytest -v
uv run voice-playback --benchmark-ab
```
