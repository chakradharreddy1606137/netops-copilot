"""Which LLM provider and model the agent uses.

Gemini (free tier) is the default. Anthropic is used when you set
NETOPS_PROVIDER=anthropic, or when ANTHROPIC_API_KEY is the only key present.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv() -> None:
    """Read KEY=value lines from the project's .env (gitignored) without
    overriding variables that are already set in the environment."""
    for path in (PROJECT_ROOT / ".env", Path.cwd() / ".env"):
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.strip().partition("=")
                if sep and key and not key.startswith("#") and value.strip():
                    os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
            return


load_dotenv()

DEFAULT_MODELS = {
    # Stable Flash-Lite: free of charge on the Gemini API free tier, and the model
    # the published eval results come from. gemini-3.8-flash is the larger option.
    "gemini": "gemini-3.5-flash-lite",
    "anthropic": "claude-opus-5-5",
}

# USD per million tokens, used only for the cost shown in the UI and eval report.
# The Gemini free tier is free of charge, so its cost is reported as $0.
PRICES = {
    "gemini": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
    "anthropic": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}


def resolve_provider() -> str:
    explicit = os.environ.get("NETOPS_PROVIDER", "").strip().lower()
    if explicit in DEFAULT_MODELS:
        return explicit
    # A value that isn't shaped like a key (e.g. a pasted command) doesn't count.
    has_claude = os.environ.get("ANTHROPIC_API_KEY", "").startswith("sk-ant-")
    if has_claude and not os.environ.get("GEMINI_API_KEY"):
        return "anthropic"
    return "gemini"


PROVIDER = resolve_provider()
MODEL = os.environ.get("NETOPS_MODEL") or DEFAULT_MODELS[PROVIDER]
EFFORT = os.environ.get("NETOPS_EFFORT", "medium")
# Requests per minute the Gemini adapter paces itself to. Free-tier limits are
# per project and differ by model (see aistudio.google.com/rate-limit); 8 is a
# safe default that stays under them.
GEMINI_RPM = max(1, int(os.environ.get("NETOPS_GEMINI_RPM", "8")))
