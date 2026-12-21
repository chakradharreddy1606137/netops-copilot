"""The diagnosis agent: a manual tool-use loop over a chat model with tools.

A manual loop (rather than an SDK tool runner) keeps three things in our
hands: every step is recorded for the UI and the audit log, the run stops the
moment the agent submits its diagnosis, and nothing the model proposes is
executed without a person approving it.

Two providers share everything here except the API call itself: Gemini (the
default, free tier, in gemini.py) and Claude (below). Both use the same tools,
system prompt, step trace, diagnosis format and result object.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import config
from ..lab.drivers import Driver
from ..rag.store import RunbookStore
from .tools import TOOLS, ToolExecutor

PROVIDER = config.PROVIDER
MODEL = config.MODEL
EFFORT = config.EFFORT
MAX_TURNS = 25
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NUDGE = "Call submit_diagnosis now with what you have found."

SYSTEM_PROMPT = """You are NetOps Copilot, an on-call network engineer's assistant for a Cisco IOS network running OSPF.

An engineer reports a problem. Investigate it with read-only show commands, find the root cause, and propose the smallest safe fix.

How to work:
- Start with list_devices, then check OSPF neighbors on every router so you know which adjacency is broken. Redundant paths can hide a broken link, so compare against the topology rather than trusting reachability alone.
- Narrow down by checking layers in order: interface state and errors, addressing, passive interfaces, ACLs, hello parameters (area, timers, authentication), MTU. Look at both ends of the broken link.
- Before you decide which end of a mismatch is wrong, search the runbooks for the network standards. Fix the end that violates the standards, never the end that follows them.
- Use show logging: router logs often name the exact problem.
- You cannot change anything. Put the exact IOS configuration lines in submit_diagnosis; an engineer approves them before they are applied.
- Physical faults (CRC errors, flapping) need a physical action, not a configuration workaround. In that case propose no configuration change.
- Several faults can exist at once. Report every root cause you find.
- When you are done, call submit_diagnosis exactly once. Do not end your turn without calling it."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    provider: str = PROVIDER

    def add(self, u: Any) -> None:
        self.input_tokens += getattr(u, "input_tokens", 0) or 0
        self.output_tokens += getattr(u, "output_tokens", 0) or 0
        self.cache_read_input_tokens += getattr(u, "cache_read_input_tokens", 0) or 0
        self.cache_creation_input_tokens += getattr(u, "cache_creation_input_tokens", 0) or 0

    @property
    def cost_usd(self) -> float:
        price = config.PRICES[self.provider]
        return (
            self.input_tokens * price["input"]
            + self.output_tokens * price["output"]
            + self.cache_read_input_tokens * price["cache_read"]
            + self.cache_creation_input_tokens * price["cache_write"]
        ) / 1_000_000

    def to_dict(self) -> dict:
        return {**self.__dict__, "cost_usd": round(self.cost_usd, 4)}


@dataclass
class AgentResult:
    status: str  # "diagnosed", "no_diagnosis", "refused", "error"
    diagnosis: dict | None
    trace: list[dict] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    tool_calls: int = 0
    turns: int = 0
    latency_s: float = 0.0
    model: str = MODEL
    provider: str = PROVIDER
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "diagnosis": self.diagnosis,
            "trace": self.trace,
            "usage": self.usage.to_dict(),
            "tool_calls": self.tool_calls,
            "turns": self.turns,
            "latency_s": round(self.latency_s, 2),
            "model": self.model,
            "provider": self.provider,
            "error": self.error,
        }


DIAGNOSIS_DEFAULTS = {
    "summary": "",
    "findings": [],
    "proposed_changes": [],
    "physical_actions": [],
    "runbooks_used": [],
    "confidence": "low",
}


def normalize_diagnosis(args: dict) -> dict:
    """Fill any field the model left out, so grading and the UI always see the
    full shape. (Claude's strict tool schema already guarantees it; Gemini's
    function calling does not.)"""
    out = {**DIAGNOSIS_DEFAULTS, **{k: v for k, v in args.items() if v is not None}}
    out["findings"] = [
        {"category": "", "device": "", "interface": "", "evidence": "", **(f if isinstance(f, dict) else {})}
        for f in out["findings"] or []
    ]
    out["proposed_changes"] = [
        {"device": "", "config_lines": [], "reason": "", **(c if isinstance(c, dict) else {})}
        for c in out["proposed_changes"] or []
    ]
    return out


