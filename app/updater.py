"""Lightweight background auto-updater for Wispr Local."""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests

from app.version import APP_VERSION


@dataclass
class UpdateInfo:
    version: str
    download_url: str
    notes: str = ""


def _parse_version(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in v.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_for_update(manifest_url: str) -> UpdateInfo | None:
    """Fetch JSON manifest and return UpdateInfo if a newer version exists."""
    url = manifest_url.strip()
    if not url:
        return None
    try:
        resp = requests.get(url, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        remote_ver = str(data.get("version", "")).strip()
        dl_url = str(data.get("download_url", "")).strip()
        notes = str(data.get("notes", "")).strip()
        if not remote_ver or not dl_url:
            return None
        if _parse_version(remote_ver) > _parse_version(APP_VERSION):
            return UpdateInfo(version=remote_ver, download_url=dl_url, notes=notes)
    except Exception:
        pass
    return None


def download_and_run_installer(download_url: str) -> Path:
    """Download WisprLocal-Setup.exe to %TEMP% and launch it."""
    dest = Path(tempfile.gettempdir()) / "WisprLocal-Setup-Update.exe"
    with requests.get(download_url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
    subprocess.Popen([str(dest)], cwd=str(dest.parent))
    return dest
