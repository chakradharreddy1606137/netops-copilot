"""Tools the agent can call, and the code that runs them.

Every investigative tool is read-only. The agent cannot change the network:
it can only *propose* a change through submit_diagnosis, which a person must
approve through the API before anything is applied.
"""

from __future__ import annotations

import json
from typing import Any

from ..lab.cli import SUPPORTED_COMMANDS, CommandError
from ..lab.drivers import Driver
from ..lab.faults import CATEGORIES
from ..rag.store import RunbookStore

MAX_OUTPUT_CHARS = 6000

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_devices",
        "description": "List the routers in the network with their interfaces and interface descriptions. Call this first to learn the topology.",
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "run_show_command",
        "description": (
            "Run one read-only Cisco IOS show command on one router and return its output. "
            "Supported: " + "; ".join(SUPPORTED_COMMANDS) + ". Configuration commands are rejected."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "device": {"type": "string", "description": "Router name, for example R1."},
                "command": {"type": "string", "description": "The full show command, for example 'show ip ospf neighbor'."},
            },
            "required": ["device", "command"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "search_runbooks",
        "description": (
            "Search the team's troubleshooting runbooks and network standards. Use it to check the "
            "standard configuration before deciding which side of a mismatch to fix, and to find "
            "the documented fix. Returns the most relevant sections with their ids."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look for, in plain words or error text."}},
            "required": ["query"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "submit_diagnosis",
        "description": (
            "Finish the investigation. Call exactly once, when you know the root cause. "
            "The proposed changes are NOT applied: an engineer reviews and approves them."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Two or three sentences an on-call engineer can read in ten seconds."},
                "findings": {
                    "type": "array",
                    "description": "One entry per root cause found.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string", "enum": CATEGORIES},
                            "device": {"type": "string", "description": "The router whose configuration or hardware is at fault."},
                            "interface": {"type": "string", "description": "Full interface name, for example GigabitEthernet1."},
                            "evidence": {"type": "string", "description": "The command output that proves it."},
                        },
                        "required": ["category", "device", "interface", "evidence"],
                        "additionalProperties": False,
                    },
                },
                "proposed_changes": {
                    "type": "array",
                    "description": "Exact IOS configuration to apply, one entry per device. Empty if no configuration change is needed.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "device": {"type": "string"},
                            "config_lines": {"type": "array", "items": {"type": "string"}},
                            "reason": {"type": "string"},
                        },
                        "required": ["device", "config_lines", "reason"],
                        "additionalProperties": False,
                    },
                },
                "physical_actions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Hands-on actions for a technician, such as replacing a cable. Empty if none.",
                },
                "runbooks_used": {"type": "array", "items": {"type": "string"}, "description": "Runbook section ids you relied on."},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            },
            "required": ["summary", "findings", "proposed_changes", "physical_actions", "runbooks_used", "confidence"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


class ToolExecutor:
    def __init__(self, driver: Driver, store: RunbookStore):
        self.driver = driver
        self.store = store

    def run(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        """Returns (output, is_error)."""
        try:
            if name == "list_devices":
                return json.dumps(self.driver.list_devices(), indent=1), False
            if name == "run_show_command":
                out = self.driver.show(args["device"], args["command"])
                if len(out) > MAX_OUTPUT_CHARS:
                    out = out[:MAX_OUTPUT_CHARS] + "\n... (output truncated)"
                return out, False
            if name == "search_runbooks":
                hits = self.store.search(args["query"], k=3)
                if not hits:
                    return "No matching runbook sections.", False
                return "\n\n---\n\n".join(chunk.render() for chunk, _ in hits), False
            return f"Unknown tool '{name}'", True
        except (CommandError, KeyError, ValueError) as exc:
            return f"Error: {exc}", True
