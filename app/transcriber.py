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

from app.denoise import reduce_noise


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
        denoise: bool = True,
    ) -> Tuple[str, str]:
        """Transcribe 16 kHz mono float32 audio. Returns (text, active_device)."""
        segs, dev, _clean = self.transcribe_segments(
            audio=audio,
            model_name=model_name,
            device_pref=device_pref,
            language=language,
            vocabulary=vocabulary,
            denoise=denoise,
        )
        text = " ".join(t for _s, _e, t in segs if t).strip()
        return text, dev

    def transcribe_segments(
        self,
        audio: np.ndarray,
        model_name: str = "base",
        device_pref: str = "auto",
        language: str = "auto",
        vocabulary: str = "",
        denoise: bool = True,
    ) -> Tuple[list[tuple[float, float, str]], str, np.ndarray]:
        """Transcribe audio and return ([(start, end, text), ...], active_device, clean_audio)."""
        if audio.size < 1600:  # < 0.1s
            return [], self.active_device, audio

        clean_audio = reduce_noise(audio) if denoise else audio

        with self._lock:
            model = self._get_model(model_name, device_pref)
            lang_arg = None if not language or language == "auto" else language
            prompt = (
                f"Vocabulary and names: {vocabulary.strip()}"
                if vocabulary.strip()
                else None
            )

            def _run(m: WhisperModel) -> list[tuple[float, float, str]]:
                segments, _info = m.transcribe(
                    clean_audio,
                    language=lang_arg,
                    task="transcribe",
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.52,
                        "min_speech_duration_ms": 180,
                        "min_silence_duration_ms": 400,
                        "speech_pad_ms": 250,
                    },
                    condition_on_previous_text=False,
                    initial_prompt=prompt,
                    beam_size=5 if self.active_device == "cuda" else 1,
                )
                return [
                    (float(seg.start), float(seg.end), seg.text.strip())
                    for seg in segments
                    if seg.text.strip()
                ]

            try:
                return _run(model), self.active_device, clean_audio
            except RuntimeError as exc:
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
                    return _run(model), self.active_device, clean_audio
                raise exc
