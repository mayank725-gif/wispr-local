"""Local speech-to-text transcription using faster-whisper."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path
from typing import Tuple

import numpy as np
from faster_whisper import WhisperModel


def _register_nvidia_dlls() -> None:
    """Register pip-installed NVIDIA CUDA/cuDNN bin directories on Windows."""
    if sys.platform != "win32":
        return
    nvidia_dir = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not nvidia_dir.is_dir():
        return
    for bin_dir in nvidia_dir.glob("*/bin"):
        if bin_dir.is_dir():
            try:
                os.add_dll_directory(str(bin_dir))
            except Exception:
                pass
            bin_str = str(bin_dir)
            if bin_str not in os.environ.get("PATH", ""):
                os.environ["PATH"] = bin_str + os.pathsep + os.environ.get("PATH", "")


_register_nvidia_dlls()


def _cuda_runtime_available() -> bool:
    """Check if CUDA cuBLAS DLL is actually loadable before touching ctranslate2 CUDA."""
    if sys.platform == "win32":
        try:
            ctypes.WinDLL("cublas64_12.dll")
            return True
        except OSError:
            return False
    return True


class WhisperTranscriber:
    """Lazy-loading, thread-safe wrapper around faster-whisper."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: WhisperModel | None = None
        self._loaded_key: tuple[str, str] | None = None
        self.active_device: str = "cpu"

    def _get_model(self, model_name: str, device_pref: str) -> WhisperModel:
        key = (model_name, device_pref)
        if self._model is not None and self._loaded_key == key:
            return self._model

        if device_pref == "cuda" or (device_pref == "auto" and _cuda_runtime_available()):
            try:
                model = WhisperModel(model_name, device="cuda", compute_type="float16")
                self._model = model
                self._loaded_key = key
                self.active_device = "cuda"
                return model
            except Exception:
                pass

        model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=max(2, min(8, os.cpu_count() or 4)),
        )
        self._model = model
        self._loaded_key = key
        self.active_device = "cpu"
        return model

    def preload(self, model_name: str, device_pref: str = "auto") -> str:
        with self._lock:
            self._get_model(model_name, device_pref)
            return self.active_device

    def transcribe(
        self,
        audio: np.ndarray,
        model_name: str = "base",
        device_pref: str = "auto",
        language: str = "auto",
        vocabulary: str = "",
    ) -> Tuple[str, str]:
        """Transcribe 16 kHz mono float32 audio. Returns (text, active_device)."""
        if audio.size < 1600:  # < 0.1s
            return "", self.active_device

        with self._lock:
            model = self._get_model(model_name, device_pref)
            lang_arg = None if not language or language == "auto" else language
            prompt = (
                f"Vocabulary and names: {vocabulary.strip()}"
                if vocabulary.strip()
                else None
            )

            def _run(m: WhisperModel) -> str:
                segments, _info = m.transcribe(
                    audio,
                    language=lang_arg,
                    vad_filter=True,
                    vad_parameters={
                        "min_silence_duration_ms": 500,
                        "speech_pad_ms": 300,
                    },
                    condition_on_previous_text=False,
                    initial_prompt=prompt,
                    beam_size=5 if self.active_device == "cuda" else 1,
                )
                return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

            try:
                return _run(model), self.active_device
            except RuntimeError as exc:
                # Windows CUDA runtime DLLs (e.g. cublas64_12.dll) may be missing even if
                # WhisperModel.__init__ succeeded; fall back cleanly to CPU int8.
                if self.active_device == "cuda" and device_pref in ("auto", "cuda"):
                    model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=max(2, min(8, os.cpu_count() or 4)),
        )
                    self._model = model
                    self._loaded_key = (model_name, "cpu")
                    self.active_device = "cpu"
                    return _run(model), self.active_device
                raise exc
