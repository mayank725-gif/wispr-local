"""First-run onboarding dialog for choosing a custom hotkey and startup options."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from app.config import AppConfig


def _qt_event_to_hotkey(event: QKeyEvent) -> str | None:
    mods: list[str] = []
    qt_mods = event.modifiers()
    if qt_mods & Qt.KeyboardModifier.ControlModifier:
        mods.append("ctrl")
    if qt_mods & Qt.KeyboardModifier.ShiftModifier:
        mods.append("shift")
    if qt_mods & Qt.KeyboardModifier.AltModifier:
        mods.append("alt")
    if qt_mods & Qt.KeyboardModifier.MetaModifier:
        mods.append("win")

    key = event.key()
    modifier_keys = {
        Qt.Key.Key_Control,
        Qt.Key.Key_Shift,
        Qt.Key.Key_Alt,
        Qt.Key.Key_AltGr,
        Qt.Key.Key_Meta,
    }
    if key in modifier_keys:
        return None

    name_map = {
        Qt.Key.Key_Space: "space",
        Qt.Key.Key_Return: "enter",
        Qt.Key.Key_Enter: "enter",
        Qt.Key.Key_Tab: "tab",
        Qt.Key.Key_Escape: "esc",
        Qt.Key.Key_CapsLock: "capslock",
    }
    if key in name_map:
        key_name = name_map[key]
    elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
        key_name = f"f{key - Qt.Key.Key_F1 + 1}"
    else:
        txt = event.text().strip().lower()
        if not txt or not txt.isprintable():
            return None
        key_name = txt

    if key_name in mods:
        return "+".join(mods)
    return "+".join(mods + [key_name])


class FirstRunWizard(QDialog):
    """Prompts new users to pick or record their global hotkey on first launch."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._capturing = False

        self.setWindowTitle("Welcome to Wispr Local — Setup")
        self.setFixedSize(480, 380)
        self.setStyleSheet(
            """
            QDialog { background-color: #0F1117; color: #E2E8F0; font-family: "Segoe UI", sans-serif; }
            QLabel { color: #E2E8F0; }
            QLineEdit, QComboBox {
                background-color: #1A1E29; border: 1px solid #2D3748;
                border-radius: 7px; padding: 7px 10px; color: #F1F5F9; font-size: 13px;
            }
            QPushButton {
                background-color: #1E293B; border: 1px solid #334155;
                border-radius: 7px; padding: 7px 12px; color: #F1F5F9;
            }
            QPushButton:hover { background-color: #293548; }
            QPushButton#primaryBtn {
                background-color: #22D3EE; color: #0F172A; border: none;
                font-weight: 600; padding: 9px 18px;
            }
            QPushButton#primaryBtn:hover { background-color: #38BDF8; }
            QPushButton#captureActive {
                background-color: #7F1D1D; border-color: #F43F5E; color: #FFE4E6;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        title = QLabel("Welcome to Wispr Local")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        subtitle = QLabel(
            "Choose the global hotkey you'll use to dictate in any app."
        )
        subtitle.setStyleSheet("color: #94A3B8; font-size: 13px;")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Hotkey input + Record button
        hk_label = QLabel("Your Dictation Hotkey:")
        hk_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(hk_label)

        hk_row = QHBoxLayout()
        self.hotkey_input = QLineEdit(self.config.hotkey)
        self.hotkey_input.setReadOnly(True)
        self.capture_btn = QPushButton("Record Keys")
        self.capture_btn.clicked.connect(self._toggle_capture)
        hk_row.addWidget(self.hotkey_input, 1)
        hk_row.addWidget(self.capture_btn)
        layout.addLayout(hk_row)

        # Quick presets
        preset_row = QHBoxLayout()
        for preset in ("ctrl+shift+space", "alt+space", "f9", "f8"):
            btn = QPushButton(preset.upper())
            btn.setStyleSheet("font-size: 11px; padding: 4px 8px;")
            btn.clicked.connect(lambda _c=False, p=preset: self._set_hotkey(p))
            preset_row.addWidget(btn)
        layout.addLayout(preset_row)

        # Mode selector
        mode_label = QLabel("Activation Mode:")
        mode_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(mode_label)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Double-Tap to Lock (Tap again to stop)", "double_tap")
        self.mode_combo.addItem("Hold to Talk (Push-to-Talk)", "hold")
        self.mode_combo.addItem("Single-Tap Toggle (Start / Stop)", "toggle")
        idx = self.mode_combo.findData(self.config.recording_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        layout.addWidget(self.mode_combo)

        self.autostart_cb = QCheckBox("Launch automatically when Windows starts")
        self.autostart_cb.setChecked(self.config.auto_start)
        layout.addWidget(self.autostart_cb)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        start_btn = QPushButton("Save & Start Dictating")
        start_btn.setObjectName("primaryBtn")
        start_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(start_btn)
        layout.addLayout(btn_row)

    def _set_hotkey(self, hk: str) -> None:
        self._capturing = False
        self.capture_btn.setText("Record Keys")
        self.capture_btn.setObjectName("")
        self.capture_btn.setStyle(self.capture_btn.style())
        self.hotkey_input.setText(hk)

    def _toggle_capture(self) -> None:
        self._capturing = not self._capturing
        if self._capturing:
            self.capture_btn.setText("Press Any Keys...")
            self.capture_btn.setObjectName("captureActive")
            self.hotkey_input.setPlaceholderText("Press your key combo now...")
            self.setFocus()
        else:
            self.capture_btn.setText("Record Keys")
            self.capture_btn.setObjectName("")
        self.capture_btn.setStyle(self.capture_btn.style())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._capturing:
            hk = _qt_event_to_hotkey(event)
            if hk:
                self._set_hotkey(hk)
            return
        super().keyPressEvent(event)

    def _on_accept(self) -> None:
        self.config.hotkey = self.hotkey_input.text().strip().lower() or "ctrl+shift+space"
        self.config.recording_mode = str(self.mode_combo.currentData())
        self.config.auto_start = self.autostart_cb.isChecked()
        self.config.onboarding_done = True
        self.config.save()
        self.accept()
