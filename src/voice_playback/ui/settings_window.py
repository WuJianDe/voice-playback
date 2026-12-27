"""主設定、情境規則、模型管理、個人詞典、歷史紀錄與使用統計視窗（PySide6）。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from voice_playback.audio.recorder import list_input_devices, probe_input_device
from voice_playback.config import AppConfig
from voice_playback.core.controller import PipelineController
from voice_playback.core.profiles import AppProfile
from voice_playback.platform.win32.autostart import is_autostart_enabled
from voice_playback.platform.win32.hotkey import parse_hotkey
from voice_playback.secrets import (
    get_llm_api_key,
    get_stt_api_key,
    mask_secret,
)
from voice_playback.stt.model_manager import list_model_statuses
from voice_playback.ui.widgets.hotkey_recorder import HotkeyRecorderWidget

SAMPLE_TW_DICTIONARY: list[tuple[str, list[str]]] = [
    ("本機", ["本季"]),
    ("轉譯", ["轉移"]),
    ("Antigravity", ["抗重力", "反重力"]),
    ("PySide6", ["派賽德", "拍塞德"]),
    ("RTX 5060", ["五零六零", "5060"]),
    ("Qwen4", ["千問四", "千問4"]),
    ("faster-whisper", ["法斯特威斯帕"]),
    ("Breeze-ASR", ["微風ASR"]),
    ("Cloudways", ["克勞威斯"]),
    ("Obsidian", ["黑曜石"]),
]


def _make_stat_card(title: str) -> tuple[QFrame, QLabel]:
    card = QFrame()
    card.setFrameShape(QFrame.Shape.StyledPanel)
    card.setStyleSheet(
        "QFrame { background: #F8FAFC; border: 1px solid #CBD5E1; "
        "border-radius: 8px; padding: 10px; }"
    )
    box = QVBoxLayout(card)
    title_lbl = QLabel(title)
    title_lbl.setStyleSheet("color: #475569; font-size: 12px; border: none;")
    val_lbl = QLabel("0")
    val_font = QFont("Microsoft JhengHei UI", 16)
    val_font.setBold(True)
    val_lbl.setFont(val_font)
    val_lbl.setStyleSheet("color: #0F172A; border: none;")
    box.addWidget(title_lbl)
    box.addWidget(val_lbl)
    return card, val_lbl


class SettingsWindow(QMainWindow):
    """分頁式設定、模型管理、情境規則、個人詞典、歷史紀錄與統計儀表板視窗。"""

    def __init__(self, controller: PipelineController) -> None:
        super().__init__()
        self.controller = controller
        self.setWindowTitle("Voice Playback — 即時語音轉文字與 AI 潤稿")
        self.resize(940, 720)

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(8)

        root_layout.addWidget(self._build_quick_bar())

        self._tabs = QTabWidget()
        root_layout.addWidget(self._tabs, 1)
        self.setCentralWidget(root)

        self._build_general_tab()
        self._build_stt_tab()
        self._build_llm_tab()
        self._build_profiles_tab()
        self._build_dictionary_tab()
        self._build_history_tab()
        self._build_stats_tab()

        self._load_config_into_ui(controller.config)
        self.refresh_model_table()
        self.refresh_profiles()
        self.refresh_dictionary()
        self.refresh_history()
        self.refresh_stats()

        controller.state_changed.connect(self._on_controller_state)
        controller.model_status_changed.connect(self._on_model_status)
        controller.llm_status_changed.connect(self._on_llm_status)
        controller.model_task_finished.connect(self._on_model_task_finished)
        controller.history_updated.connect(self.refresh_history)
        controller.recovery_available.connect(self._show_recovery)
        controller.history_updated.connect(self.refresh_stats)
        controller.config_changed.connect(self._load_config_into_ui)

    def _build_quick_bar(self) -> QFrame:
        bar = QFrame()
        bar.setStyleSheet(
            "QFrame { background: #0F172A; border-radius: 8px; padding: 8px 12px; }"
            "QLabel { color: #F8FAFC; border: none; }"
            "QCheckBox { color: #E2E8F0; border: none; }"
        )
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 4, 8, 4)

        self._quick_status_lbl = QLabel("🟢 已啟用 — 按住 right_alt 說話，放開自動貼上")
        status_font = QFont("Microsoft JhengHei UI", 10)
        status_font.setBold(True)
        self._quick_status_lbl.setFont(status_font)
        row.addWidget(self._quick_status_lbl, 1)

        self._quick_llm_check = QCheckBox("AI 潤稿")
        self._quick_llm_check.toggled.connect(self._on_quick_llm_toggled)
        row.addWidget(self._quick_llm_check)

        qwen4_bat = Path(r"D:\Local-LLM\Qwen4\start.bat")
        if qwen4_bat.exists():
            self._quick_qwen_btn = QPushButton("啟動 Qwen4")
            self._quick_qwen_btn.clicked.connect(lambda: self._launch_local_qwen4(qwen4_bat))
            row.addWidget(self._quick_qwen_btn)

        self._quick_pause_btn = QPushButton("暫停監聽")
        self._quick_pause_btn.clicked.connect(self._on_quick_pause)
        row.addWidget(self._quick_pause_btn)
        return bar

    def _idle_hint_text(self) -> str:
        key = self.controller.config.hotkey.dictation_key
        mode = self.controller.config.hotkey.trigger_mode
        if mode == "toggle":
            return f"🟢 已啟用 — 按一下 {key} 開始錄音，再按一下結束並貼上"
        if mode == "hybrid":
            return f"🟢 已啟用 — 短按 {key} 切換錄音，或長按說話放開貼上"
        return f"🟢 已啟用 — 按住 {key} 說話，放開自動貼上"

    def _on_controller_state(self, state: str, detail: str) -> None:
        self._quick_pause_btn.setEnabled(state != "injecting")
        if state == "paused":
            self._quick_status_lbl.setText("⏸️ 已暫停全域快捷鍵監聽（點右側按鈕恢復）")
            self._quick_pause_btn.setText("恢復監聽")
        elif state == "recording":
            mode = self.controller.config.hotkey.trigger_mode
            key = self.controller.config.hotkey.dictation_key
            stop_hint = f"再按 {key} 結束" if mode == "toggle" else "放開結束"
            cancel = self.controller.config.hotkey.cancel_key
            self._quick_status_lbl.setText(f"🔴 錄音中（{detail}）… {stop_hint}，按 {cancel} 取消")
            self._quick_pause_btn.setText("暫停監聽")
        elif state in ("loading", "transcribing", "refining", "injecting"):
            self._quick_status_lbl.setText(f"🔵 {detail or '處理中…'}")
            self._quick_pause_btn.setText("取消處理" if state != "injecting" else "貼上中")
        else:
            self._quick_status_lbl.setText(self._idle_hint_text())
            self._quick_pause_btn.setText("暫停監聽")

    def _on_quick_llm_toggled(self, checked: bool) -> None:
        if checked != self.controller.preferences.llm.enabled:
            self.controller.toggle_llm_enabled(checked)

    def _on_quick_pause(self) -> None:
        if self.controller.current_state in ("loading", "transcribing", "refining"):
            self.controller.cancel_recording()
        else:
            self.controller.toggle_pause()

    def _launch_local_qwen4(self, bat_path: Path) -> None:
        ok, _ = self.controller.test_llm_connection()
        if ok:
            QMessageBox.information(
                self, "Qwen4 已在執行", "本機 Qwen4 伺服器已在 127.0.0.1:8080 運行中。"
            )
            return
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", str(bat_path)],
                cwd=str(bat_path.parent),
            )
            QMessageBox.information(
                self,
                "正在啟動 Qwen4",
                "已啟動本機 Qwen4 伺服器視窗，約 15～20 秒載入完成後即可自動用於潤稿。",
            )
        except Exception as exc:
            QMessageBox.warning(self, "啟動失敗", str(exc))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        event.ignore()
        self.hide()

    # ------------------------------------------------------------------
    # Tab 1: 一般與快捷鍵
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hk_group = QGroupBox("快捷鍵與觸發方式")
        hk_form = QFormLayout(hk_group)

        self._trigger_mode_combo = QComboBox()
        self._trigger_mode_combo.addItem("按住說話（Push-to-Talk，放開即辨識）", "push_to_talk")
        self._trigger_mode_combo.addItem("按一下切換（Toggle，再按結束）", "toggle")
        self._trigger_mode_combo.addItem("混合智慧（長按按住說／短按切換）", "hybrid")
        hk_form.addRow("觸發模式：", self._trigger_mode_combo)

        self._dictation_key_widget = HotkeyRecorderWidget(
            on_record_start=self.controller.pause_hotkeys,
            on_record_end=self.controller.resume_hotkeys,
        )
        hk_form.addRow("語音輸入快捷鍵：", self._dictation_key_widget)

        self._edit_key_widget = HotkeyRecorderWidget(
            on_record_start=self.controller.pause_hotkeys,
            on_record_end=self.controller.resume_hotkeys,
        )
        hk_form.addRow("選取文字語音改寫鍵：", self._edit_key_widget)

        self._cancel_key_edit = QLineEdit()
        hk_form.addRow("取消錄音或處理鍵：", self._cancel_key_edit)
        layout.addWidget(hk_group)

        audio_group = QGroupBox("音訊、即時預覽與系統行為")
        audio_form = QFormLayout(audio_group)

        dev_row = QHBoxLayout()
        self._device_combo = QComboBox()
        self._test_mic_btn = QPushButton("測試麥克風")
        self._test_mic_btn.clicked.connect(self._on_test_microphone)
        self._refresh_devices_btn = QPushButton("重新掃描")
        self._refresh_devices_btn.clicked.connect(
            lambda: self._populate_audio_devices(refresh=True)
        )
        dev_row.addWidget(self._device_combo, 1)
        dev_row.addWidget(self._test_mic_btn)
        dev_row.addWidget(self._refresh_devices_btn)
        audio_form.addRow("麥克風裝置：", dev_row)

        self._vad_check = QCheckBox("啟用 Silero VAD 自動裁切靜音與過濾誤觸")
        audio_form.addRow("", self._vad_check)

        self._prewarm_check = QCheckBox("預熱常駐麥克風緩衝（按鍵 0ms 開錄，絕不吃掉開頭第一字）")
        audio_form.addRow("", self._prewarm_check)

        self._preview_check = QCheckBox("啟用懸浮窗即時分段字幕預覽（錄音中顯示即時文字草稿）")
        audio_form.addRow("", self._preview_check)

        self._context_profiles_check = QCheckBox(
            "啟用 App 情境感知（依目前視窗自動調整語氣與貼上方式）"
        )
        audio_form.addRow("", self._context_profiles_check)

        self._sound_check = QCheckBox("播放開始／結束／取消輕量提示音")
        audio_form.addRow("", self._sound_check)

        self._autostart_check = QCheckBox("登入 Windows 時自動無黑窗背景啟動")
        audio_form.addRow("", self._autostart_check)

        self._inject_method_combo = QComboBox()
        self._inject_method_combo.addItem(
            "剪貼簿自動貼上（推薦，支援終端機自動 Ctrl+Shift+V）",
            "clipboard_paste",
        )
        self._inject_method_combo.addItem("Unicode 直接模擬打字（不經過剪貼簿）", "unicode_typing")
        audio_form.addRow("預設文字注入方式：", self._inject_method_combo)

        self._restore_clip_check = QCheckBox("貼上完成後自動還原原本的剪貼簿文字")
        audio_form.addRow("", self._restore_clip_check)

        self._record_limit_spin = QSpinBox()
        self._record_limit_spin.setRange(5, 1800)
        self._record_limit_spin.setSuffix(" 秒")
        audio_form.addRow("單次錄音上限：", self._record_limit_spin)

        self._retention_spin = QSpinBox()
        self._retention_spin.setRange(0, 3650)
        self._retention_spin.setSuffix(" 天（0 = 零留存不記錄歷史）")
        audio_form.addRow("歷史保留天數：", self._retention_spin)
        layout.addWidget(audio_group)

        save_row = QHBoxLayout()
        save_row.addStretch()
        btn = QPushButton("儲存設定")
        btn.clicked.connect(self._save_all_settings)
        save_row.addWidget(btn)
        layout.addLayout(save_row)
        layout.addStretch()

        self._populate_audio_devices()
        self._tabs.addTab(tab, "一般與快捷鍵")

    def _populate_audio_devices(self, *, refresh: bool = False) -> None:
        current = self._device_combo.currentData() or self.controller.config.audio.device_id
        self._device_combo.clear()
        self._device_combo.addItem("跟隨 Windows 預設麥克風", "default")
        try:
            for dev in list_input_devices(refresh=refresh):
                suffix = "（系統預設）" if dev.is_default else ""
                self._device_combo.addItem(f"{dev.name}{suffix}", dev.name)
        except Exception:
            pass
        idx = self._device_combo.findData(current)
        if idx >= 0:
            self._device_combo.setCurrentIndex(idx)

    def _on_test_microphone(self) -> None:
        dev_id = str(self._device_combo.currentData() or "default")
        self._test_mic_btn.setEnabled(False)
        self._test_mic_btn.setText("測試中…")
        try:
            ok, msg = probe_input_device(dev_id, duration_sec=0.6)
            if ok:
                QMessageBox.information(self, "麥克風測試通過", f"✅ {msg}")
            else:
                QMessageBox.warning(self, "麥克風異常", f"⚠️ {msg}")
        finally:
            self._test_mic_btn.setEnabled(True)
            self._test_mic_btn.setText("測試麥克風")

    # ------------------------------------------------------------------
    # Tab 2: 語音模型（STT）與本機快取管理
    # ------------------------------------------------------------------
    def _build_stt_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        stt_group = QGroupBox("語音辨識引擎設定")
        self._stt_form = QFormLayout(stt_group)
        form = self._stt_form

        self._stt_engine_combo = QComboBox()
        self._stt_engine_combo.addItem(
            "SenseVoiceSmall ONNX（實測 ~110ms，零 GPU 顯存）",
            "sensevoice",
        )
        self._stt_engine_combo.addItem(
            "本機 faster-whisper（GPU 高準，turbo 實測 ~235ms）",
            "faster_whisper",
        )
        self._stt_engine_combo.addItem("雲端 OpenAI-Compatible Audio API", "openai_compatible")
        self._stt_engine_combo.currentIndexChanged.connect(self._update_stt_field_visibility)
        form.addRow("辨識引擎：", self._stt_engine_combo)

        self._sensevoice_info_lbl = QLabel(
            "⭐ 目前生效：SenseVoiceSmall INT8（ONNX CPU，零 VRAM；"
            "切回 faster-whisper 才需選 Whisper 模型）"
        )
        self._sensevoice_info_lbl.setStyleSheet("color: #0369A1; font-weight: bold;")
        form.addRow("生效模型：", self._sensevoice_info_lbl)

        self._stt_model_combo = QComboBox()
        self._stt_model_combo.setEditable(True)
        for label, val in (
            ("turbo（Whisper large-v3-turbo，GPU 實測 ~235ms）", "turbo"),
            ("breeze-asr-25（聯發科台灣口音＋中英混講）", "breeze-asr-25"),
            ("medium（輕量快速，實測 ~259ms）", "medium"),
            ("large-v3（完整高精度，實測 ~256ms）", "large-v3"),
            ("small（極輕量省顯存）", "small"),
        ):
            self._stt_model_combo.addItem(label, val)
        form.addRow("Whisper 模型：", self._stt_model_combo)

        self._whisper_hw_widget = QWidget()
        row_hw = QHBoxLayout(self._whisper_hw_widget)
        row_hw.setContentsMargins(0, 0, 0, 0)
        self._stt_device_combo = QComboBox()
        self._stt_device_combo.addItem("CUDA GPU", "cuda")
        self._stt_device_combo.addItem("自動偵測", "auto")
        self._stt_device_combo.addItem("CPU", "cpu")
        self._stt_compute_combo = QComboBox()
        self._stt_compute_combo.addItems(["float16", "int8_float16", "int8", "bfloat16"])
        self._stt_beam_spin = QSpinBox()
        self._stt_beam_spin.setRange(1, 5)
        self._stt_beam_spin.setPrefix("Beam=")
        row_hw.addWidget(self._stt_device_combo)
        row_hw.addWidget(self._stt_compute_combo)
        row_hw.addWidget(self._stt_beam_spin)
        form.addRow("裝置／精度／搜尋：", self._whisper_hw_widget)

        row_lang = QHBoxLayout()
        self._stt_lang_combo = QComboBox()
        self._stt_lang_combo.addItem("繁體中文／中英夾雜（zh）", "zh")
        self._stt_lang_combo.addItem("自動偵測（auto）", "auto")
        self._stt_lang_combo.addItem("英文（en）", "en")
        self._opencc_combo = QComboBox()
        self._opencc_combo.addItem("OpenCC: s2tw（推薦）", "s2tw")
        self._opencc_combo.addItem("OpenCC: s2twp", "s2twp")
        self._opencc_combo.addItem("OpenCC: 關閉", "off")
        self._idle_unload_spin = QSpinBox()
        self._idle_unload_spin.setRange(0, 240)
        self._idle_unload_spin.setSuffix(" 分鐘自動釋放顯存")
        row_lang.addWidget(self._stt_lang_combo)
        row_lang.addWidget(self._opencc_combo)
        row_lang.addWidget(self._idle_unload_spin)
        form.addRow("語言與顯存：", row_lang)

        self._stt_api_widget = QWidget()
        stt_api_row = QHBoxLayout(self._stt_api_widget)
        stt_api_row.setContentsMargins(0, 0, 0, 0)
        self._stt_api_url_edit = QLineEdit()
        self._stt_api_model_edit = QLineEdit()
        stt_api_row.addWidget(self._stt_api_url_edit, 2)
        stt_api_row.addWidget(self._stt_api_model_edit, 1)
        form.addRow("雲端 STT URL／模型：", self._stt_api_widget)

        self._stt_key_widget = QWidget()
        stt_key_row = QHBoxLayout(self._stt_key_widget)
        stt_key_row.setContentsMargins(0, 0, 0, 0)
        self._stt_api_key_edit = QLineEdit()
        self._stt_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._stt_api_key_edit.setPlaceholderText("雲端 STT API Key（留空維持不變）")
        self._stt_key_status = QLabel()
        stt_key_row.addWidget(self._stt_api_key_edit, 1)
        stt_key_row.addWidget(self._stt_key_status)
        form.addRow("雲端 STT Key：", self._stt_key_widget)
        layout.addWidget(stt_group)

        # 本機模型快取與實機測速表
        mgr_group = QGroupBox("本機模型管理與 RTX 5060 測速")
        mgr_box = QVBoxLayout(mgr_group)
        self._model_table = QTableWidget(0, 4)
        self._model_table.setHorizontalHeaderLabels(["模型代號", "說明", "快取狀態", "占用空間"])
        hdr = self._model_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._model_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._model_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        mgr_box.addWidget(self._model_table, 1)

        mgr_btns = QHBoxLayout()
        use_btn = QPushButton("設為使用模型")
        use_btn.clicked.connect(self._on_use_selected_model)
        dl_btn = QPushButton("下載選取模型")
        dl_btn.clicked.connect(self._on_download_selected_model)
        bench_btn = QPushButton("GPU 實測推論速度")
        bench_btn.clicked.connect(self._on_benchmark_selected_model)
        refresh_m_btn = QPushButton("重新掃描快取")
        refresh_m_btn.clicked.connect(self.refresh_model_table)
        mgr_btns.addWidget(use_btn)
        mgr_btns.addWidget(dl_btn)
        mgr_btns.addWidget(bench_btn)
        mgr_btns.addStretch()
        mgr_btns.addWidget(refresh_m_btn)
        mgr_box.addLayout(mgr_btns)
        layout.addWidget(mgr_group, 1)

        status_row = QHBoxLayout()
        self._model_status_label = QLabel("模型狀態：未載入")
        warmup_btn = QPushButton("立即預熱模型")
        warmup_btn.clicked.connect(self.controller.warmup_stt_async)
        unload_btn = QPushButton("釋放 GPU 顯存")
        unload_btn.clicked.connect(self.controller.unload_stt_model)
        save_btn = QPushButton("儲存設定")
        save_btn.clicked.connect(self._save_all_settings)
        status_row.addWidget(self._model_status_label, 1)
        status_row.addWidget(warmup_btn)
        status_row.addWidget(unload_btn)
        status_row.addWidget(save_btn)
        layout.addLayout(status_row)

        self._tabs.addTab(tab, "語音模型（STT）")

    def _update_stt_field_visibility(self) -> None:
        engine = str(self._stt_engine_combo.currentData() or "sensevoice")
        self._stt_form.setRowVisible(self._sensevoice_info_lbl, engine == "sensevoice")
        self._stt_form.setRowVisible(self._stt_model_combo, engine == "faster_whisper")
        self._stt_form.setRowVisible(self._whisper_hw_widget, engine == "faster_whisper")
        self._stt_form.setRowVisible(self._stt_api_widget, engine == "openai_compatible")
        self._stt_form.setRowVisible(self._stt_key_widget, engine == "openai_compatible")

    def refresh_model_table(self) -> None:
        cfg_stt = self.controller.preferences.stt
        active_alias = (
            "sensevoice"
            if cfg_stt.engine == "sensevoice"
            else (cfg_stt.model_id.lower() if cfg_stt.engine == "faster_whisper" else "")
        )
        statuses = list_model_statuses()
        self._model_table.setRowCount(len(statuses))
        for idx, st in enumerate(statuses):
            is_active = st.preset.alias.lower() == active_alias
            item_id = QTableWidgetItem(st.preset.alias)
            item_id.setData(Qt.ItemDataRole.UserRole, st.preset.alias)
            item_desc = QTableWidgetItem(st.preset.display_name)
            if is_active:
                status_text = "⭐ 使用中（已下載）" if st.downloaded else "⭐ 使用中（待下載）"
            else:
                status_text = "✅ 已下載" if st.downloaded else "未下載"
            item_status = QTableWidgetItem(status_text)
            size_txt = f"{st.size_mb:.0f} MB" if st.size_mb > 0 else "—"
            item_size = QTableWidgetItem(size_txt)

            row_items = (item_id, item_desc, item_status, item_size)
            for col_idx, item in enumerate(row_items):
                if is_active:
                    item.setBackground(QColor("#E0F2FE"))
                    bold = item.font()
                    bold.setBold(True)
                    item.setFont(bold)
                self._model_table.setItem(idx, col_idx, item)

    def _selected_model_alias(self) -> str:
        row = self._model_table.currentRow()
        if row < 0:
            return ""
        item = self._model_table.item(row, 0)
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def _on_use_selected_model(self) -> None:
        alias = self._selected_model_alias()
        if not alias:
            return
        if alias == "sensevoice":
            eng_idx = self._stt_engine_combo.findData("sensevoice")
            if eng_idx >= 0:
                self._stt_engine_combo.setCurrentIndex(eng_idx)
        else:
            eng_idx = self._stt_engine_combo.findData("faster_whisper")
            if eng_idx >= 0:
                self._stt_engine_combo.setCurrentIndex(eng_idx)
            idx = self._stt_model_combo.findData(alias)
            if idx >= 0:
                self._stt_model_combo.setCurrentIndex(idx)
            else:
                self._stt_model_combo.setCurrentText(alias)
        if not self._save_all_settings(show_notice=False):
            return
        self.refresh_model_table()
        if self.controller.current_state in ("idle", "paused"):
            self._model_status_label.setText(f"已切換為模型：{alias}")
        else:
            self._model_status_label.setText(f"下次錄音使用模型：{alias}")

    def _on_download_selected_model(self) -> None:
        alias = self._selected_model_alias()
        if alias:
            self.controller.download_model_async(alias)

    def _on_benchmark_selected_model(self) -> None:
        alias = self._selected_model_alias()
        if alias:
            self.controller.benchmark_model_async(alias)

    def _on_model_task_finished(self, ok: bool, message: str) -> None:
        self.refresh_model_table()
        if ok:
            QMessageBox.information(self, "模型任務完成", message)
        else:
            QMessageBox.warning(self, "模型任務失敗", message)

    # ------------------------------------------------------------------
    # Tab 3: AI 潤稿（Qwen4 / 雲端）
    # ------------------------------------------------------------------
    def _build_llm_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("快速套用預設："))
        btn_fast4b = QPushButton("極速純 GPU 4B（自動啟停 :18181，推薦）")
        btn_fast4b.clicked.connect(self._preset_fast_4b)
        btn_qwen4 = QPushButton("本機 Qwen4 35B (:8080)")
        btn_qwen4.clicked.connect(self._preset_local_qwen4)
        btn_ollama = QPushButton("本機 Ollama (:11434)")
        btn_ollama.clicked.connect(self._preset_local_ollama)
        btn_gemini = QPushButton("雲端 Gemini")
        btn_gemini.clicked.connect(self._preset_cloud_gemini)
        preset_row.addWidget(btn_fast4b)
        preset_row.addWidget(btn_qwen4)
        preset_row.addWidget(btn_ollama)
        preset_row.addWidget(btn_gemini)
        preset_row.addStretch()
        layout.addLayout(preset_row)

        llm_group = QGroupBox("AI 智慧潤稿設定")
        form = QFormLayout(llm_group)

        self._llm_enabled_check = QCheckBox(
            "啟用 AI 語意校對與潤稿（自動修同音字、去贅詞、處理改口）"
        )
        form.addRow("", self._llm_enabled_check)

        self._llm_autostart_check = QCheckBox(
            "隨 Voice Playback 自動無黑窗啟停純 GPU 4B 潤稿伺服器（:18181）"
        )
        form.addRow("", self._llm_autostart_check)

        self._llm_provider_combo = QComboBox()
        self._llm_provider_combo.addItem("本機伺服器（llama-server / Ollama / LM Studio）", "local")
        self._llm_provider_combo.addItem("雲端 OpenAI-Compatible API", "cloud")
        form.addRow("運行位置：", self._llm_provider_combo)

        self._llm_base_url_edit = QLineEdit()
        form.addRow("API Base URL：", self._llm_base_url_edit)

        self._llm_model_edit = QLineEdit()
        form.addRow("模型名稱：", self._llm_model_edit)

        self._llm_disable_think_check = QCheckBox(
            "強制關閉思考模式（enable_thinking=false，壓低 Qwen 延遲）"
        )
        form.addRow("", self._llm_disable_think_check)

        self._llm_strength_combo = QComboBox()
        self._llm_strength_combo.addItem("輕度清理（僅修同音字、標點與口頭禪）", "light")
        self._llm_strength_combo.addItem("標準潤稿（去贅詞、修錯字、處理句中改口）", "standard")
        self._llm_strength_combo.addItem("結構排版（多要點自動轉條列清單）", "structured")
        form.addRow("預設潤稿強度：", self._llm_strength_combo)

        self._llm_timeout_spin = QDoubleSpinBox()
        self._llm_timeout_spin.setRange(1.0, 60.0)
        self._llm_timeout_spin.setSingleStep(0.5)
        self._llm_timeout_spin.setSuffix(" 秒（超時自動降級輸出原文）")
        form.addRow("請求超時：", self._llm_timeout_spin)

        llm_key_row = QHBoxLayout()
        self._llm_api_key_edit = QLineEdit()
        self._llm_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._llm_api_key_edit.setPlaceholderText("雲端模式才需要（儲存至 Windows 認證管理員）")
        self._llm_key_status = QLabel()
        llm_key_row.addWidget(self._llm_api_key_edit, 1)
        llm_key_row.addWidget(self._llm_key_status)
        form.addRow("API Key：", llm_key_row)

        self._llm_custom_prompt_edit = QPlainTextEdit()
        self._llm_custom_prompt_edit.setMaximumHeight(80)
        self._llm_custom_prompt_edit.setPlaceholderText("選填：全域額外風格偏好")
        form.addRow("額外指示：", self._llm_custom_prompt_edit)
        layout.addWidget(llm_group)

        action_row = QHBoxLayout()
        self._llm_health_label = QLabel("")
        test_btn = QPushButton("測試 LLM 連線")
        test_btn.clicked.connect(self._on_test_llm)
        save_btn = QPushButton("儲存設定")
        save_btn.clicked.connect(self._save_all_settings)
        action_row.addWidget(self._llm_health_label, 1)
        action_row.addWidget(test_btn)
        action_row.addWidget(save_btn)
        layout.addLayout(action_row)
        layout.addStretch()

        self._tabs.addTab(tab, "AI 潤稿（4B / Qwen4）")

    def _preset_fast_4b(self) -> None:
        self._llm_provider_combo.setCurrentIndex(0)
        self._llm_base_url_edit.setText("http://127.0.0.1:18181/v1")
        self._llm_model_edit.setText("qwen3-4b-fast")
        self._llm_disable_think_check.setChecked(True)
        self._llm_autostart_check.setChecked(True)
        self._llm_timeout_spin.setValue(8.0)

    def _preset_local_qwen4(self) -> None:
        self._llm_provider_combo.setCurrentIndex(0)
        self._llm_base_url_edit.setText("http://127.0.0.1:8080/v1")
        self._llm_model_edit.setText("qwen4")
        self._llm_disable_think_check.setChecked(True)
        self._llm_autostart_check.setChecked(False)
        self._llm_timeout_spin.setValue(15.0)

    def _preset_local_ollama(self) -> None:
        self._llm_provider_combo.setCurrentIndex(0)
        self._llm_base_url_edit.setText("http://127.0.0.1:11434/v1")
        self._llm_model_edit.setText("qwen3:4b")
        self._llm_disable_think_check.setChecked(True)
        self._llm_timeout_spin.setValue(6.0)

    def _preset_cloud_gemini(self) -> None:
        self._llm_provider_combo.setCurrentIndex(1)
        self._llm_base_url_edit.setText("https://generativelanguage.googleapis.com/v1beta/openai/")
        self._llm_model_edit.setText("gemini-2.5-flash-lite")
        self._llm_disable_think_check.setChecked(False)
        self._llm_timeout_spin.setValue(6.0)

    def _on_test_llm(self) -> None:
        if not self._save_all_settings(show_notice=False):
            return
        ok, msg = self.controller.test_llm_connection()
        self._llm_health_label.setText(f"{'✅' if ok else '⚠️'} {msg}")

    # ------------------------------------------------------------------
    # Tab 4: App 情境規則（Phase 2）
    # ------------------------------------------------------------------
    def _build_profiles_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        form_group = QGroupBox("新增或更新情境規則（同名即覆蓋）")
        form = QFormLayout(form_group)

        row1 = QHBoxLayout()
        self._prof_name_edit = QLineEdit()
        self._prof_name_edit.setPlaceholderText("例如：正式書信與文件")
        self._prof_strength_combo = QComboBox()
        self._prof_strength_combo.addItem("輕度清理 (light)", "light")
        self._prof_strength_combo.addItem("標準潤稿 (standard)", "standard")
        self._prof_strength_combo.addItem("結構排版 (structured)", "structured")
        self._prof_paste_combo = QComboBox()
        self._prof_paste_combo.addItem("貼上：自動 (auto)", "auto")
        self._prof_paste_combo.addItem("貼上：Ctrl+V", "ctrl+v")
        self._prof_paste_combo.addItem("貼上：Ctrl+Shift+V", "ctrl+shift+v")
        self._prof_paste_combo.addItem("貼上：Unicode 直接輸入", "unicode")
        row1.addWidget(self._prof_name_edit, 2)
        row1.addWidget(self._prof_strength_combo, 1)
        row1.addWidget(self._prof_paste_combo, 1)
        form.addRow("名稱／強度／貼上：", row1)

        row2 = QHBoxLayout()
        self._prof_proc_edit = QLineEdit()
        self._prof_proc_edit.setPlaceholderText("進程名稱，逗號分隔（如 Code.exe, LINE.exe）")
        self._prof_title_edit = QLineEdit()
        self._prof_title_edit.setPlaceholderText("視窗標題關鍵字（如 *Gmail*, *Notion*）")
        row2.addWidget(self._prof_proc_edit, 1)
        row2.addWidget(self._prof_title_edit, 1)
        form.addRow("進程／標題比對：", row2)

        row3 = QHBoxLayout()
        self._prof_prompt_edit = QLineEdit()
        self._prof_prompt_edit.setPlaceholderText(
            "此情境的專屬潤稿提示詞（例如：保持輕鬆口語、句尾免句號）"
        )
        add_btn = QPushButton("儲存情境")
        add_btn.clicked.connect(self._on_save_profile)
        row3.addWidget(self._prof_prompt_edit, 1)
        row3.addWidget(add_btn)
        form.addRow("情境風格指示：", row3)
        layout.addWidget(form_group)

        self._profiles_table = QTableWidget(0, 5)
        self._profiles_table.setHorizontalHeaderLabels(
            ["情境名稱", "進程規則", "標題規則", "強度／貼上", "風格指示"]
        )
        phdr = self._profiles_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._profiles_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._profiles_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._profiles_table.cellClicked.connect(self._on_profile_row_clicked)
        layout.addWidget(self._profiles_table, 1)

        btn_row = QHBoxLayout()
        seed_btn = QPushButton("補回預設台灣情境")
        seed_btn.clicked.connect(self._on_seed_profiles)
        del_btn = QPushButton("刪除選取情境")
        del_btn.clicked.connect(self._on_delete_profile)
        btn_row.addWidget(seed_btn)
        btn_row.addStretch()
        btn_row.addWidget(del_btn)
        layout.addLayout(btn_row)

        self._tabs.addTab(tab, "App 情境規則")

    def refresh_profiles(self) -> None:
        profiles = self.controller.database.list_app_profiles()
        self._profiles_table.setRowCount(len(profiles))
        for idx, prof in enumerate(profiles):
            name_item = QTableWidgetItem(prof.name)
            name_item.setData(Qt.ItemDataRole.UserRole, prof)
            self._profiles_table.setItem(idx, 0, name_item)
            self._profiles_table.setItem(idx, 1, QTableWidgetItem(", ".join(prof.process_patterns)))
            self._profiles_table.setItem(idx, 2, QTableWidgetItem(", ".join(prof.title_patterns)))
            self._profiles_table.setItem(
                idx, 3, QTableWidgetItem(f"{prof.llm_strength} / {prof.paste_shortcut}")
            )
            self._profiles_table.setItem(idx, 4, QTableWidgetItem(prof.custom_prompt))

    def _on_profile_row_clicked(self, row: int, _col: int) -> None:
        item = self._profiles_table.item(row, 0)
        if item is None:
            return
        prof = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(prof, AppProfile):
            return
        self._prof_name_edit.setText(prof.name)
        self._prof_proc_edit.setText(", ".join(prof.process_patterns))
        self._prof_title_edit.setText(", ".join(prof.title_patterns))
        self._prof_prompt_edit.setText(prof.custom_prompt)
        s_idx = self._prof_strength_combo.findData(prof.llm_strength)
        if s_idx >= 0:
            self._prof_strength_combo.setCurrentIndex(s_idx)
        p_idx = self._prof_paste_combo.findData(prof.paste_shortcut)
        if p_idx >= 0:
            self._prof_paste_combo.setCurrentIndex(p_idx)

    def _on_save_profile(self) -> None:
        name = self._prof_name_edit.text().strip()
        if not name:
            return
        procs = [
            x.strip()
            for x in self._prof_proc_edit.text().replace("，", ",").split(",")
            if x.strip()
        ]
        titles = [
            x.strip()
            for x in self._prof_title_edit.text().replace("，", ",").split(",")
            if x.strip()
        ]
        profile = AppProfile(
            name=name,
            process_patterns=procs,
            title_patterns=titles,
            llm_strength=self._prof_strength_combo.currentData(),
            custom_prompt=self._prof_prompt_edit.text().strip(),
            paste_shortcut=self._prof_paste_combo.currentData(),
            enabled=True,
        )
        self.controller.database.upsert_app_profile(profile)
        self.refresh_profiles()

    def _on_seed_profiles(self) -> None:
        from voice_playback.core.profiles import DEFAULT_APP_PROFILES

        for prof in DEFAULT_APP_PROFILES:
            self.controller.database.upsert_app_profile(prof)
        self.refresh_profiles()

    def _on_delete_profile(self) -> None:
        row = self._profiles_table.currentRow()
        if row < 0:
            return
        item = self._profiles_table.item(row, 0)
        prof = item.data(Qt.ItemDataRole.UserRole) if item else None
        if isinstance(prof, AppProfile) and prof.id is not None:
            self.controller.database.delete_app_profile(prof.id)
            self.refresh_profiles()

    # ------------------------------------------------------------------
    # Tab 5: 個人詞典
    # ------------------------------------------------------------------
    def _build_dictionary_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        add_row = QHBoxLayout()
        self._dict_term_edit = QLineEdit()
        self._dict_term_edit.setPlaceholderText("正確詞彙（例如：本機、Antigravity）")
        self._dict_wrong_edit = QLineEdit()
        self._dict_wrong_edit.setPlaceholderText("常見誤聽詞，逗號分隔（選填，例如：本季, 本記）")
        self._dict_regex_check = QCheckBox("正則")
        add_btn = QPushButton("新增／更新")
        add_btn.clicked.connect(self._on_add_dict_entry)
        add_row.addWidget(self._dict_term_edit, 2)
        add_row.addWidget(self._dict_wrong_edit, 3)
        add_row.addWidget(self._dict_regex_check)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        self._dict_table = QTableWidget(0, 4)
        self._dict_table.setHorizontalHeaderLabels(["正確詞彙", "常見誤聽替換", "正則", "啟用"])
        dhdr = self._dict_table.horizontalHeader()
        dhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._dict_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._dict_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self._dict_table, 1)

        btn_row = QHBoxLayout()
        sample_btn = QPushButton("載入台灣開發範例詞典")
        sample_btn.clicked.connect(self._on_load_sample_dict)
        import_btn = QPushButton("匯入 JSON")
        import_btn.clicked.connect(self._on_import_dict)
        export_btn = QPushButton("匯出 JSON")
        export_btn.clicked.connect(self._on_export_dict)
        del_btn = QPushButton("刪除選取")
        del_btn.clicked.connect(self._on_delete_dict_entry)
        btn_row.addWidget(sample_btn)
        btn_row.addWidget(import_btn)
        btn_row.addWidget(export_btn)
        btn_row.addStretch()
        btn_row.addWidget(del_btn)
        layout.addLayout(btn_row)

        self._tabs.addTab(tab, "個人詞典")

    def refresh_dictionary(self) -> None:
        entries = self.controller.database.list_dictionary_entries()
        self._dict_table.setRowCount(len(entries))
        for row_idx, entry in enumerate(entries):
            term_item = QTableWidgetItem(entry.term)
            term_item.setData(Qt.ItemDataRole.UserRole, entry.id)
            self._dict_table.setItem(row_idx, 0, term_item)
            self._dict_table.setItem(row_idx, 1, QTableWidgetItem(", ".join(entry.wrong_variants)))
            self._dict_table.setItem(row_idx, 2, QTableWidgetItem("是" if entry.is_regex else "否"))
            self._dict_table.setItem(
                row_idx, 3, QTableWidgetItem("啟用" if entry.enabled else "停用")
            )

    def _on_add_dict_entry(self) -> None:
        term = self._dict_term_edit.text().strip()
        if not term:
            return
        raw_variants = self._dict_wrong_edit.text().replace("，", ",")
        variants = [v.strip() for v in raw_variants.split(",") if v.strip()]
        self.controller.database.upsert_dictionary_entry(
            term,
            variants,
            is_regex=self._dict_regex_check.isChecked(),
            enabled=True,
        )
        self._dict_term_edit.clear()
        self._dict_wrong_edit.clear()
        self._dict_regex_check.setChecked(False)
        self.refresh_dictionary()

    def _on_delete_dict_entry(self) -> None:
        row = self._dict_table.currentRow()
        if row < 0:
            return
        item = self._dict_table.item(row, 0)
        if item is not None:
            entry_id = item.data(Qt.ItemDataRole.UserRole)
            if entry_id is not None:
                self.controller.database.delete_dictionary_entry(int(entry_id))
                self.refresh_dictionary()

    def _on_load_sample_dict(self) -> None:
        for term, variants in SAMPLE_TW_DICTIONARY:
            self.controller.database.upsert_dictionary_entry(term, variants)
        self.refresh_dictionary()

    def _on_import_dict(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "匯入詞典 JSON", "", "JSON (*.json)")
        if not path_str:
            return
        try:
            raw = Path(path_str).read_text(encoding="utf-8")
            count = self.controller.database.import_dictionary_json(raw)
            self.refresh_dictionary()
            QMessageBox.information(self, "匯入完成", f"已匯入 {count} 筆詞典項目。")
        except Exception as exc:
            QMessageBox.warning(self, "匯入失敗", str(exc))

    def _on_export_dict(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "匯出詞典 JSON", "dictionary.json", "JSON (*.json)"
        )
        if not path_str:
            return
        Path(path_str).write_text(
            self.controller.database.export_dictionary_json(), encoding="utf-8"
        )
        QMessageBox.information(self, "匯出完成", f"已匯出至 {path_str}")

    # ------------------------------------------------------------------
    # Tab 6: 歷史紀錄
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        search_row = QHBoxLayout()
        self._recovery_box = QGroupBox("最近一次未貼上文字（僅暫存於記憶體）")
        recovery = QVBoxLayout(self._recovery_box)
        self._recovery_reason = QLabel()
        self._recovery_reason.setTextFormat(Qt.TextFormat.PlainText)
        self._recovery_text = QPlainTextEdit()
        self._recovery_text.setReadOnly(True)
        self._recovery_text.setMaximumHeight(100)
        recovery.addWidget(self._recovery_reason)
        recovery.addWidget(self._recovery_text)
        actions = QHBoxLayout()
        copy_btn = QPushButton("複製暫存文字")
        copy_btn.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self._recovery_text.toPlainText())
        )
        discard_btn = QPushButton("清除暫存")
        discard_btn.clicked.connect(self._discard_recovery)
        actions.addWidget(copy_btn)
        actions.addWidget(discard_btn)
        recovery.addLayout(actions)
        self._recovery_box.hide()
        layout.addWidget(self._recovery_box)
        self._history_search_edit = QLineEdit()
        self._history_search_edit.setPlaceholderText("搜尋歷史文字或軟體名稱…")
        self._history_search_edit.textChanged.connect(self.refresh_history)
        refresh_btn = QPushButton("重新整理")
        refresh_btn.clicked.connect(self.refresh_history)
        search_row.addWidget(self._history_search_edit, 1)
        search_row.addWidget(refresh_btn)
        layout.addLayout(search_row)

        self._history_table = QTableWidget(0, 6)
        self._history_table.setHorizontalHeaderLabels(
            ["時間 (UTC)", "軟體", "情境", "耗時 (STT/LLM)", "最終輸出", "原始辨識"]
        )
        hhdr = self._history_table.horizontalHeader()
        for col in (0, 1, 2, 3):
            hhdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hhdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hhdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self._history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self._history_table, 1)

        btn_row = QHBoxLayout()
        copy_final_btn = QPushButton("複製最終文字")
        copy_final_btn.clicked.connect(lambda: self._copy_selected_history(4))
        copy_raw_btn = QPushButton("複製原始辨識")
        copy_raw_btn.clicked.connect(lambda: self._copy_selected_history(5))
        del_btn = QPushButton("刪除選取")
        del_btn.clicked.connect(self._delete_selected_history)
        clear_btn = QPushButton("清空全部紀錄")
        clear_btn.clicked.connect(self._clear_all_history)
        btn_row.addWidget(copy_final_btn)
        btn_row.addWidget(copy_raw_btn)
        btn_row.addStretch()
        btn_row.addWidget(del_btn)
        btn_row.addWidget(clear_btn)
        layout.addLayout(btn_row)

        self._tabs.addTab(tab, "歷史紀錄")

    def _show_recovery(self, reason: str, text: str) -> None:
        self._recovery_reason.setText(reason)
        self._recovery_text.setPlainText(text)
        self._recovery_box.show()

    def _discard_recovery(self) -> None:
        self._recovery_box.hide()
        self._recovery_reason.clear()
        self._recovery_text.clear()

    def refresh_history(self) -> None:
        records = self.controller.database.list_transcriptions(
            query=self._history_search_edit.text(),
            limit=150,
        )
        self._history_table.setRowCount(len(records))
        for row_idx, rec in enumerate(records):
            time_item = QTableWidgetItem(rec.created_at.replace("T", " "))
            time_item.setData(Qt.ItemDataRole.UserRole, rec.id)
            self._history_table.setItem(row_idx, 0, time_item)
            self._history_table.setItem(row_idx, 1, QTableWidgetItem(rec.target_app))
            self._history_table.setItem(row_idx, 2, QTableWidgetItem(rec.profile_name))
            latency_text = f"{rec.stt_latency_ms}ms / {rec.llm_latency_ms}ms"
            self._history_table.setItem(row_idx, 3, QTableWidgetItem(latency_text))
            self._history_table.setItem(row_idx, 4, QTableWidgetItem(rec.final_text))
            self._history_table.setItem(row_idx, 5, QTableWidgetItem(rec.raw_text))

    def _copy_selected_history(self, col: int) -> None:
        row = self._history_table.currentRow()
        if row < 0:
            return
        item = self._history_table.item(row, col)
        if item and item.text():
            QGuiApplication.clipboard().setText(item.text())

    def _delete_selected_history(self) -> None:
        row = self._history_table.currentRow()
        if row < 0:
            return
        item = self._history_table.item(row, 0)
        if item is not None:
            rec_id = item.data(Qt.ItemDataRole.UserRole)
            if rec_id is not None:
                self.controller.database.delete_transcription(int(rec_id))
                self.refresh_history()
                self.refresh_stats()

    def _clear_all_history(self) -> None:
        ans = QMessageBox.question(self, "確認清空", "確定要刪除所有轉錄歷史紀錄嗎？")
        if ans == QMessageBox.StandardButton.Yes:
            self.controller.database.clear_transcriptions()
            self._discard_recovery()
            self.refresh_history()
            self.refresh_stats()

    # ------------------------------------------------------------------
    # Tab 7: 使用統計儀表板（Phase 3）
    # ------------------------------------------------------------------
    def _build_stats_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        grid = QGridLayout()
        c1, self._stat_count_lbl = _make_stat_card("累計語音輸入次數")
        c2, self._stat_chars_lbl = _make_stat_card("累計輸出總字數")
        c3, self._stat_saved_lbl = _make_stat_card("預估節省打字時間")
        c4, self._stat_audio_lbl = _make_stat_card("累計口述時長")
        c5, self._stat_stt_lbl = _make_stat_card("平均語音辨識延遲 (STT)")
        c6, self._stat_llm_lbl = _make_stat_card("平均 AI 潤稿延遲 (LLM)")

        grid.addWidget(c1, 0, 0)
        grid.addWidget(c2, 0, 1)
        grid.addWidget(c3, 0, 2)
        grid.addWidget(c4, 1, 0)
        grid.addWidget(c5, 1, 1)
        grid.addWidget(c6, 1, 2)
        layout.addLayout(grid)

        apps_group = QGroupBox("最常使用目標軟體（Top 5）")
        apps_box = QVBoxLayout(apps_group)
        self._top_apps_table = QTableWidget(0, 2)
        self._top_apps_table.setHorizontalHeaderLabels(["軟體進程", "使用次數"])
        ahdr = self._top_apps_table.horizontalHeader()
        ahdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ahdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._top_apps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apps_box.addWidget(self._top_apps_table)
        layout.addWidget(apps_group, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        refresh_btn = QPushButton("重新整理統計")
        refresh_btn.clicked.connect(self.refresh_stats)
        btn_row.addWidget(refresh_btn)
        layout.addLayout(btn_row)

        self._tabs.addTab(tab, "使用統計")

    def refresh_stats(self) -> None:
        st = self.controller.database.get_usage_stats()
        self._stat_count_lbl.setText(f"{st.total_count:,} 次")
        self._stat_chars_lbl.setText(f"{st.total_chars:,} 字")
        self._stat_saved_lbl.setText(f"{st.estimated_saved_minutes:.1f} 分鐘")
        self._stat_audio_lbl.setText(f"{st.total_audio_ms / 1000.0:.1f} 秒")
        self._stat_stt_lbl.setText(f"{st.avg_stt_ms} ms")
        self._stat_llm_lbl.setText(f"{st.avg_llm_ms} ms")

        self._top_apps_table.setRowCount(len(st.top_apps))
        for idx, (app_name, cnt) in enumerate(st.top_apps):
            self._top_apps_table.setItem(idx, 0, QTableWidgetItem(app_name))
            self._top_apps_table.setItem(idx, 1, QTableWidgetItem(f"{cnt} 次"))

    # ------------------------------------------------------------------
    # Config sync
    # ------------------------------------------------------------------
    def _on_model_status(self, status: str) -> None:
        self._model_status_label.setText(f"模型狀態：{status}")

    def _on_llm_status(self, status: str) -> None:
        self._llm_health_label.setText(status)

    def _load_config_into_ui(self, cfg: AppConfig) -> None:
        self._quick_llm_check.blockSignals(True)
        self._quick_llm_check.setChecked(cfg.llm.enabled)
        self._quick_llm_check.blockSignals(False)
        if self.controller.current_state == "idle":
            self._quick_status_lbl.setText(self._idle_hint_text())

        idx = self._trigger_mode_combo.findData(cfg.hotkey.trigger_mode)
        if idx >= 0:
            self._trigger_mode_combo.setCurrentIndex(idx)
        self._dictation_key_widget.setText(cfg.hotkey.dictation_key)
        self._edit_key_widget.setText(cfg.hotkey.edit_command_key)
        self._cancel_key_edit.setText(cfg.hotkey.cancel_key)

        dev_idx = self._device_combo.findData(cfg.audio.device_id)
        if dev_idx >= 0:
            self._device_combo.setCurrentIndex(dev_idx)
        self._vad_check.setChecked(cfg.audio.vad_enabled)
        self._prewarm_check.setChecked(cfg.audio.prewarm_stream)
        self._preview_check.setChecked(cfg.audio.streaming_preview)
        self._context_profiles_check.setChecked(cfg.general.context_profiles_enabled)
        self._sound_check.setChecked(cfg.general.play_sound_effects)
        self._autostart_check.setChecked(cfg.general.start_on_boot or is_autostart_enabled())

        inj_idx = self._inject_method_combo.findData(cfg.injection.method)
        if inj_idx >= 0:
            self._inject_method_combo.setCurrentIndex(inj_idx)
        self._restore_clip_check.setChecked(cfg.injection.restore_clipboard)
        self._record_limit_spin.setValue(cfg.audio.max_record_seconds)
        self._retention_spin.setValue(cfg.privacy.history_retention_days)

        eng_idx = self._stt_engine_combo.findData(cfg.stt.engine)
        if eng_idx >= 0:
            self._stt_engine_combo.setCurrentIndex(eng_idx)
        model_idx = self._stt_model_combo.findData(cfg.stt.model_id)
        if model_idx >= 0:
            self._stt_model_combo.setCurrentIndex(model_idx)
        else:
            self._stt_model_combo.setCurrentText(cfg.stt.model_id)

        dev_stt_idx = self._stt_device_combo.findData(cfg.stt.device)
        if dev_stt_idx >= 0:
            self._stt_device_combo.setCurrentIndex(dev_stt_idx)
        self._stt_compute_combo.setCurrentText(cfg.stt.compute_type)
        self._stt_beam_spin.setValue(cfg.stt.beam_size)
        lang_idx = self._stt_lang_combo.findData(cfg.stt.language)
        if lang_idx >= 0:
            self._stt_lang_combo.setCurrentIndex(lang_idx)
        occ_idx = self._opencc_combo.findData(cfg.stt.opencc_mode)
        if occ_idx >= 0:
            self._opencc_combo.setCurrentIndex(occ_idx)
        self._idle_unload_spin.setValue(cfg.stt.idle_unload_minutes)
        self._stt_api_url_edit.setText(cfg.stt.api_base_url)
        self._stt_api_model_edit.setText(cfg.stt.api_model)
        self._stt_key_status.setText(mask_secret(get_stt_api_key()))
        self._update_stt_field_visibility()
        self.refresh_model_table()

        self._llm_enabled_check.setChecked(cfg.llm.enabled)
        self._llm_autostart_check.setChecked(cfg.llm.auto_start_local_server)
        prov_idx = self._llm_provider_combo.findData(cfg.llm.provider)
        if prov_idx >= 0:
            self._llm_provider_combo.setCurrentIndex(prov_idx)
        self._llm_base_url_edit.setText(cfg.llm.base_url)
        self._llm_model_edit.setText(cfg.llm.model)
        self._llm_disable_think_check.setChecked(cfg.llm.disable_thinking)
        str_idx = self._llm_strength_combo.findData(cfg.llm.strength)
        if str_idx >= 0:
            self._llm_strength_combo.setCurrentIndex(str_idx)
        self._llm_timeout_spin.setValue(cfg.llm.timeout_seconds)
        self._llm_custom_prompt_edit.setPlainText(cfg.llm.custom_system_prompt)
        self._llm_key_status.setText(mask_secret(get_llm_api_key()))

    def _save_all_settings(self, *, show_notice: bool = True) -> bool:
        dictation_key = self._dictation_key_widget.text()
        edit_key = self._edit_key_widget.text()
        cancel_key = self._cancel_key_edit.text().strip() or "escape"
        try:
            parse_hotkey(dictation_key)
            parse_hotkey(cancel_key)
            if edit_key:
                parse_hotkey(edit_key)
        except ValueError as exc:
            QMessageBox.warning(self, "快捷鍵格式錯誤", str(exc))
            return False

        model_val = self._stt_model_combo.currentData()
        if not model_val or self._stt_model_combo.currentText() != self._stt_model_combo.itemText(
            self._stt_model_combo.currentIndex()
        ):
            model_val = self._stt_model_combo.currentText().strip()

        cfg = self.controller.preferences.model_copy(deep=True)
        cfg.hotkey.trigger_mode = self._trigger_mode_combo.currentData()
        cfg.hotkey.dictation_key = dictation_key
        cfg.hotkey.edit_command_key = edit_key
        cfg.hotkey.cancel_key = cancel_key

        cfg.audio.device_id = str(self._device_combo.currentData() or "default")
        cfg.audio.vad_enabled = self._vad_check.isChecked()
        cfg.audio.prewarm_stream = self._prewarm_check.isChecked()
        cfg.audio.streaming_preview = self._preview_check.isChecked()
        cfg.general.context_profiles_enabled = self._context_profiles_check.isChecked()
        cfg.general.play_sound_effects = self._sound_check.isChecked()
        cfg.general.start_on_boot = self._autostart_check.isChecked()

        cfg.injection.method = self._inject_method_combo.currentData()
        cfg.injection.restore_clipboard = self._restore_clip_check.isChecked()
        cfg.audio.max_record_seconds = self._record_limit_spin.value()
        cfg.privacy.history_retention_days = self._retention_spin.value()

        cfg.stt.engine = self._stt_engine_combo.currentData()
        cfg.stt.model_id = str(model_val or "turbo")
        cfg.stt.device = self._stt_device_combo.currentData()
        cfg.stt.compute_type = self._stt_compute_combo.currentText().strip() or "float16"
        cfg.stt.beam_size = self._stt_beam_spin.value()
        cfg.stt.language = self._stt_lang_combo.currentData()
        cfg.stt.opencc_mode = self._opencc_combo.currentData()
        cfg.stt.idle_unload_minutes = self._idle_unload_spin.value()
        cfg.stt.api_base_url = self._stt_api_url_edit.text().strip()
        cfg.stt.api_model = self._stt_api_model_edit.text().strip()

        cfg.llm.enabled = self._llm_enabled_check.isChecked()
        cfg.llm.auto_start_local_server = self._llm_autostart_check.isChecked()
        cfg.llm.provider = self._llm_provider_combo.currentData()
        cfg.llm.base_url = self._llm_base_url_edit.text().strip()
        cfg.llm.model = self._llm_model_edit.text().strip()
        cfg.llm.disable_thinking = self._llm_disable_think_check.isChecked()
        cfg.llm.strength = self._llm_strength_combo.currentData()
        cfg.llm.timeout_seconds = self._llm_timeout_spin.value()
        cfg.llm.custom_system_prompt = self._llm_custom_prompt_edit.toPlainText().strip()

        try:
            self.controller.apply_config(
                cfg,
                stt_key=self._stt_api_key_edit.text().strip(),
                llm_key=self._llm_api_key_edit.text().strip(),
            )
        except (RuntimeError, OSError) as exc:
            QMessageBox.warning(self, "儲存失敗", str(exc))
            return False
        self._llm_api_key_edit.clear()
        self._stt_api_key_edit.clear()
        self._llm_key_status.setText(mask_secret(get_llm_api_key()))
        self._stt_key_status.setText(mask_secret(get_stt_api_key()))
        if show_notice:
            msg = "設定已儲存並立即套用。"
            if self.controller.current_state not in ("idle", "paused"):
                msg = "設定已儲存，這次錄音處理結束後套用。"
            QMessageBox.information(self, "已儲存", msg)
        return True
