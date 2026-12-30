"""Persistent configuration and dictation history management."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


def get_app_data_dir() -> Path:
    """Return the application data directory for settings and history."""
    base = Path(os.environ.get("APPDATA", Path.home()))
    app_dir = base / "WisprLocal"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


@dataclass
class AppConfig:
    hotkey: str = "ctrl+shift+space"
    recording_mode: str = "double_tap"  # "double_tap", "hold", or "toggle"
    whisper_model: str = "base"  # tiny, base, small, medium, large-v3-turbo
    whisper_device: str = "auto"  # auto, cuda, cpu
    language: str = "auto"  # auto or ISO code like "en", "hi"
    ollama_enabled: bool = True
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:1b"
    cleanup_style: str = "fast"  # fast, chat, notes, clean, concise, email, raw
    auto_paste: bool = True
    restore_clipboard: bool = True
    custom_vocabulary: str = ""
    snippets: str = ""
    smart_spacing: bool = True
    sound_effects: bool = True
    noise_reduction: bool = True
    auto_app_profile: bool = True
    live_preview: bool = True
    show_pill: bool = True
    auto_start: bool = True
    onboarding_done: bool = False
    update_manifest_url: str = "https://raw.githubusercontent.com/mayank725-gif/wispr-local/main/latest.json"
    input_device_index: int | None = None

    @classmethod
    def load(cls) -> AppConfig:
        path = get_app_data_dir() / "config.json"
        if not path.exists():
            cfg = cls()
            cfg.save()
            return cfg
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in data.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        path = get_app_data_dir() / "config.json"
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


@dataclass
class HistoryEntry:
    id: str
    timestamp: str
    raw_text: str
    final_text: str
    duration_sec: float
    whisper_model: str
    ollama_model: str | None = None
    cleanup_style: str = "clean"


class HistoryStore:
    """Manages persistent dictation history in JSON."""

    def __init__(self, max_entries: int = 200) -> None:
        self.path = get_app_data_dir() / "history.json"
        self.max_entries = max_entries
        self.entries: list[HistoryEntry] = self._load()

    def _load(self) -> list[HistoryEntry]:
        if not self.path.exists():
            return []
        try:
            raw: list[dict[str, Any]] = json.loads(self.path.read_text(encoding="utf-8"))
            valid_fields = {f.name for f in HistoryEntry.__dataclass_fields__.values()}
            return [
                HistoryEntry(**{k: v for k, v in item.items() if k in valid_fields})
                for item in raw
            ]
        except Exception:
            return []

    def _save(self) -> None:
        self.path.write_text(
            json.dumps([asdict(e) for e in self.entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def add(
        self,
        raw_text: str,
        final_text: str,
        duration_sec: float,
        whisper_model: str,
        ollama_model: str | None,
        cleanup_style: str,
    ) -> HistoryEntry:
        now = datetime.now()
        entry = HistoryEntry(
            id=now.strftime("%Y%m%d%H%M%S%f"),
            timestamp=now.strftime("%Y-%m-%d %H:%M:%S"),
            raw_text=raw_text,
            final_text=final_text,
            duration_sec=round(duration_sec, 2),
            whisper_model=whisper_model,
            ollama_model=ollama_model,
            cleanup_style=cleanup_style,
        )
        self.entries.insert(0, entry)
        if len(self.entries) > self.max_entries:
            self.entries = self.entries[: self.max_entries]
        self._save()
        return entry

    def delete(self, entry_id: str) -> None:
        self.entries = [e for e in self.entries if e.id != entry_id]
        self._save()

    def clear(self) -> None:
        self.entries = []
        self._save()