class Session:
    """State one agent run shares between the provider loops: the trace, the
    counters and the tool executor."""

    def __init__(self, result: AgentResult, executor: ToolExecutor, on_step: Callable | None):
        self.result = result
        self.executor = executor
        self.on_step = on_step

    def record(self, step: dict) -> None:
        self.result.trace.append(step)
        if self.on_step:
            self.on_step(step)

    def handle_calls(self, calls: list[tuple[str, str, dict]]) -> tuple[list[tuple[str, str, str, bool]], dict | None]:
        """Runs (id, name, args) tool calls. Returns their results as
        (id, name, output, is_error) and the diagnosis if one was submitted."""
        results, submitted = [], None
        for call_id, name, args in calls:
            self.result.tool_calls += 1
            if name == "submit_diagnosis":
                submitted = normalize_diagnosis(args)
                self.record({"type": "diagnosis", "input": submitted})
                results.append((call_id, name, "Diagnosis recorded for engineer review.", False))
                continue
            self.record({"type": "tool_call", "id": call_id, "name": name, "input": args})
            output, is_error = self.executor.run(name, args)
            self.record({"type": "tool_result", "id": call_id, "name": name, "output": output, "is_error": is_error})
            results.append((call_id, name, output, is_error))
        return results, submitted


def make_client(provider: str = PROVIDER) -> Any:
    if provider == "gemini":
        from .gemini import make_gemini_client

        return make_gemini_client()
    import anthropic

    # Credentials come from ANTHROPIC_API_KEY or an `ant auth login` profile.
    return anthropic.Anthropic(max_retries=3)


def detect_provider(client: Any) -> str | None:
    if client is None:
        return None
    if getattr(client, "beta", None) is not None and getattr(getattr(client, "beta"), "messages", None) is not None:
        return "anthropic"
    if getattr(client, "models", None) is not None:
        return "gemini"
    return None


def run_agent(
    problem: str,
    driver: Driver,
    store: RunbookStore,
    client: Any | None = None,
    model: str | None = None,
    on_step: Any = None,
    provider: str | None = None,
) -> AgentResult:
    provider = provider or detect_provider(client) or PROVIDER
    if model is None:
        model = MODEL if provider == PROVIDER else config.DEFAULT_MODELS[provider]
    client = client or make_client(provider)
    result = AgentResult(status="no_diagnosis", diagnosis=None, model=model, provider=provider, usage=Usage(provider=provider))
    session = Session(result, ToolExecutor(driver, store), on_step)
    started = time.monotonic()
    if provider == "gemini":
        from .gemini import run_gemini_loop

        run_gemini_loop(problem, client, model, session)
    else:
        _run_claude_loop(problem, client, model, session)
    result.latency_s = time.monotonic() - started
    return result


def _run_claude_loop(problem: str, client: Any, model: str, session: Session) -> None:
    import anthropic

    result = session.result
    messages: list[dict] = [{"role": "user", "content": problem}]
    nudged = False
    try:
        for _ in range(MAX_TURNS):
            result.turns += 1
            response = client.beta.messages.create(
                model=model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
                thinking={"type": "adaptive"},
                output_config={"effort": EFFORT},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
            result.usage.add(response.usage)
            served_by = getattr(response, "model", model)
            if served_by and served_by != result.model:
                result.model = served_by

            if response.stop_reason == "refusal":
                result.status = "refused"
                session.record({"type": "error", "text": "The model declined this request."})
                return
            if response.stop_reason == "max_tokens":
                result.status, result.error = "error", "Response hit max_tokens"
                return

            messages.append({"role": "assistant", "content": response.content})
            calls = []
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    session.record({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    args = block.input if isinstance(block.input, dict) else json.loads(block.input)
                    calls.append((block.id, block.name, args))

            if not calls:
                if nudged:
                    return
                nudged = True
                messages.append({"role": "user", "content": NUDGE})
                continue

            results, submitted = session.handle_calls(calls)
            if submitted is not None:
                result.status, result.diagnosis = "diagnosed", submitted
                return
            messages.append({
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": cid, "content": out, "is_error": err}
                    for cid, _name, out, err in results
                ],
            })
    except anthropic.AuthenticationError as exc:
        result.status, result.error = "error", f"Authentication failed: {exc.message}"
    except anthropic.RateLimitError as exc:
        result.status, result.error = "error", f"Rate limited: {exc.message}"
    except anthropic.APIStatusError as exc:
        result.status, result.error = "error", f"API error {exc.status_code}: {exc.message}"
    except anthropic.APIConnectionError as exc:
        result.status, result.error = "error", f"Could not reach the API: {exc}"
