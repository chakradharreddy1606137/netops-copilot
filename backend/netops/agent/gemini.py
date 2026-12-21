"""Gemini provider for the agent loop (google-genai SDK, free tier by default).

Same tools, system prompt, trace and diagnosis as the Claude path. Differences
handled here:
- Tools are sent as function declarations, with automatic function calling
  turned off so our loop (not the SDK) runs every tool.
- The model's content is appended back unchanged every turn, which keeps the
  thought signatures Gemini needs to continue a tool-calling conversation.
- Requests are paced to NETOPS_GEMINI_RPM, and 429s are retried after the delay
  the API asks for. A spent daily quota stops the run with a clear error.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time
from typing import Any

from .. import config
from .agent import EFFORT, MAX_TURNS, NUDGE, SYSTEM_PROMPT, Session
from .tools import TOOLS

MAX_RATE_LIMIT_RETRIES = 6
REFUSAL_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "MODEL_ARMOR"}
RETRY_DELAY = re.compile(r"(?:retryDelay['\"]?\s*[:=]\s*['\"]?|retry in\s+)(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


class DailyQuotaExceeded(RuntimeError):
    """The free tier's requests-per-day quota is used up (resets at midnight Pacific)."""


class Pacer:
    """Spaces requests evenly so the whole process stays under a requests-per-
    minute limit, across threads."""

    def __init__(self, rpm: int):
        self.interval = 60.0 / rpm
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_at)
            self.next_at = start + self.interval
        if start > now:
            time.sleep(start - now)

    def push_back(self, seconds: float) -> None:
        """After a 429, hold every thread off for the delay the API asked for."""
        with self.lock:
            self.next_at = max(self.next_at, time.monotonic() + seconds)


PACER = Pacer(config.GEMINI_RPM)


REQUEST_TIMEOUT_MS = 120_000  # a busy model can otherwise hang a request for minutes


def make_gemini_client() -> Any:
    from google import genai
    from google.genai import types

    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Get a free key at https://aistudio.google.com/apikey and run "
            "scripts/save_key.ps1 (or add GEMINI_API_KEY=... to the project's .env)."
        )
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))


def _schema(node: Any) -> Any:
    """Our tool schemas are written for Claude's strict mode; drop the keyword
    Gemini does not need (missing diagnosis fields are filled in afterwards)."""
    if isinstance(node, dict):
        return {k: _schema(v) for k, v in node.items() if k != "additionalProperties"}
    if isinstance(node, list):
        return [_schema(v) for v in node]
    return node


def _config(types: Any, thinking: bool) -> Any:
    kwargs: dict[str, Any] = dict(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=_schema(t["input_schema"]))
            for t in TOOLS
        ])],
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="AUTO")),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        max_output_tokens=16000,
    )
    if thinking:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=EFFORT.upper())
    return types.GenerateContentConfig(**kwargs)


def retry_delay(exc: Exception, attempt: int) -> float:
    """The delay the API asked for, or exponential backoff (5s, 10s, 20s...)."""
    match = RETRY_DELAY.search(str(exc))
    asked = float(match.group(1)) if match else 0.0
    return max(asked + 1.0, 5.0 * 2**attempt)


def generate(client: Any, model: str, contents: list, cfg: Any) -> Any:
    from google.genai import errors

    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        PACER.wait()
        try:
            return client.models.generate_content(model=model, contents=contents, config=cfg)
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code == 429 and "perday" in str(exc).replace("_", "").lower():
                raise DailyQuotaExceeded(
                    "The Gemini free tier's daily request quota is used up. It resets at midnight Pacific time; "
                    "run the remaining scenarios then with --only."
                ) from exc
            if code in (429, 500, 503) and attempt < MAX_RATE_LIMIT_RETRIES:
                delay = retry_delay(exc, attempt)
                print(f"    [gemini {code}] {'rate limited' if code == 429 else 'server busy'}; "
                      f"retry {attempt + 1}/{MAX_RATE_LIMIT_RETRIES} in {delay:.0f}s", file=sys.stderr, flush=True)
                PACER.push_back(delay)
                continue
            raise
        except Exception as exc:  # network timeouts surface as the HTTP library's own exception types
            if "timeout" not in type(exc).__name__.lower() or attempt >= MAX_RATE_LIMIT_RETRIES:
                raise
            delay = 5.0 * 2**attempt
            print(f"    [gemini timeout] no answer in {REQUEST_TIMEOUT_MS // 1000}s; "
                  f"retry {attempt + 1}/{MAX_RATE_LIMIT_RETRIES} in {delay:.0f}s", file=sys.stderr, flush=True)
            PACER.push_back(delay)
    raise AssertionError("unreachable")


