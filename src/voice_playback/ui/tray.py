"""Windows 系統匣（System Tray）圖示與右鍵快捷選單。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def _make_tray_icon(bg_hex: str) -> QIcon:
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(bg_hex))
    painter.drawEllipse(4, 4, size - 8, size - 8)

    # 簡潔麥克風圖示
    white = QColor("#FFFFFF")
    painter.setBrush(white)
    painter.drawRoundedRect(QRectF(25, 14, 14, 24), 7, 7)

    pen = QPen(white, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(19, 20, 26, 24), 195 * 16, 150 * 16)
    painter.drawLine(32, 44, 32, 51)
    painter.drawLine(25, 51, 39, 51)
    painter.end()

    return QIcon(pixmap)


class TrayController:
    """管理系統匣圖示狀態切換與快捷選單操作。"""

    def __init__(
        self,
        *,
        llm_enabled: bool,
        on_open_settings: Callable[[], None],
        on_toggle_llm: Callable[[bool], None],
        on_toggle_pause: Callable[[], None],
        on_unload_vram: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._icons = {
            "idle": _make_tray_icon("#475569"),
            "recording": _make_tray_icon("#EF4444"),
            "processing": _make_tray_icon("#0EA5E9"),
            "paused": _make_tray_icon("#F59E0B"),
        }

        self.tray = QSystemTrayIcon(self._icons["idle"])
        self.tray.setToolTip("Voice Playback — 即時語音轉文字（待機中）")

        menu = QMenu()
        self._open_action = QAction("開啟設定與歷史紀錄", menu)
        self._open_action.triggered.connect(on_open_settings)
        menu.addAction(self._open_action)

        menu.addSeparator()

        self._llm_action = QAction("啟用 AI 智慧潤稿", menu)
        self._llm_action.setCheckable(True)
        self._llm_action.setChecked(llm_enabled)
        self._llm_action.toggled.connect(on_toggle_llm)
        menu.addAction(self._llm_action)

        self._pause_action = QAction("暫停全域快捷鍵監聽", menu)
        self._pause_action.setCheckable(True)
        self._pause_action.setChecked(False)
        self._pause_action.triggered.connect(on_toggle_pause)
        menu.addAction(self._pause_action)

        self._unload_action = QAction("立即釋放 GPU 顯存（VRAM）", menu)
        self._unload_action.triggered.connect(on_unload_vram)
        menu.addAction(self._unload_action)

        menu.addSeparator()

        self._quit_action = QAction("結束程式", menu)
        self._quit_action.triggered.connect(on_quit)
        menu.addAction(self._quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self._on_open_settings = on_open_settings
        self._menu = menu

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_open_settings()

    def show(self) -> None:
        self.tray.show()

    def hide(self) -> None:
        self.tray.hide()

    def sync_llm_checked(self, enabled: bool) -> None:
        self._llm_action.blockSignals(True)
        self._llm_action.setChecked(enabled)
        self._llm_action.blockSignals(False)

    def sync_paused_checked(self, paused: bool) -> None:
        self._pause_action.blockSignals(True)
        self._pause_action.setChecked(paused)
        self._pause_action.blockSignals(False)

    def set_state(self, state: str, detail: str = "") -> None:
        if state == "recording":
            self.tray.setIcon(self._icons["recording"])
            self.tray.setToolTip(f"Voice Playback — 錄音中（{detail}）")
        elif state in ("loading", "transcribing", "refining", "injecting"):
            self.tray.setIcon(self._icons["processing"])
            self.tray.setToolTip(f"Voice Playback — {detail or '處理中…'}")
        elif state == "paused":
            self.tray.setIcon(self._icons["paused"])
            self.tray.setToolTip("Voice Playback — 已暫停監聽")
        else:
            self.tray.setIcon(self._icons["idle"])
            self.tray.setToolTip("Voice Playback — 即時語音轉文字（待機中）")
