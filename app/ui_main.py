"""Main dashboard window (History + Settings) and System Tray integration."""

from __future__ import annotations

from typing import Callable

import pyperclip
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QMenu,
)

from app.audio import list_input_devices
from app.cleaner import OllamaCleaner
from app.config import AppConfig, HistoryEntry, HistoryStore


def create_tray_icon(recording: bool = False) -> QIcon:
    """Generate a crisp vector-like tray icon programmatically."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    bg = QColor(244, 63, 94) if recording else QColor(34, 211, 238)
    p.setBrush(QColor(17, 19, 26))
    p.setPen(bg)
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg)
    # 3 waveform bars inside icon
    p.drawRoundedRect(16, 22, 7, 20, 3.5, 3.5)
    p.drawRoundedRect(28.5, 13, 7, 38, 3.5, 3.5)
    p.drawRoundedRect(41, 20, 7, 24, 3.5, 3.5)
    p.end()
    return QIcon(pm)


_DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0F1117;
    color: #E2E8F0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #1E293B;
    border-radius: 10px;
    background-color: #13161F;
    padding: 8px;
}
QTabBar::tab {
    background: #1A1E29;
    color: #94A3B8;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QTabBar::tab:selected {
    background: #22D3EE;
    color: #0F172A;
    font-weight: 600;
}
QLineEdit, QComboBox, QTextEdit {
    background-color: #1A1E29;
    border: 1px solid #2D3748;
    border-radius: 7px;
    padding: 6px 10px;
    color: #F1F5F9;
}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus {
    border-color: #22D3EE;
}
QPushButton {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 7px 14px;
    color: #F1F5F9;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #293548;
    border-color: #475569;
}
QPushButton#primaryBtn {
    background-color: #22D3EE;
    color: #0F172A;
    border: none;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #38BDF8;
}
QPushButton#dangerBtn {
    background-color: #3F1D2B;
    border-color: #7F1D1D;
    color: #FDA4AF;
}
QFrame#historyCard {
    background-color: #181C27;
    border: 1px solid #262C3D;
    border-radius: 10px;
}
QScrollArea {
    border: none;
}
"""


