"""Subtle non-blocking audio chimes for recording start, stop, and cancel."""

from __future__ import annotations

import threading
import numpy as np
import sounddevice as sd


_SR = 24000


def _tone(freq: float, duration_ms: int, volume: float = 0.07) -> np.ndarray:
    n = int(_SR * (duration_ms / 1000.0))
    t = np.linspace(0, duration_ms / 1000.0, n, endpoint=False, dtype=np.float32)
    wave = np.sin(2.0 * np.pi * freq * t) * volume
    fade = min(n // 4, int(_SR * 0.01))
    if fade > 0:
        env = np.ones(n, dtype=np.float32)
        env[:fade] = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        env[-fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)
        wave *= env
    return wave


def _play_async(samples: np.ndarray) -> None:
    def _run() -> None:
        try:
            sd.play(samples, samplerate=_SR, blocking=False)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def play_start() -> None:
    _play_async(np.concatenate([_tone(523.25, 55, 0.07), _tone(659.25, 70, 0.07)]))


def play_stop() -> None:
    _play_async(np.concatenate([_tone(587.33, 50, 0.06), _tone(440.0, 65, 0.06)]))


def play_cancel() -> None:
    _play_async(_tone(329.63, 80, 0.06))
