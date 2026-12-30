"""Active Windows foreground application detection for per-app dictation profiles."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path


def get_foreground_app() -> tuple[str, str]:
    """Return (process_exe_lower, window_title_lower) on Windows."""
    if sys.platform != "win32":
        return "", ""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "", ""

        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.lower()

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if pid.value:
            handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                try:
                    buf = ctypes.create_unicode_buffer(260)
                    size = ctypes.c_ulong(260)
                    if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                        proc_name = Path(buf.value).name.lower()
                finally:
                    kernel32.CloseHandle(handle)
        return proc_name, title
    except Exception:
        return "", ""


def resolve_app_profile(
    default_style: str, default_vocab: str, ollama_enabled: bool
) -> tuple[str, str, str]:
    """Return (effective_style, effective_vocab, profile_label) for the active app."""
    proc, title = get_foreground_app()

    code_apps = ("code.exe", "cursor.exe", "pycharm64.exe", "idea64.exe", "devenv.exe", "windowsterminal.exe")
    if proc in code_apps:
        extra = "API, JSON, GitHub, Python, TypeScript, async, localhost, CLI"
        vocab = f"{default_vocab}, {extra}".strip(", ") if default_vocab else extra
        return ("fast" if default_style != "raw" else "raw"), vocab, "Code"

    email_apps = ("outlook.exe", "olk.exe", "thunderbird.exe", "hxmail.exe")
    if proc in email_apps or any(k in title for k in ("gmail", "outlook", "compose", "inbox")):
        style = "email" if (ollama_enabled and default_style not in ("raw", "fast")) else default_style
        return style, default_vocab, "Email"

    chat_apps = ("whatsapp.exe", "discord.exe", "slack.exe", "ms-teams.exe", "telegram.exe")
    if proc in chat_apps or any(k in title for k in ("whatsapp", "discord", "slack")):
        return ("fast" if default_style == "email" else default_style), default_vocab, "Chat"

    return default_style, default_vocab, ""
