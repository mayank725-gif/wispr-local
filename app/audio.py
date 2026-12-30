"""Microphone audio capture at 16 kHz mono float32 for Whisper."""

from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd


SAMPLE_RATE = 16000


def list_input_devices() -> list[tuple[int, str]]:
    """Return available audio input devices as (index, name) pairs."""
    devices: list[tuple[int, str]] = []
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                devices.append((idx, str(dev.get("name", f"Device {idx}"))))
    except Exception:
        pass
    return devices


class AudioRecorder:
    """Thread-safe 16 kHz mono audio recorder with live RMS level callbacks."""

    def __init__(self, on_level: Callable[[float], None] | None = None) -> None:
        self.on_level = on_level
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._start_time = 0.0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self, device_index: int | None = None) -> None:
        with self._lock:
            if self._recording:
                return
            self._chunks = []
            self._start_time = time.monotonic()
            self._recording = True

            def _callback(indata: np.ndarray, frames: int, time_info: object, status: object) -> None:
                if not self._recording:
                    return
                chunk = indata[:, 0].copy()
                self._chunks.append(chunk)
                if self.on_level is not None:
                    rms = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size else 0.0
                    # Boost quiet mic levels into a responsive 0..1 range for the pill UI
                    level = min(1.0, rms * 14.0)
                    self.on_level(level)

            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=512,
                device=device_index,
                callback=_callback,
            )
            self._stream.start()

    def snapshot(self) -> np.ndarray:
        """Return a copy of the audio recorded so far without stopping the stream."""
        with self._lock:
            if not self._recording or not self._chunks:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._chunks).astype(np.float32, copy=False)

    def stop(self) -> tuple[np.ndarray, float]:
        with self._lock:
            if not self._recording:
                return np.zeros(0, dtype=np.float32), 0.0
            self._recording = False
            stream = self._stream
            self._stream = None
            duration = max(0.0, time.monotonic() - self._start_time)

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32), duration
            audio = np.concatenate(self._chunks).astype(np.float32, copy=False)
            self._chunks = []
        return audio, duration
