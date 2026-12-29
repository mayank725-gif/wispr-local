# Wispr Local

100% offline AI voice dictation for Windows powered by **faster-whisper** and **Ollama**.

## Features
- **Global Hotkey:** Hold-to-Talk (Push-to-Talk) or Toggle mode from any app (default: `Ctrl+Shift+Space`).
- **Floating Waveform Pill:** Always-on-top translucent indicator that reacts to your mic without stealing window focus.
- **Local Speech-to-Text:** `faster-whisper` with automatic CUDA GPU acceleration and CPU fallback.
- **Local AI Cleanup:** Ollama post-processing (`clean`, `concise`, `email`, or `raw`) with custom vocabulary support.
- **Auto-Paste:** Pastes cleaned text directly into the active window and optionally restores your previous clipboard.
- **Dashboard & System Tray:** Searchable dictation history, live settings, and background tray icon.

## Quick Start
```powershell
.\.venv\Scripts\python.exe main.py
```
Or double-click `run.bat`.
