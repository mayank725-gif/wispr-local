"""Lightweight 2-speaker acoustic diarization & conversation note formatter."""

from __future__ import annotations

import numpy as np


def _estimate_pitch(chunk: np.ndarray, sr: int = 16000) -> float:
    """Estimate fundamental frequency (Hz) via normalized autocorrelation."""
    if chunk.size < 400:
        return 0.0
    frame = chunk[: min(chunk.size, 2048)].astype(np.float32)
    frame -= float(np.mean(frame))
    energy = float(np.dot(frame, frame))
    if energy < 1e-5:
        return 0.0
    corr = np.correlate(frame, frame, mode="full")[frame.size - 1 :]
    min_lag = sr // 320  # 320 Hz
    max_lag = min(corr.size - 1, sr // 75)  # 75 Hz
    if max_lag <= min_lag:
        return 0.0
    peak_lag = min_lag + int(np.argmax(corr[min_lag:max_lag]))
    if corr[peak_lag] < 0.25 * corr[0]:
        return 0.0
    return float(sr) / float(peak_lag)


def _voice_signature(chunk: np.ndarray, sr: int = 16000) -> np.ndarray | None:
    """Compute a normalized spectral + pitch voice signature for a speech segment."""
    if chunk.size < int(0.25 * sr):
        return None
    spec = np.abs(np.fft.rfft(chunk * np.hanning(chunk.size).astype(np.float32)))
    freqs = np.fft.rfftfreq(chunk.size, d=1.0 / sr)

    band_edges = [100, 220, 400, 650, 1000, 1500, 2200, 3000, 4000]
    bands: list[float] = []
    for lo, hi in zip(band_edges[:-1], band_edges[1:]):
        mask = (freqs >= lo) & (freqs < hi)
        val = float(np.mean(spec[mask])) if np.any(mask) else 0.0
        bands.append(float(np.log1p(val * 100.0)))

    band_vec = np.array(bands, dtype=np.float32)
    norm = float(np.linalg.norm(band_vec))
    if norm > 1e-6:
        band_vec /= norm

    voice_mask = (freqs >= 85) & (freqs <= 4000)
    v_spec = spec[voice_mask]
    v_freqs = freqs[voice_mask]
    centroid = (
        float(np.sum(v_freqs * v_spec) / (np.sum(v_spec) + 1e-8)) / 4000.0
        if v_spec.size
        else 0.0
    )
    pitch = _estimate_pitch(chunk, sr) / 320.0

    feat = np.concatenate([band_vec, np.array([centroid, pitch], dtype=np.float32)])
    f_norm = float(np.linalg.norm(feat))
    return feat / f_norm if f_norm > 1e-6 else None


def _cosine_dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(1.0 - np.clip(np.dot(a, b), -1.0, 1.0))


def diarize_two_speakers(
    audio: np.ndarray,
    segments: list[tuple[float, float, str]],
    sr: int = 16000,
) -> list[tuple[str, str]]:
    """Group Whisper (start, end, text) segments into Speaker 1 / Speaker 2 turns."""
    clean_segs = [(s, e, t.strip()) for s, e, t in segments if t.strip()]
    if not clean_segs:
        return []
    if len(clean_segs) == 1:
        return [("Speaker 1", clean_segs[0][2])]

    sigs: list[np.ndarray | None] = []
    for start, end, _text in clean_segs:
        i0 = max(0, int(start * sr))
        i1 = min(audio.size, int(end * sr))
        sigs.append(_voice_signature(audio[i0:i1], sr))

    valid_idx = [i for i, sg in enumerate(sigs) if sg is not None]
    if len(valid_idx) < 2:
        merged = " ".join(t for _, _, t in clean_segs)
        return [("Speaker 1", merged)]

    # Find the two most acoustically distant segments
    max_dist = 0.0
    pair = (valid_idx[0], valid_idx[1])
    for a_pos in range(len(valid_idx)):
        for b_pos in range(a_pos + 1, len(valid_idx)):
            ia, ib = valid_idx[a_pos], valid_idx[b_pos]
            d = _cosine_dist(sigs[ia], sigs[ib])  # type: ignore[arg-type]
            if d > max_dist:
                max_dist = d
                pair = (ia, ib)

    # If voices are acoustically very similar, keep as a single speaker
    if max_dist < 0.035:
        merged = " ".join(t for _, _, t in clean_segs)
        return [("Speaker 1", merged)]

    # 2-means clustering seeded with the most distant pair
    c0 = sigs[pair[0]].copy()  # type: ignore[union-attr]
    c1 = sigs[pair[1]].copy()  # type: ignore[union-attr]
    labels = [0] * len(clean_segs)
    for _ in range(6):
        for i in valid_idx:
            d0 = _cosine_dist(sigs[i], c0)  # type: ignore[arg-type]
            d1 = _cosine_dist(sigs[i], c1)  # type: ignore[arg-type]
            labels[i] = 0 if d0 <= d1 else 1
        g0 = [sigs[i] for i in valid_idx if labels[i] == 0]
        g1 = [sigs[i] for i in valid_idx if labels[i] == 1]
        if g0:
            m0 = np.mean(g0, axis=0)
            c0 = m0 / (np.linalg.norm(m0) + 1e-8)
        if g1:
            m1 = np.mean(g1, axis=0)
            c1 = m1 / (np.linalg.norm(m1) + 1e-8)

    # Fill any short/unvoiced segments with nearest neighbor label
    last_lbl = labels[valid_idx[0]]
    for i in range(len(clean_segs)):
        if sigs[i] is None:
            labels[i] = last_lbl
        else:
            last_lbl = labels[i]

    # Ensure first speaker is always "Speaker 1"
    first_lbl = labels[0]
    speaker_map = {first_lbl: "Speaker 1", 1 - first_lbl: "Speaker 2"}

    turns: list[tuple[str, str]] = []
    for i, (_s, _e, text) in enumerate(clean_segs):
        spk = speaker_map[labels[i]]
        if turns and turns[-1][0] == spk:
            turns[-1] = (spk, f"{turns[-1][1]} {text}")
        else:
            turns.append((spk, text))
    return turns


def format_conversation_notes(turns: list[tuple[str, str]]) -> str:
    """Format diarized turns into clean meeting/conversation notes."""
    return "\n".join(f"{spk}: {text}" for spk, text in turns if text.strip())