class _GeminiUsage:
    def __init__(self, meta: Any):
        meta = meta or object()
        self.input_tokens = getattr(meta, "prompt_token_count", 0) or 0
        self.output_tokens = (getattr(meta, "candidates_token_count", 0) or 0) + (getattr(meta, "thoughts_token_count", 0) or 0)
        self.cache_read_input_tokens = getattr(meta, "cached_content_token_count", 0) or 0
        self.cache_creation_input_tokens = 0


def run_gemini_loop(problem: str, client: Any, model: str, session: Session) -> None:
    from google.genai import errors, types

    result = session.result
    contents: list = [types.Content(role="user", parts=[types.Part(text=problem)])]
    cfg = _config(types, thinking=True)
    nudged = False
    call_counter = 0
    try:
        for _ in range(MAX_TURNS):
            result.turns += 1
            try:
                response = generate(client, model, contents, cfg)
            except errors.APIError as exc:
                # Some models take no thinking level; retry once without it.
                if getattr(exc, "code", None) == 400 and "thinking" in str(exc).lower() and cfg.thinking_config:
                    cfg = _config(types, thinking=False)
                    response = generate(client, model, contents, cfg)
                else:
                    raise
            result.usage.add(_GeminiUsage(response.usage_metadata))
            if getattr(response, "model_version", None):
                result.model = response.model_version

            feedback = getattr(response, "prompt_feedback", None)
            if feedback is not None and getattr(feedback, "block_reason", None):
                result.status = "refused"
                session.record({"type": "error", "text": "The model declined this request."})
                return
            if not response.candidates:
                result.status, result.error = "error", "The model returned no candidates"
                return
            candidate = response.candidates[0]
            reason = getattr(candidate.finish_reason, "value", candidate.finish_reason) or ""
            if reason in REFUSAL_REASONS:
                result.status = "refused"
                session.record({"type": "error", "text": "The model declined this request."})
                return
            if reason == "MAX_TOKENS":
                result.status, result.error = "error", "Response hit max_output_tokens"
                return

            content = candidate.content
            calls = []
            if content is not None and content.parts:
                contents.append(content)  # unchanged: keeps thought signatures
                for part in content.parts:
                    if part.function_call is not None:
                        call_counter += 1
                        fc = part.function_call
                        calls.append((fc.id or f"call_{call_counter}", fc.name, dict(fc.args or {})))
                    elif part.text and part.text.strip() and not part.thought:
                        session.record({"type": "text", "text": part.text})

            if not calls:
                if nudged:
                    return
                nudged = True
                hint = "Your last function call was malformed. " if reason == "MALFORMED_FUNCTION_CALL" else ""
                contents.append(types.Content(role="user", parts=[types.Part(text=hint + NUDGE)]))
                continue

            results, submitted = session.handle_calls(calls)
            if submitted is not None:
                result.status, result.diagnosis = "diagnosed", submitted
                return
            contents.append(types.Content(role="user", parts=[
                types.Part.from_function_response(
                    name=name, id=None if cid.startswith("call_") else cid,
                    response={"error": out} if err else {"output": out},
                )
                for cid, name, out, err in results
            ]))
    except DailyQuotaExceeded as exc:
        result.status, result.error = "error", str(exc)
    except errors.APIError as exc:
        code = getattr(exc, "code", None)
        msg = getattr(exc, "message", None) or str(exc)
        if code in (401, 403) or "api key not valid" in str(exc).lower():
            result.status, result.error = "error", f"Authentication failed: {msg}"
        elif code == 429:
            result.status, result.error = "error", f"Rate limited after {MAX_RATE_LIMIT_RETRIES} retries: {msg}"
        else:
            result.status, result.error = "error", f"API error {code}: {msg}"
    except (OSError, RuntimeError) as exc:
        result.status, result.error = "error", f"Could not reach the API: {exc}"
