"""無焦點透明懸浮膠囊狀態窗（Floating Overlay HUD）。

錄音時繪製即時音量波形與即時分段字幕預覽，辨識與潤稿時顯示脈衝進度，絕不搶奪焦點。
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
from collections import deque

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
SW_SHOWNOACTIVATE = 4


class FloatingOverlay(QWidget):
    """螢幕底部中央的極簡懸浮狀態條（支援即時字幕預覽展開）。"""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._mode = "hidden"  # hidden | recording | processing | done | info | warning | error
        self._label = ""
        self._badge = ""
        self._preview_text = ""
        self._levels: deque[float] = deque([0.08] * 18, maxlen=18)
        self._record_started = 0.0
        self._phase = 0.0
        self._win32_styled = False

        self.resize(310, 52)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # ~30 FPS
        self._anim_timer.timeout.connect(self._tick)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide_overlay)

    def _apply_win32_no_activate(self) -> None:
        if sys.platform != "win32" or self._win32_styled:
            return
        try:
            from ctypes import wintypes

            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = wintypes.LONG
            user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
            user32.SetWindowLongW.restype = wintypes.LONG
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            self._win32_styled = True
        except Exception:
            pass

    def _position_bottom_center(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 48
        self.move(x, y)

    def _show_no_activate(self) -> None:
        self._apply_win32_no_activate()
        self._position_bottom_center()
        if not self.isVisible():
            self.show()
            if sys.platform == "win32":
                try:
                    ctypes.windll.user32.ShowWindow(int(self.winId()), SW_SHOWNOACTIVATE)
                except Exception:
                    pass
        self.update()

    def show_state(self, state: str, detail: str = "") -> None:
        self._hide_timer.stop()
        if state == "recording":
            self._mode = "recording"
            self._badge = detail or "錄音中"
            self._label = ""
            self._preview_text = ""
            self._record_started = time.monotonic()
            self._levels = deque([0.08] * 18, maxlen=18)
            self.resize(310, 52)
            self._anim_timer.start()
            self._show_no_activate()
        elif state in ("loading", "transcribing", "refining", "injecting"):
            self._mode = "processing"
            self._label = detail or "處理中…"
            self._badge = ""
            self._preview_text = ""
            self.resize(300, 50)
            self._anim_timer.start()
            self._show_no_activate()
        elif state in ("idle", "paused"):
            if self._mode in ("recording", "processing"):
                self.hide_overlay()

    def set_preview_text(self, text: str) -> None:
        """更新錄音期間的即時分段字幕預覽。"""
        if self._mode != "recording":
            return
        cleaned = text.replace("\n", " ").strip()
        if len(cleaned) > 34:
            cleaned = "…" + cleaned[-33:]
        if cleaned == self._preview_text:
            return
        self._preview_text = cleaned
        if cleaned:
            self.resize(430, 82)
        else:
            self.resize(310, 52)
        self._position_bottom_center()
        self.update()

    def show_toast(self, kind: str, message: str) -> None:
        self._anim_timer.stop()
        self._mode = kind
        self._label = message
        self._badge = ""
        self._preview_text = ""
        width = max(270, min(540, 120 + len(message) * 12))
        self.resize(width, 48)
        self._show_no_activate()
        duration_ms = 1700 if kind in ("done", "info") else 3800
        self._hide_timer.start(duration_ms)

    def push_level(self, level: float) -> None:
        if self._mode != "recording":
            return
        clamped = max(0.06, min(1.0, level))
        self._levels.append(clamped)

    def hide_overlay(self) -> None:
        self._anim_timer.stop()
        self._hide_timer.stop()
        self._mode = "hidden"
        self._preview_text = ""
        self.hide()

    def _tick(self) -> None:
        self._phase += 0.22
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        radius = 22.0 if self.height() > 60 else rect.height() / 2.0

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        painter.fillPath(path, QColor(20, 23, 30, 238))

        border_colors = {
            "recording": QColor(239, 68, 68, 215),
            "processing": QColor(56, 189, 248, 205),
            "done": QColor(34, 197, 94, 210),
            "info": QColor(148, 163, 184, 170),
            "warning": QColor(245, 158, 11, 225),
            "error": QColor(239, 68, 68, 230),
        }
        border_color = border_colors.get(self._mode, QColor(100, 116, 139, 160))
        painter.setPen(QPen(border_color, 1.5))
        painter.drawPath(path)

        font = QFont("Microsoft JhengHei UI", 9)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        if self._mode == "recording":
            top_row_h = 46.0 if self._preview_text else float(self.height())
            mid_y = top_row_h / 2.0

            # 紅點呼吸燈
            alpha = int(160 + 95 * (0.5 + 0.5 * math.sin(self._phase * 1.4)))
            painter.setBrush(QColor(239, 68, 68, alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QRectF(18, mid_y - 5, 10, 10))

            # 錄音秒數
            elapsed = max(0, int(time.monotonic() - self._record_started))
            time_str = f"{elapsed // 60}:{elapsed % 60:02d}"
            painter.setPen(QColor(241, 245, 249))
            painter.drawText(
                QRectF(34, 0, 42, top_row_h),
                Qt.AlignmentFlag.AlignVCenter,
                time_str,
            )

            # 即時音量波形條
            start_x = 80.0
            bar_w = 4.0
            gap = 3.5
            max_h = 24.0
            painter.setPen(Qt.PenStyle.NoPen)
            for idx, lvl in enumerate(self._levels):
                h = max(4.0, lvl * max_h)
                x = start_x + idx * (bar_w + gap)
                y = mid_y - h / 2.0
                painter.setBrush(QColor(248, 113, 113, 225))
                painter.drawRoundedRect(QRectF(x, y, bar_w, h), 2.0, 2.0)

            # 右側模式標籤
            if self._badge:
                badge_font = QFont("Microsoft JhengHei UI", 8)
                painter.setFont(badge_font)
                painter.setPen(QColor(148, 163, 184))
                painter.drawText(
                    QRectF(self.width() - 96, 0, 80, top_row_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    self._badge,
                )

            # 即時分段字幕預覽列
            if self._preview_text:
                painter.setPen(QPen(QColor(51, 65, 85, 150), 1.0))
                painter.drawLine(18, int(top_row_h), self.width() - 18, int(top_row_h))
                preview_font = QFont("Microsoft JhengHei UI", 9)
                painter.setFont(preview_font)
                painter.setPen(QColor(226, 232, 240))
                painter.drawText(
                    QRectF(20, top_row_h + 2, self.width() - 40, self.height() - top_row_h - 6),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    self._preview_text,
                )

        elif self._mode == "processing":
            painter.setPen(Qt.PenStyle.NoPen)
            for i in range(3):
                offset = math.sin(self._phase * 1.6 - i * 0.9) * 4.0
                painter.setBrush(QColor(56, 189, 248, 230))
                painter.drawEllipse(QRectF(22 + i * 11, self.height() / 2 - 3.5 + offset, 7, 7))

            painter.setPen(QColor(241, 245, 249))
            painter.drawText(
                QRectF(62, 0, self.width() - 78, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._label,
            )

        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(border_color)
            painter.drawEllipse(QRectF(18, self.height() / 2 - 4.5, 9, 9))
            painter.setPen(QColor(241, 245, 249))
            painter.drawText(
                QRectF(36, 0, self.width() - 50, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._label,
            )

        painter.end()
