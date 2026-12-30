"""Global keyboard hotkey listener supporting Double-Tap Lock, Hold, and Toggle modes."""

from __future__ import annotations

import threading
import time
from PySide6.QtCore import QObject, Signal
from pynput import keyboard


_SPECIAL_KEY_MAP: dict[keyboard.Key, str] = {
    keyboard.Key.ctrl: "ctrl",
    keyboard.Key.ctrl_l: "ctrl",
    keyboard.Key.ctrl_r: "ctrl",
    keyboard.Key.shift: "shift",
    keyboard.Key.shift_l: "shift",
    keyboard.Key.shift_r: "shift",
    keyboard.Key.alt: "alt",
    keyboard.Key.alt_l: "alt",
    keyboard.Key.alt_r: "alt",
    keyboard.Key.alt_gr: "alt",
    keyboard.Key.cmd: "win",
    keyboard.Key.cmd_l: "win",
    keyboard.Key.cmd_r: "win",
    keyboard.Key.space: "space",
    keyboard.Key.enter: "enter",
    keyboard.Key.tab: "tab",
    keyboard.Key.esc: "esc",
    keyboard.Key.caps_lock: "capslock",
}

for _i in range(1, 13):
    _k = getattr(keyboard.Key, f"f{_i}", None)
    if _k is not None:
        _SPECIAL_KEY_MAP[_k] = f"f{_i}"


def _normalize_key(key: keyboard.Key | keyboard.KeyCode) -> str | None:
    if isinstance(key, keyboard.Key):
        if key in _SPECIAL_KEY_MAP:
            return _SPECIAL_KEY_MAP[key]
        return getattr(key, "name", None)

    vk = getattr(key, "vk", None)
    if vk is not None:
        if vk == 0x20:
            return "space"
        if 0x41 <= vk <= 0x5A:
            return chr(vk).lower()
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x70 <= vk <= 0x7B:
            return f"f{vk - 0x6F}"

    char = getattr(key, "char", None)
    if char and char.isprintable():
        return char.lower()
    return None


def parse_hotkey(hotkey_str: str) -> set[str]:
    parts = [p.strip().lower() for p in hotkey_str.split("+") if p.strip()]
    aliases = {
        "control": "ctrl",
        "super": "win",
        "windows": "win",
        "option": "alt",
        "right_ctrl": "ctrl",
    }
    return {aliases.get(p, p) for p in parts}


class GlobalHotkeyManager(QObject):
    """Listens globally for a configured hotkey combo in double_tap, hold, or toggle mode."""

    start_requested = Signal()
    stop_requested = Signal()
    toggle_requested = Signal()
    cancel_requested = Signal()

    DOUBLE_TAP_WINDOW_SEC = 0.45

    def __init__(self, hotkey: str = "ctrl+shift+space", mode: str = "double_tap") -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._target_keys: set[str] = parse_hotkey(hotkey)
        self._mode = mode
        self._pressed: set[str] = set()
        self._combo_active = False
        self._locked_recording = False
        self._last_tap_time = 0.0
        self._listener: keyboard.Listener | None = None

    def update_config(self, hotkey: str, mode: str) -> None:
        with self._lock:
            self._target_keys = parse_hotkey(hotkey)
            self._mode = mode
            self._pressed.clear()
            self._combo_active = False
            self._locked_recording = False
            self._last_tap_time = 0.0

    def set_locked(self, locked: bool) -> None:
        with self._lock:
            self._locked_recording = locked
            if not locked:
                self._last_tap_time = 0.0

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _on_press(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        name = _normalize_key(key)
        if not name:
            return
        with self._lock:
            if name == "esc" and "esc" not in self._target_keys and self._locked_recording:
                self._locked_recording = False
                self._last_tap_time = 0.0
                self.cancel_requested.emit()
                return
            self._pressed.add(name)
            if self._target_keys and self._target_keys.issubset(self._pressed):
                if not self._combo_active:
                    self._combo_active = True
                    if self._mode == "hold":
                        self.start_requested.emit()
                    elif self._mode == "toggle":
                        self.toggle_requested.emit()
                    elif self._mode == "double_tap":
                        now = time.monotonic()
                        if self._locked_recording:
                            # Single tap while locked stops recording & pastes
                            self._locked_recording = False
                            self._last_tap_time = 0.0
                            self.stop_requested.emit()
                        elif now - self._last_tap_time <= self.DOUBLE_TAP_WINDOW_SEC:
                            # Second tap within window locks & starts listening
                            self._locked_recording = True
                            self._last_tap_time = 0.0
                            self.start_requested.emit()
                        else:
                            self._last_tap_time = now

    def _on_release(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        name = _normalize_key(key)
        if not name:
            return
        with self._lock:
            self._pressed.discard(name)
            if self._combo_active and not self._target_keys.issubset(self._pressed):
                self._combo_active = False
                if self._mode == "hold":
                    self.stop_requested.emit()
