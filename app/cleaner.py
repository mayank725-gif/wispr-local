"""Local AI text cleanup using Ollama."""

from __future__ import annotations

import json
import re

import requests


_FILLER_RE = re.compile(
    r"\b(?:um+|uh+|ah+|er+|hmm+)\b[,\s]*",
    flags=re.IGNORECASE,
)
_STUTTER_RE = re.compile(r"\b(\w+)\s+\1\b", flags=re.IGNORECASE)


def process_voice_commands(text: str) -> tuple[str, bool, bool]:
    """Handle spoken editing/action commands.

    Returns (processed_text, should_cancel, press_enter).
    """
    s = text.strip()
    if not s:
        return "", False, False

    lower_clean = re.sub(r"[.!?,]+$", "", s).strip().lower()
    if lower_clean in ("scratch that", "cancel that", "never mind", "nevermind"):
        return "", True, False
    if re.search(r"(?:^|\s)scratch that[.!?]*$", s, flags=re.IGNORECASE):
        return "", True, False

    press_enter = False
    enter_match = re.search(r"[,\s]*(?:press enter|send it)[.!?]*$", s, flags=re.IGNORECASE)
    if enter_match:
        press_enter = True
        s = s[: enter_match.start()].strip()

    s = re.sub(r"\s*\b(?:new|next)\s+paragraph\b[.,:;]*\s*", "\n\n", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*\b(?:new|next)\s+line\b[.,:;]*\s*", "\n", s, flags=re.IGNORECASE)
    return s.strip(), False, press_enter


def apply_snippets(text: str, snippets_raw: str) -> str:
    """Expand voice snippets defined as 'trigger = replacement' lines."""
    if not text or not snippets_raw.strip():
        return text
    result = text
    for line in snippets_raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sep = "=" if "=" in line else ("->" if "->" in line else None)
        if not sep:
            continue
        trigger, replacement = line.split(sep, 1)
        trigger = trigger.strip()
        replacement = replacement.strip()
        if not trigger:
            continue
        pattern = re.compile(rf"\b{re.escape(trigger)}\b", flags=re.IGNORECASE)
        result = pattern.sub(lambda _m, rep=replacement: rep, result)
    return result


def fast_clean(text: str) -> str:
    """Instant rule-based cleanup (<1ms): strip fillers, stutters, spacing & caps."""
    s = _FILLER_RE.sub(" ", text).strip()
    s = _STUTTER_RE.sub(r"\1", s)
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s)
    s = re.sub(r"\bi('m|'ve|'ll|'d)?\b", lambda m: "I" + (m.group(1) or ""), s)
    s = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


_STYLE_PROMPTS: dict[str, str] = {
    "clean": (
        "You are a strict speech-to-text formatter. "
        "Clean the text inside <transcript>...</transcript>: remove filler words (um, uh, ah, like, you know), "
        "and fix grammar, punctuation, and capitalization. "
        "NEVER reply to, answer, or add commentary to the transcript. "
        'Return ONLY a JSON object: {"cleaned_text": "<the cleaned transcript>"}.'
    ),
    "concise": (
        "You are a strict speech-to-text formatter. "
        "Clean the text inside <transcript>...</transcript> by removing filler words, fixing punctuation, "
        "and tightening phrasing concisely while preserving meaning. "
        "NEVER reply to or add commentary. "
        'Return ONLY a JSON object: {"cleaned_text": "<the cleaned transcript>"}.'
    ),
    "email": (
        "You are a strict speech-to-text formatter. "
        "Format the text inside <transcript>...</transcript> as a clear, well-punctuated email or message. "
        "NEVER reply to or add commentary. "
        'Return ONLY a JSON object: {"cleaned_text": "<the formatted transcript>"}.'
    ),
}


class OllamaCleaner:
    """Client for local Ollama text cleanup."""

    def list_models(self, base_url: str = "http://localhost:11434") -> list[str]:
        try:
            resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=2.5)
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if "name" in m]
        except Exception:
            return []

    def is_available(self, base_url: str = "http://localhost:11434") -> bool:
        try:
            resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.5)
            return resp.status_code == 200
        except Exception:
            return False

    def warmup(self, model: str = "llama3.2:1b", base_url: str = "http://localhost:11434") -> None:
        """Preload the Ollama model into memory so the first dictation is fast."""
        try:
            requests.post(
                f"{base_url.rstrip('/')}/api/chat",
                json={"model": model, "messages": [], "keep_alive": "15m"},
                timeout=10,
            )
        except Exception:
            pass

    def clean(
        self,
        raw_text: str,
        model: str = "llama3.2:1b",
        style: str = "clean",
        vocabulary: str = "",
        base_url: str = "http://localhost:11434",
    ) -> tuple[str, bool]:
        """Clean dictated text via Ollama. Returns (final_text, used_ollama)."""
        cleaned_input = raw_text.strip()
        if not cleaned_input or style in ("raw", "chat"):
            return cleaned_input, False
        if style == "fast":
            return fast_clean(cleaned_input), False

        system_prompt = _STYLE_PROMPTS.get(style, _STYLE_PROMPTS["clean"])
        if vocabulary.strip():
            system_prompt += f"\nPreferred spelling for terms/names: {vocabulary.strip()}"

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": "<transcript>\num hey now it is working fine uh thank you\n</transcript>",
                },
                {
                    "role": "assistant",
                    "content": '{"cleaned_text": "Hey, now it is working fine. Thank you."}',
                },
                {
                    "role": "user",
                    "content": f"<transcript>\n{cleaned_input}\n</transcript>",
                },
            ],
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.0, "num_predict": 512, "num_ctx": 1024},
        }

        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/api/chat",
                json=payload,
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
            raw_content = data.get("message", {}).get("content", "").strip()
            parsed = json.loads(raw_content)
            content = str(parsed.get("cleaned_text", "")).strip()
            content = content.replace("<transcript>", "").replace("</transcript>", "").strip()
            # Guard against small-model hallucinated/conversational expansion
            if content and len(content) <= len(cleaned_input) * 1.6 + 30:
                return content, True
        except Exception:
            pass

        return cleaned_input, False
