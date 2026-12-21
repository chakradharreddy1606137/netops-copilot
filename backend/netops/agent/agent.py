"""The diagnosis agent: a manual tool-use loop on the Claude Messages API.

A manual loop (rather than an SDK tool runner) keeps three things in our
hands: every step is recorded for the UI and the audit log, the run stops the
moment the agent submits its diagnosis, and nothing the model proposes is
executed without a person approving it.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import anthropic

from ..lab.drivers import Driver
from ..rag.store import RunbookStore
from .tools import TOOLS, ToolExecutor

MODEL = os.environ.get("NETOPS_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("NETOPS_EFFORT", "medium")
MAX_TURNS = 25
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# USD per million tokens for the default model, used only for the cost estimate
# shown in the UI and the eval report.
PRICE = {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00}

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

    def add(self, u: Any) -> None:
        self.input_tokens += getattr(u, "input_tokens", 0) or 0
        self.output_tokens += getattr(u, "output_tokens", 0) or 0
        self.cache_read_input_tokens += getattr(u, "cache_read_input_tokens", 0) or 0
        self.cache_creation_input_tokens += getattr(u, "cache_creation_input_tokens", 0) or 0

    @property
    def cost_usd(self) -> float:
        return (
            self.input_tokens * PRICE["input"]
            + self.output_tokens * PRICE["output"]
            + self.cache_read_input_tokens * PRICE["cache_read"]
            + self.cache_creation_input_tokens * PRICE["cache_write"]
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
            "error": self.error,
        }


def make_client() -> anthropic.Anthropic:
    # Credentials come from ANTHROPIC_API_KEY or an `ant auth login` profile.
    return anthropic.Anthropic(max_retries=3)


def run_agent(
    problem: str,
    driver: Driver,
    store: RunbookStore,
    client: Any | None = None,
    model: str = MODEL,
    on_step: Any = None,
) -> AgentResult:
    client = client or make_client()
    executor = ToolExecutor(driver, store)
    messages: list[dict] = [{"role": "user", "content": problem}]
    result = AgentResult(status="no_diagnosis", diagnosis=None, model=model)
    started = time.monotonic()
    nudged = False

    def record(step: dict) -> None:
        result.trace.append(step)
        if on_step:
            on_step(step)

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
                record({"type": "error", "text": "The model declined this request."})
                break
            if response.stop_reason == "max_tokens":
                result.status = "error"
                result.error = "Response hit max_tokens"
                break

            messages.append({"role": "assistant", "content": response.content})
            tool_uses = []
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    record({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    tool_uses.append(block)

            if not tool_uses:
                if nudged:
                    break
                nudged = True
                messages.append({"role": "user", "content": "Call submit_diagnosis now with what you have found."})
                continue

            results = []
            submitted = None
            for block in tool_uses:
                args = block.input if isinstance(block.input, dict) else json.loads(block.input)
                result.tool_calls += 1
                if block.name == "submit_diagnosis":
                    submitted = args
                    record({"type": "diagnosis", "input": args})
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": "Diagnosis recorded for engineer review."})
                    continue
                record({"type": "tool_call", "id": block.id, "name": block.name, "input": args})
                output, is_error = executor.run(block.name, args)
                record({"type": "tool_result", "id": block.id, "name": block.name, "output": output, "is_error": is_error})
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": is_error})

            if submitted is not None:
                result.status = "diagnosed"
                result.diagnosis = submitted
                break
            messages.append({"role": "user", "content": results})
    except anthropic.AuthenticationError as exc:
        result.status, result.error = "error", f"Authentication failed: {exc.message}"
    except anthropic.RateLimitError as exc:
        result.status, result.error = "error", f"Rate limited: {exc.message}"
    except anthropic.APIStatusError as exc:
        result.status, result.error = "error", f"API error {exc.status_code}: {exc.message}"
    except anthropic.APIConnectionError as exc:
        result.status, result.error = "error", f"Could not reach the API: {exc}"

    result.latency_s = time.monotonic() - started
    return result
