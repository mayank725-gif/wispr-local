"""Lightweight pure-NumPy background noise reduction for 16 kHz speech."""

from __future__ import annotations

import numpy as np


def reduce_noise(audio: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """Apply high-pass rumble removal, spectral noise gating, and gentle normalization."""
    if audio.size < 512:
        return audio

    x = audio.astype(np.float32, copy=True)

    # 1. Remove DC offset
    x -= float(np.mean(x))

    # 2. Spectral high-pass (< 85 Hz) + stationary noise-floor gating via STFT
    win_len = 512
    hop = 256
    if x.size < win_len:
        return x

    pad_len = (hop - (x.size - win_len) % hop) % hop
    if pad_len:
        x_padded = np.pad(x, (0, pad_len))
    else:
        x_padded = x

    num_frames = 1 + (x_padded.size - win_len) // hop
    window = np.hanning(win_len).astype(np.float32)

    frames = np.lib.stride_tricks.as_strided(
        x_padded,
        shape=(num_frames, win_len),
        strides=(x_padded.strides[0] * hop, x_padded.strides[0]),
    ).copy()
    frames *= window

    spec = np.fft.rfft(frames, axis=1)
    mag = np.abs(spec)
    phase = np.angle(spec)

    freqs = np.fft.rfftfreq(win_len, d=1.0 / sample_rate)
    hp_mask = (freqs >= 85.0).astype(np.float32)

    # Estimate stationary noise spectrum from the quietest 20% of frames
    frame_energy = np.mean(mag * mag, axis=1)
    k = max(1, int(num_frames * 0.20))
    quiet_idx = np.argpartition(frame_energy, k - 1)[:k]
    noise_profile = np.mean(mag[quiet_idx], axis=0, keepdims=True)

    # Soft Wiener-like spectral gate (preserves speech naturalness)
    over_sub = 1.45
    floor_gain = 0.12
    gain = np.maximum(floor_gain, 1.0 - (over_sub * noise_profile) / (mag + 1e-8))
    gain *= hp_mask[None, :]

    clean_spec = (mag * gain) * np.exp(1j * phase)
    clean_frames = np.fft.irfft(clean_spec, n=win_len, axis=1).astype(np.float32)
    clean_frames *= window

    out = np.zeros_like(x_padded)
    norm = np.zeros_like(x_padded)
    win_sq = window * window
    for i in range(num_frames):
        start = i * hop
        out[start : start + win_len] += clean_frames[i]
        norm[start : start + win_len] += win_sq

    out = np.where(norm > 1e-6, out / norm, out)[: audio.size]

    # 3. Gentle peak normalization if speech is quiet (avoid boosting pure silence)
    peak = float(np.max(np.abs(out)))
    if 0.015 < peak < 0.45:
        out *= min(3.0, 0.65 / peak)

    return np.clip(out, -1.0, 1.0).astype(np.float32, copy=False)
