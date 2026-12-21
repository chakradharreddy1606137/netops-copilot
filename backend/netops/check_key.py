"""Checks the configured API key with a free call and says what to do next.

    python -m netops.check_key                 # the provider the app would use
    python -m netops.check_key --provider gemini

Never prints the key itself.
"""

from __future__ import annotations

import argparse
import os
import sys

from . import config

KEYS = {
    "gemini": ("GEMINI_API_KEY", "AIza", "https://aistudio.google.com/apikey (free, no card needed)"),
    "anthropic": ("ANTHROPIC_API_KEY", "sk-ant-", "https://console.anthropic.com > API Keys (paid credits)"),
}


def check(provider: str) -> bool:
    name, prefix, where = KEYS[provider]
    key = os.environ.get(name, "")
    if not key:
        print(f"{name} is not set. Get a key at {where},")
        print("then run:  .\\scripts\\save_key.ps1" + ("" if provider == "gemini" else " -Provider anthropic"))
        return False
    if key.startswith("&") or ".ps1" in key or " " in key or len(key) < 20:
        print(f"{name} is set but is not a key ({len(key)} characters; it looks like a pasted command).")
        print(f"Copy the key from {where} and run .\\scripts\\save_key.ps1 again.")
        return False
    if not key.startswith(prefix):
        print(f"Note: {provider} keys usually start with '{prefix}'; checking this one anyway.")

    model = config.MODEL if provider == config.PROVIDER else config.DEFAULT_MODELS[provider]
    try:
        if provider == "gemini":
            from .agent.gemini import make_gemini_client

            client = make_gemini_client()  # keep a reference: a temporary client is closed mid-request
            n = client.models.count_tokens(model=model, contents="hi").total_tokens
        else:
            import anthropic

            n = anthropic.Anthropic().messages.count_tokens(model=model, messages=[{"role": "user", "content": "hi"}]).input_tokens
    except Exception as exc:  # report any failure in plain words
        text = str(exc)
        if "API key not valid" in text or "401" in text or "403" in text or "authentication" in text.lower():
            print(f"KEY REJECTED: {provider} says this key is not valid. Create a new one at {where}.")
        elif "404" in text or "not found" in text.lower():
            print(f"KEY OK, but model '{model}' was not found. Set NETOPS_MODEL in .env to a model your key can use.")
        else:
            print(f"Could not check the key: {type(exc).__name__}: {text[:300]}")
        return False
    print(f"KEY OK: {provider} accepted it (free token count on {model} = {n}).")
    if provider != config.PROVIDER:
        print(f"Note: the app currently uses {config.PROVIDER}; set NETOPS_PROVIDER={provider} in .env to switch.")
    return True


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", choices=sorted(KEYS), default=config.PROVIDER)
    args = p.parse_args(argv)
    print(f"Provider: {args.provider}")
    return 0 if check(args.provider) else 1


if __name__ == "__main__":
    sys.exit(main())
