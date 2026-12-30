"""Entry point and orchestration controller for Wispr Local."""

from __future__ import annotations

import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from app import chimes
from app.audio import AudioRecorder
from app.autostart import set_autostart
from app.cleaner import OllamaCleaner, apply_snippets, fast_clean, process_voice_commands
from app.config import AppConfig, HistoryStore
from app.context import resolve_app_profile
from app.diarizer import diarize_two_speakers, format_conversation_notes
from app.hotkey import GlobalHotkeyManager
from app.paster import AutoPaster
from app.transcriber import WhisperTranscriber
from app.ui_main import MainWindow
from app.ui_pill import FloatingPill
from app.ui_wizard import FirstRunWizard
from app.updater import UpdateInfo, check_for_update, download_and_run_installer


class DictationController(QObject):
    """Coordinates hotkey events, audio capture, Whisper, Ollama, auto-paste, and UI."""

    audio_level_signal = Signal(float)
    processing_stage_signal = Signal(str)
    live_preview_signal = Signal(str)
    pipeline_finished = Signal(str, str, float, bool, str)
    pipeline_failed = Signal(str)
    update_found_signal = Signal(object, bool)  # UpdateInfo | None, manual_check

    def __init__(self, app: QApplication, start_minimized: bool = False) -> None:
        super().__init__()
        self.app = app
        self.config = AppConfig.load()

        if not self.config.onboarding_done:
            wizard = FirstRunWizard(self.config)
            wizard.exec()

        set_autostart(self.config.auto_start)

        self.history = HistoryStore()
        self.transcriber = WhisperTranscriber()
        self.cleaner = OllamaCleaner()
        self.paster = AutoPaster()

        self.recorder = AudioRecorder(on_level=self.audio_level_signal.emit)
        self.hotkey = GlobalHotkeyManager(self.config.hotkey, self.config.recording_mode)
        self.pill = FloatingPill()
        self.pill.set_persistent(self.config.show_pill, self.config.hotkey)
        self.window = MainWindow(self.config, self.history, self.cleaner)

        self._processing = False
        self._preview_busy = False
        self._last_paste_time = 0.0
        self._last_paste_text = ""

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(1600)
        self._preview_timer.timeout.connect(self._tick_live_preview)

        # Wire signals
        self.audio_level_signal.connect(self.pill.set_audio_level)
        self.live_preview_signal.connect(self.pill.set_live_preview)
        self.pill.clicked.connect(self.toggle_dictation)
        self.hotkey.start_requested.connect(self.start_dictation)
        self.hotkey.stop_requested.connect(self.stop_dictation)
        self.hotkey.toggle_requested.connect(self.toggle_dictation)
        self.hotkey.cancel_requested.connect(self.cancel_dictation)

        self.window.manual_toggle_requested.connect(self.toggle_dictation)
        self.window.settings_saved.connect(self._on_settings_saved)
        self.window.check_updates_requested.connect(lambda: self._check_updates_async(manual=True))
        self.window.quit_requested.connect(self.shutdown)

        self.pipeline_finished.connect(self._on_pipeline_finished)
        self.pipeline_failed.connect(self._on_pipeline_failed)
        self.processing_stage_signal.connect(self.pill.show_processing)
        self.update_found_signal.connect(self._on_update_result)

        self.hotkey.start()
        if not start_minimized:
            self.window.show()

        # Preload Whisper and Ollama in background so first dictation is instant
        threading.Thread(target=self._preload_models, daemon=True).start()
        if self.config.update_manifest_url.strip():
            threading.Thread(
                target=self._check_updates_async,
                kwargs={"manual": False},
                daemon=True,
            ).start()

    def _check_updates_async(self, manual: bool = False) -> None:
        url = self.config.update_manifest_url.strip()
        if not url:
            if manual:
                self.update_found_signal.emit(None, True)
            return
        info = check_for_update(url)
        self.update_found_signal.emit(info, manual)

    @Slot(object, bool)
    def _on_update_result(self, info: object, manual: bool) -> None:
        if info is None:
            if manual:
                msg = (
                    "No Update Manifest URL configured in Settings."
                    if not self.config.update_manifest_url.strip()
                    else "You are already on the latest version."
                )
                QMessageBox.information(self.window, "Updates", msg)
            return
        assert isinstance(info, UpdateInfo)
        notes = f"\n\n{info.notes}" if info.notes else ""
        reply = QMessageBox.question(
            self.window,
            "Update Available",
            f"Wispr Local v{info.version} is available!{notes}\n\nDownload and install now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                download_and_run_installer(info.download_url)
                self.shutdown()
            except Exception as exc:
                QMessageBox.warning(self.window, "Update Failed", str(exc))

    def _preload_models(self) -> None:
        try:
            self.transcriber.preload(self.config.whisper_model, self.config.whisper_device)
        except Exception:
            pass
        if self.config.ollama_enabled and self.config.cleanup_style != "raw":
            self.cleaner.warmup(self.config.ollama_model, self.config.ollama_url)

    @Slot(AppConfig)
    def _on_settings_saved(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.hotkey.update_config(cfg.hotkey, cfg.recording_mode)
        self.pill.set_persistent(cfg.show_pill, cfg.hotkey)
        set_autostart(cfg.auto_start)
        threading.Thread(target=self._preload_models, daemon=True).start()

    @Slot()
    def toggle_dictation(self) -> None:
        if self.recorder.is_recording:
            self.stop_dictation()
        else:
            self.start_dictation()

    @Slot()
    def start_dictation(self) -> None:
        if self.recorder.is_recording or self._processing:
            return
        try:
            self.recorder.start(self.config.input_device_index)
        except Exception as exc:
            self.pill.show_error("Mic error")
            self.window.set_recording_state(False, False)
            print(f"Mic start error: {exc}", file=sys.stderr)
            return

        self.hotkey.set_locked(True)
        self.window.set_recording_state(True, False)
        if self.config.sound_effects:
            chimes.play_start()
        if self.config.show_pill:
            self.pill.show_recording()
        if self.config.live_preview:
            self._preview_timer.start()

    @Slot()
    def cancel_dictation(self) -> None:
        if not self.recorder.is_recording:
            return
        self._preview_timer.stop()
        self.hotkey.set_locked(False)
        self.recorder.stop()
        self.window.set_recording_state(False, False)
        if self.config.sound_effects:
            chimes.play_cancel()
        if self.config.show_pill:
            self.pill.show_done("Cancelled")

    def _tick_live_preview(self) -> None:
        if not self.recorder.is_recording or self._preview_busy or not self.config.live_preview:
            return
        snap = self.recorder.snapshot()
        if snap.size < 16000:  # < 1.0s
            return
        self._preview_busy = True
        cfg_snap = AppConfig(**vars(self.config))

        def _peek() -> None:
            try:
                txt, _ = self.transcriber.transcribe(
                    audio=snap,
                    model_name=cfg_snap.whisper_model,
                    device_pref=cfg_snap.whisper_device,
                    language=cfg_snap.language,
                    vocabulary=cfg_snap.custom_vocabulary,
                )
                if txt and self.recorder.is_recording:
                    self.live_preview_signal.emit(txt)
            except Exception:
                pass
            finally:
                self._preview_busy = False

        threading.Thread(target=_peek, daemon=True).start()

    @Slot()
    def stop_dictation(self) -> None:
        if not self.recorder.is_recording:
            return
        self._preview_timer.stop()
        self.hotkey.set_locked(False)
        audio, duration = self.recorder.stop()
        if audio.size < 1600 or duration < 0.15:
            self.window.set_recording_state(False, False)
            if self.config.show_pill:
                self.pill.show_idle()
            return

        if self.config.sound_effects:
            chimes.play_stop()
        self._processing = True
        self.window.set_recording_state(False, True)
        if self.config.show_pill:
            self.pill.show_processing()

        cfg_snapshot = AppConfig(**vars(self.config))
        threading.Thread(
            target=self._run_pipeline,
            args=(audio, duration, cfg_snapshot),
            daemon=True,
        ).start()

    def _run_pipeline(self, audio: np.ndarray, duration: float, cfg: AppConfig) -> None:
        try:
            eff_style = cfg.cleanup_style
            eff_vocab = cfg.custom_vocabulary
            eff_lang = cfg.language
            if cfg.auto_app_profile and eff_style not in ("notes", "chat"):
                eff_style, eff_vocab, _label = resolve_app_profile(
                    cfg.cleanup_style, cfg.custom_vocabulary, cfg.ollama_enabled
                )
            if eff_style == "chat":
                eff_lang = "auto"

            self.processing_stage_signal.emit("Transcribing...")
            segs, _device, clean_audio = self.transcriber.transcribe_segments(
                audio=audio,
                model_name=cfg.whisper_model,
                device_pref=cfg.whisper_device,
                language=eff_lang,
                vocabulary=eff_vocab,
                denoise=cfg.noise_reduction,
            )
            raw_text = " ".join(t for _s, _e, t in segs if t).strip()
            if not raw_text:
                self.pipeline_finished.emit("", "", duration, False, "")
                return

            used_ollama = False
            if eff_style == "notes":
                self.processing_stage_signal.emit("Formatting notes...")
                turns = diarize_two_speakers(clean_audio, segs)
                cleaned_turns = [(spk, fast_clean(txt)) for spk, txt in turns]
                final_text = format_conversation_notes(cleaned_turns)
            elif eff_style in ("raw", "chat"):
                final_text = raw_text
            else:
                final_text = raw_text
                if cfg.ollama_enabled:
                    self.processing_stage_signal.emit("Cleaning...")
                    final_text, used_ollama = self.cleaner.clean(
                        raw_text=raw_text,
                        model=cfg.ollama_model,
                        style=eff_style,
                        vocabulary=eff_vocab,
                        base_url=cfg.ollama_url,
                    )

            final_text, should_cancel, press_enter = process_voice_commands(final_text)
            if should_cancel:
                if cfg.sound_effects:
                    chimes.play_cancel()
                self.pipeline_finished.emit("", "", duration, False, "__CANCELLED__")
                return

            final_text = apply_snippets(final_text, cfg.snippets)

            if cfg.auto_paste and (final_text or press_enter):
                to_paste = final_text
                now = time.monotonic()
                if (
                    to_paste
                    and cfg.smart_spacing
                    and self._last_paste_text
                    and (now - self._last_paste_time) <= 90.0
                    and not self._last_paste_text.endswith((" ", "\n", "\t"))
                ):
                    to_paste = " " + to_paste
                self.paster.paste_text(
                    to_paste,
                    restore_clipboard=cfg.restore_clipboard,
                    press_enter=press_enter,
                )
                if to_paste:
                    self._last_paste_time = now
                    self._last_paste_text = to_paste

            self.pipeline_finished.emit(
                raw_text,
                final_text,
                duration,
                used_ollama,
                cfg.ollama_model if used_ollama else "",
            )
        except Exception as exc:
            self.pipeline_failed.emit(str(exc))

    @Slot(str, str, float, bool, str)
    def _on_pipeline_finished(
        self,
        raw_text: str,
        final_text: str,
        duration: float,
        used_ollama: bool,
        ollama_model: str,
    ) -> None:
        self._processing = False
        self._last_paste_time = 0.0
        self._last_paste_text = ""
        self.window.set_recording_state(False, False)

        if not final_text:
            if self.config.show_pill:
                self.pill.show_done("Cancelled" if ollama_model == "__CANCELLED__" else "No speech")
            return

        self.history.add(
            raw_text=raw_text,
            final_text=final_text,
            duration_sec=duration,
            whisper_model=self.config.whisper_model,
            ollama_model=ollama_model if used_ollama else None,
            cleanup_style=self.config.cleanup_style if used_ollama else "raw",
        )
        self.window.refresh_history()

        if self.config.show_pill:
            self.pill.show_done("Pasted" if self.config.auto_paste else "Copied")

    @Slot(str)
    def _on_pipeline_failed(self, err: str) -> None:
        self._processing = False
        self._last_paste_time = 0.0
        self._last_paste_text = ""
        self.window.set_recording_state(False, False)
        if self.config.show_pill:
            self.pill.show_error("Failed")
        print(f"Pipeline error: {err}", file=sys.stderr)

    @Slot()
    def shutdown(self) -> None:
        self.hotkey.stop()
        if self.recorder.is_recording:
            self.recorder.stop()
        self.pill.close()
        self.app.quit()


_INSTANCE_SERVER_NAME = "WisprLocalSingleInstance"


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # Enforce single running instance; if already running, focus existing window and exit
    probe = QLocalSocket()
    probe.connectToServer(_INSTANCE_SERVER_NAME)
    if probe.waitForConnected(200):
        probe.write(b"SHOW")
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(_INSTANCE_SERVER_NAME)
    server = QLocalServer(app)
    server.listen(_INSTANCE_SERVER_NAME)

    start_minimized = "--minimized" in sys.argv
    controller = DictationController(app, start_minimized=start_minimized)

    def _on_new_connection() -> None:
        sock = server.nextPendingConnection()
        if sock is not None:
            sock.waitForReadyRead(100)
            sock.close()
        controller.window.show_and_focus()

    server.newConnection.connect(_on_new_connection)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
