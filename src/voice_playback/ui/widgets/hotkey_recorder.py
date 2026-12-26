"""視覺化快捷鍵錄製輸入元件（按下目標按鍵或組合鍵自動填入設定字串）。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

_QT_KEY_TO_NAME: dict[int, str] = {
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Escape: "escape",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_CapsLock: "caps_lock",
    Qt.Key.Key_Pause: "pause",
    Qt.Key.Key_ScrollLock: "scroll_lock",
    Qt.Key.Key_Insert: "insert",
    **{getattr(Qt.Key, f"Key_F{i}"): f"f{i}" for i in range(1, 13)},
    **{getattr(Qt.Key, f"Key_{chr(c)}"): chr(c).lower() for c in range(ord("A"), ord("Z") + 1)},
    **{getattr(Qt.Key, f"Key_{d}"): str(d) for d in range(10)},
}

# Windows 原生虛擬鍵碼區分左右修飾鍵
_NATIVE_VK_MODIFIERS: dict[int, str] = {
    0xA5: "right_alt",
    0xA4: "left_alt",
    0xA3: "right_ctrl",
    0xA2: "left_ctrl",
    0xA1: "right_shift",
    0xA0: "left_shift",
    0x5B: "left_win",
    0x5C: "right_win",
}


class HotkeyRecorderWidget(QWidget):
    """結合文字輸入與一鍵錄製按鈕的快捷鍵選擇元件。"""

    def __init__(
        self,
        initial: str = "",
        *,
        on_record_start: Callable[[], None] | None = None,
        on_record_end: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._recording = False
        self._on_record_start = on_record_start
        self._on_record_end = on_record_end
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._edit = QLineEdit(initial)
        self._edit.setPlaceholderText("例如：right_alt、ctrl+win、ctrl+shift+space")
        self._btn = QPushButton("錄製按鍵")
        self._btn.setCheckable(True)
        self._btn.clicked.connect(self._toggle_record)

        layout.addWidget(self._edit, 1)
        layout.addWidget(self._btn)

    def text(self) -> str:
        return self._edit.text().strip()

    def setText(self, value: str) -> None:  # noqa: N802
        self._edit.setText(value)

    def _toggle_record(self, checked: bool) -> None:
        self._recording = checked
        if checked:
            self._btn.setText("請按下快捷鍵…")
            self.setFocus()
            if self._on_record_start is not None:
                self._on_record_start()
        else:
            self._finish_recording()

    def _finish_recording(self) -> None:
        was_recording = self._recording
        self._recording = False
        self._btn.setChecked(False)
        self._btn.setText("錄製按鍵")
        if was_recording and self._on_record_end is not None:
            self._on_record_end()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        if self._recording:
            self._finish_recording()
        super().focusOutEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording:
            super().keyPressEvent(event)
            return

        event.accept()
        native_vk = int(event.nativeVirtualKey())
        mods = event.modifiers()
        key = event.key()

        parts: list[str] = []
        if key in (
            Qt.Key.Key_Alt,
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Meta,
        ):
            name = _NATIVE_VK_MODIFIERS.get(native_vk)
            if name:
                self._edit.setText(name)
                self._finish_recording()
            return

        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")
        if mods & Qt.KeyboardModifier.MetaModifier:
            parts.append("win")

        key_name = _QT_KEY_TO_NAME.get(key)
        if not key_name:
            return
        parts.append(key_name)
        self._edit.setText("+".join(parts))
        self._finish_recording()
