"""Auto-paste transcribed text into the currently focused Windows application."""

from __future__ import annotations

import threading
import time

import pyperclip
from pynput.keyboard import Controller, Key


class AutoPaster:
    """Copies text to clipboard and triggers Ctrl+V in the active window."""

    def __init__(self) -> None:
        self._kb = Controller()

    def paste_text(
        self, text: str, restore_clipboard: bool = True, press_enter: bool = False
    ) -> None:
        if not text and not press_enter:
            return

        previous: str | None = None
        if restore_clipboard and text:
            try:
                previous = pyperclip.paste()
            except Exception:
                previous = None

        if text:
            pyperclip.copy(text)
            time.sleep(0.05)

            # Ensure common hotkey modifiers are released before sending Ctrl+V
            for mod in (Key.shift, Key.shift_l, Key.shift_r, Key.alt, Key.alt_l, Key.alt_r):
                try:
                    self._kb.release(mod)
                except Exception:
                    pass

            with self._kb.pressed(Key.ctrl_l):
                self._kb.press("v")
                self._kb.release("v")

        if press_enter:
            time.sleep(0.04)
            self._kb.press(Key.enter)
            self._kb.release(Key.enter)

        if restore_clipboard and previous is not None:
            def _restore() -> None:
                time.sleep(0.35)
                try:
                    pyperclip.copy(previous)
                except Exception:
                    pass

            threading.Thread(target=_restore, daemon=True).start()