class MainWindow(QMainWindow):
    """Dashboard for Wispr Local with History, Settings, and System Tray."""

    settings_saved = Signal(AppConfig)
    manual_toggle_requested = Signal()
    check_updates_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        config: AppConfig,
        history: HistoryStore,
        cleaner: OllamaCleaner,
    ) -> None:
        super().__init__()
        self.config = config
        self.history = history
        self.cleaner = cleaner
        self._tray_notified = False
        self._force_quit = False

        self.setWindowTitle("Wispr Local — Offline AI Voice Dictation")
        self.setWindowIcon(create_tray_icon(False))
        self.resize(760, 620)
        self.setStyleSheet(_DARK_STYLESHEET)

        self._build_ui()
        self._setup_tray()
        self.refresh_history()
        self._load_settings_into_ui()

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Wispr Local")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        self.status_label = QLabel()
        self.status_label.setStyleSheet("color: #94A3B8; font-size: 12px;")
        title_box.addWidget(title)
        title_box.addWidget(self.status_label)

        self.record_btn = QPushButton("Start Dictation")
        self.record_btn.setObjectName("primaryBtn")
        self.record_btn.clicked.connect(self.manual_toggle_requested.emit)

        header.addLayout(title_box)
        header.addStretch()
        header.addWidget(self.record_btn)
        root.addLayout(header)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_history_tab(), "History")
        self.tabs.addTab(self._build_settings_tab(), "Settings")
        root.addWidget(self.tabs)

        self.setCentralWidget(central)
        self._update_status_header("Ready")

    def _build_history_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search dictations...")
        self.search_input.textChanged.connect(self.refresh_history)

        clear_btn = QPushButton("Clear All")
        clear_btn.setObjectName("dangerBtn")
        clear_btn.clicked.connect(self._on_clear_history)

        top.addWidget(self.search_input)
        top.addWidget(clear_btn)
        layout.addLayout(top)

        self.stats_label = QLabel()
        self.stats_label.setStyleSheet(
            "background-color: #181C27; border: 1px solid #262C3D; "
            "border-radius: 8px; padding: 8px 12px; color: #94A3B8; font-size: 12px;"
        )
        layout.addWidget(self.stats_label)

        self.history_scroll = QScrollArea()
        self.history_scroll.setWidgetResizable(True)
        self.history_container = QWidget()
        self.history_layout = QVBoxLayout(self.history_container)
        self.history_layout.setSpacing(8)
        self.history_layout.addStretch()
        self.history_scroll.setWidget(self.history_container)
        layout.addWidget(self.history_scroll)

        return tab

    def _build_settings_tab(self) -> QWidget:
        tab = QWidget()
        outer = QVBoxLayout(tab)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)

        self.hotkey_combo = QComboBox()
        self.hotkey_combo.setEditable(True)
        self.hotkey_combo.addItems(
            ["ctrl+shift+space", "alt+space", "ctrl+alt+space", "f9", "f8", "right_ctrl"]
        )

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Double-Tap to Lock (Tap again to stop)", "double_tap")
        self.mode_combo.addItem("Hold to Talk (Push-to-Talk)", "hold")
        self.mode_combo.addItem("Single-Tap Toggle (Start / Stop)", "toggle")

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("System Default Microphone", None)
        for idx, name in list_input_devices():
            self.mic_combo.addItem(f"[{idx}] {name}", idx)

        self.whisper_model_combo = QComboBox()
        self.whisper_model_combo.addItems(
            ["tiny", "base", "small", "medium", "large-v3-turbo"]
        )

        self.device_combo = QComboBox()
        self.device_combo.addItem("Auto (CUDA GPU if available, else CPU)", "auto")
        self.device_combo.addItem("CUDA (NVIDIA GPU)", "cuda")
        self.device_combo.addItem("CPU (int8)", "cpu")

        self.lang_combo = QComboBox()
        self.lang_combo.setEditable(True)
        self.lang_combo.addItems(["auto", "en", "hi", "es", "fr", "de", "ja"])

        self.ollama_enabled_cb = QCheckBox("Enable local Ollama AI text cleanup")
        self.ollama_url_input = QLineEdit()

        ollama_row = QHBoxLayout()
        self.ollama_model_combo = QComboBox()
        self.ollama_model_combo.setEditable(True)
        refresh_ollama_btn = QPushButton("Refresh")
        refresh_ollama_btn.clicked.connect(self._refresh_ollama_models)
        ollama_row.addWidget(self.ollama_model_combo, 1)
        ollama_row.addWidget(refresh_ollama_btn)

        self.style_combo = QComboBox()
        self.style_combo.addItem("Instant Clean (Rule-based, <1ms — fastest)", "fast")
        self.style_combo.addItem("Chat / Unfiltered (Auto-detect language, no filter)", "chat")
        self.style_combo.addItem("Conversation Notes (2 Speakers — Speaker 1 / Speaker 2)", "notes")
        self.style_combo.addItem("AI Clean (Ollama — remove fillers & fix grammar)", "clean")
        self.style_combo.addItem("AI Concise (Ollama — tighten phrasing)", "concise")
        self.style_combo.addItem("AI Email / Message (Ollama)", "email")
        self.style_combo.addItem("Raw Whisper (No cleanup)", "raw")

        self.vocab_input = QTextEdit()
        self.vocab_input.setFixedHeight(64)
        self.vocab_input.setPlaceholderText(
            "Optional comma-separated names, tech terms, or acronyms (e.g., Wispr, PySide6, FastAPI)"
        )

        self.snippets_input = QTextEdit()
        self.snippets_input.setFixedHeight(68)
        self.snippets_input.setPlaceholderText(
            "Voice snippets (one per line): trigger = replacement\n"
            "e.g. my email = you@example.com"
        )

        self.auto_paste_cb = QCheckBox("Auto-paste into the active application")
        self.smart_spacing_cb = QCheckBox("Smart leading space when continuing in the same box")
        self.restore_clip_cb = QCheckBox("Restore previous clipboard after pasting")
        self.sound_effects_cb = QCheckBox("Play subtle sound chimes on start, stop, and cancel")
        self.noise_reduction_cb = QCheckBox("Reduce background noise (fan, AC, ambient hum)")
        self.app_profile_cb = QCheckBox("Per-app auto-profiles (Code, Email, Chat)")
        self.live_preview_cb = QCheckBox("Live streaming preview in floating bar")
        self.show_pill_cb = QCheckBox("Show persistent floating bar at bottom-center")
        self.autostart_cb = QCheckBox("Launch automatically when Windows starts")
        self.update_url_input = QLineEdit()
        self.update_url_input.setPlaceholderText("Optional: URL to latest.json manifest for auto-updates")

        form.addRow("Global Hotkey:", self.hotkey_combo)
        form.addRow("Recording Mode:", self.mode_combo)
        form.addRow("Microphone:", self.mic_combo)
        form.addRow("Whisper Model:", self.whisper_model_combo)
        form.addRow("Compute Device:", self.device_combo)
        form.addRow("Language:", self.lang_combo)
        form.addRow("", self.ollama_enabled_cb)
        form.addRow("Ollama URL:", self.ollama_url_input)
        form.addRow("Ollama Model:", ollama_row)
        form.addRow("Cleanup Style:", self.style_combo)
        form.addRow("Custom Vocabulary:", self.vocab_input)
        form.addRow("Voice Snippets:", self.snippets_input)
        form.addRow("", self.auto_paste_cb)
        form.addRow("", self.smart_spacing_cb)
        form.addRow("", self.restore_clip_cb)
        form.addRow("", self.sound_effects_cb)
        form.addRow("", self.noise_reduction_cb)
        form.addRow("", self.app_profile_cb)
        form.addRow("", self.live_preview_cb)
        form.addRow("", self.show_pill_cb)
        form.addRow("", self.autostart_cb)
        form.addRow("Update Manifest URL:", self.update_url_input)

        scroll.setWidget(form_widget)
        outer.addWidget(scroll)

        save_row = QHBoxLayout()
        check_upd_btn = QPushButton("Check for Updates")
        check_upd_btn.clicked.connect(self.check_updates_requested.emit)
        save_row.addWidget(check_upd_btn)
        save_row.addStretch()
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._on_save_settings)
        save_row.addWidget(save_btn)
        outer.addLayout(save_row)

        return tab

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(create_tray_icon(False), self)
        menu = QMenu()

        open_act = QAction("Open Wispr Local", self)
        open_act.triggered.connect(self.show_and_focus)

        toggle_act = QAction("Start / Stop Dictation", self)
        toggle_act.triggered.connect(self.manual_toggle_requested.emit)

        quit_act = QAction("Quit", self)
        quit_act.triggered.connect(self._quit_app)

        menu.addAction(open_act)
        menu.addAction(toggle_act)
        menu.addSeparator()
        menu.addAction(quit_act)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_and_focus()

    def show_and_focus(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_app(self) -> None:
        self._force_quit = True
        self.quit_requested.emit()

    def closeEvent(self, event: object) -> None:  # noqa: N802
        if self._force_quit:
            self.tray.hide()
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_notified:
            self._tray_notified = True
            self.tray.showMessage(
                "Wispr Local is running in the background",
                f"Press {self.config.hotkey.upper()} anytime to dictate.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )

    def _update_status_header(self, state_text: str) -> None:
        mode_labels = {
            "double_tap": "Double-Tap",
            "hold": "Hold",
            "toggle": "Toggle",
        }
        mode_str = mode_labels.get(self.config.recording_mode, self.config.recording_mode)
        self.status_label.setText(
            f"{state_text}  •  Hotkey: {self.config.hotkey.upper()} ({mode_str})  •  "
            f"Whisper: {self.config.whisper_model}"
        )

    def set_recording_state(self, is_recording: bool, is_processing: bool = False) -> None:
        self.tray.setIcon(create_tray_icon(is_recording))
        if is_recording:
            self.record_btn.setText("Stop Dictation")
            self._update_status_header("Listening...")
        elif is_processing:
            self.record_btn.setText("Processing...")
            self._update_status_header("Transcribing & cleaning...")
        else:
            self.record_btn.setText("Start Dictation")
            self._update_status_header("Ready")

    def _refresh_ollama_models(self) -> None:
        url = self.ollama_url_input.text().strip() or self.config.ollama_url
        models = self.cleaner.list_models(url)
        current = self.ollama_model_combo.currentText().strip() or self.config.ollama_model
        self.ollama_model_combo.clear()
        if models:
            self.ollama_model_combo.addItems(models)
        if current:
            idx = self.ollama_model_combo.findText(current)
            if idx >= 0:
                self.ollama_model_combo.setCurrentIndex(idx)
            else:
                self.ollama_model_combo.setEditText(current)

    def _load_settings_into_ui(self) -> None:
        self.hotkey_combo.setEditText(self.config.hotkey)
        idx = self.mode_combo.findData(self.config.recording_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)

        mic_idx = self.mic_combo.findData(self.config.input_device_index)
        if mic_idx >= 0:
            self.mic_combo.setCurrentIndex(mic_idx)

        self.whisper_model_combo.setCurrentText(self.config.whisper_model)
        dev_idx = self.device_combo.findData(self.config.whisper_device)
        if dev_idx >= 0:
            self.device_combo.setCurrentIndex(dev_idx)

        self.lang_combo.setEditText(self.config.language)
        self.ollama_enabled_cb.setChecked(self.config.ollama_enabled)
        self.ollama_url_input.setText(self.config.ollama_url)
        self._refresh_ollama_models()

        style_idx = self.style_combo.findData(self.config.cleanup_style)
        if style_idx >= 0:
            self.style_combo.setCurrentIndex(style_idx)

        self.vocab_input.setPlainText(self.config.custom_vocabulary)
        self.snippets_input.setPlainText(self.config.snippets)
        self.auto_paste_cb.setChecked(self.config.auto_paste)
        self.smart_spacing_cb.setChecked(self.config.smart_spacing)
        self.restore_clip_cb.setChecked(self.config.restore_clipboard)
        self.sound_effects_cb.setChecked(self.config.sound_effects)
        self.noise_reduction_cb.setChecked(self.config.noise_reduction)
        self.app_profile_cb.setChecked(self.config.auto_app_profile)
        self.live_preview_cb.setChecked(self.config.live_preview)
        self.show_pill_cb.setChecked(self.config.show_pill)
        self.autostart_cb.setChecked(self.config.auto_start)
        self.update_url_input.setText(self.config.update_manifest_url)

    def _on_save_settings(self) -> None:
        hotkey = self.hotkey_combo.currentText().strip().lower() or "ctrl+shift+space"
        self.config.hotkey = hotkey
        self.config.recording_mode = str(self.mode_combo.currentData())
        self.config.input_device_index = self.mic_combo.currentData()
        self.config.whisper_model = self.whisper_model_combo.currentText().strip() or "base"
        self.config.whisper_device = str(self.device_combo.currentData())
        self.config.language = self.lang_combo.currentText().strip() or "auto"
        self.config.ollama_enabled = self.ollama_enabled_cb.isChecked()
        self.config.ollama_url = self.ollama_url_input.text().strip() or "http://localhost:11434"
        self.config.ollama_model = self.ollama_model_combo.currentText().strip() or "llama3.2:1b"
        self.config.cleanup_style = str(self.style_combo.currentData())
        self.config.custom_vocabulary = self.vocab_input.toPlainText().strip()
        self.config.snippets = self.snippets_input.toPlainText().strip()
        self.config.auto_paste = self.auto_paste_cb.isChecked()
        self.config.smart_spacing = self.smart_spacing_cb.isChecked()
        self.config.restore_clipboard = self.restore_clip_cb.isChecked()
        self.config.sound_effects = self.sound_effects_cb.isChecked()
        self.config.noise_reduction = self.noise_reduction_cb.isChecked()
        self.config.auto_app_profile = self.app_profile_cb.isChecked()
        self.config.live_preview = self.live_preview_cb.isChecked()
        self.config.show_pill = self.show_pill_cb.isChecked()
        self.config.auto_start = self.autostart_cb.isChecked()
        self.config.update_manifest_url = self.update_url_input.text().strip()
        self.config.save()

        self._update_status_header("Ready")
        self.settings_saved.emit(self.config)
        QMessageBox.information(self, "Saved", "Settings saved and applied.")

    def _on_clear_history(self) -> None:
        if not self.history.entries:
            return
        reply = QMessageBox.question(
            self,
            "Clear History",
            "Delete all saved dictation history?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.refresh_history()

    def refresh_history(self) -> None:
        total_words = sum(len(e.final_text.split()) for e in self.history.entries)
        total_sec = sum(e.duration_sec for e in self.history.entries)
        avg_wpm = int((total_words / (total_sec / 60.0))) if total_sec > 1.0 else 0
        # Assume average typing speed of 40 WPM -> time saved in minutes
        saved_min = max(0.0, (total_words / 40.0) - (total_sec / 60.0))
        if hasattr(self, "stats_label"):
            self.stats_label.setText(
                f"Dictations: {len(self.history.entries)}   •   "
                f"Words: {total_words}   •   "
                f"Avg Speed: {avg_wpm} WPM   •   "
                f"Time Saved: {saved_min:.1f} min"
            )

        while self.history_layout.count() > 1:
            item = self.history_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        query = self.search_input.text().strip().lower() if hasattr(self, "search_input") else ""
        entries = [
            e
            for e in self.history.entries
            if not query or query in e.final_text.lower() or query in e.raw_text.lower()
        ]

        if not entries:
            empty = QLabel("No dictations yet. Hold your hotkey anywhere and speak!")
            empty.setStyleSheet("color: #64748B; padding: 24px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.history_layout.insertWidget(0, empty)
            return

        for entry in entries:
            self.history_layout.insertWidget(
                self.history_layout.count() - 1,
                self._create_history_card(entry),
            )

    def _create_history_card(self, entry: HistoryEntry) -> QFrame:
        card = QFrame()
        card.setObjectName("historyCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)

        meta = QHBoxLayout()
        ai_tag = f" • {entry.ollama_model} ({entry.cleanup_style})" if entry.ollama_model else " • raw"
        info = QLabel(f"{entry.timestamp}  •  {entry.duration_sec:.1f}s  •  {entry.whisper_model}{ai_tag}")
        info.setStyleSheet("color: #64748B; font-size: 11px;")

        copy_btn = QPushButton("Copy")
        copy_btn.setFixedHeight(26)
        copy_btn.clicked.connect(lambda _checked=False, t=entry.final_text: pyperclip.copy(t))

        del_btn = QPushButton("Delete")
        del_btn.setObjectName("dangerBtn")
        del_btn.setFixedHeight(26)
        del_btn.clicked.connect(lambda _checked=False, eid=entry.id: self._delete_entry(eid))

        meta.addWidget(info)
        meta.addStretch()
        meta.addWidget(copy_btn)
        meta.addWidget(del_btn)
        v.addLayout(meta)

        text_lbl = QLabel(entry.final_text)
        text_lbl.setWordWrap(True)
        text_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text_lbl.setStyleSheet("color: #F1F5F9; font-size: 13.5px;")
        v.addWidget(text_lbl)

        if entry.raw_text and entry.raw_text.strip() != entry.final_text.strip():
            raw_lbl = QLabel(f"Raw: {entry.raw_text}")
            raw_lbl.setWordWrap(True)
            raw_lbl.setStyleSheet("color: #64748B; font-size: 11.5px;")
            v.addWidget(raw_lbl)

        return card

    def _delete_entry(self, entry_id: str) -> None:
        self.history.delete(entry_id)
        self.refresh_history()
