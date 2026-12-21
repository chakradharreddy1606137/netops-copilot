"""A scripted stand-in for the Anthropic client, so the agent loop and the API
can be tested without network access or an API key."""

from types import SimpleNamespace


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool(id_, name, **inp):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=inp)


def response(*blocks, stop="tool_use"):
    return SimpleNamespace(
        stop_reason=stop,
        content=list(blocks),
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        # Copy the message list: the agent keeps appending to the same object.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.script.pop(0)


TIMER_DIAGNOSIS = {
    "summary": "R2 Gi1 has hello 5 / dead 20; R1 uses the standard 10/40.",
    "findings": [{"category": "timer_mismatch", "device": "R2", "interface": "GigabitEthernet1", "evidence": "mismatched hello parameters"}],
    "proposed_changes": [{"device": "R2", "config_lines": ["interface GigabitEthernet1", "no ip ospf hello-interval", "no ip ospf dead-interval"], "reason": "Return to standard timers"}],
    "physical_actions": [],
    "runbooks_used": ["20-ospf-timers#3"],
    "confidence": "high",
}


def timer_script():
    return [
        response(text("Checking neighbors."), tool("t1", "run_show_command", device="R1", command="show ip ospf neighbor")),
        response(tool("t2", "run_show_command", device="R1", command="show logging"), tool("t3", "search_runbooks", query="hello timer standard")),
        response(tool("t4", "submit_diagnosis", **TIMER_DIAGNOSIS)),
    ]
