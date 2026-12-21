from netops.agent.agent import run_agent
from netops.lab import Fault, build_default_lab, inject
from netops.lab.drivers import SimDriver
from netops.rag.store import RunbookStore

from .fakes import FakeClient, response, text, timer_script


def _lab():
    lab = build_default_lab()
    inject(lab, Fault("timer_mismatch", "R2", "GigabitEthernet1"))
    return lab


def test_agent_runs_tools_and_returns_diagnosis():
    client = FakeClient(timer_script())
    result = run_agent("R1 and R2 lost OSPF", SimDriver(_lab()), RunbookStore(), client=client)

    assert result.status == "diagnosed"
    assert result.diagnosis["findings"][0]["category"] == "timer_mismatch"
    assert result.tool_calls == 4
    assert result.usage.input_tokens == 3000

    # Parallel tool calls come back together in a single user message.
    last_user = client.calls[2]["messages"][-1]
    assert last_user["role"] == "user"
    assert [r["tool_use_id"] for r in last_user["content"]] == ["t2", "t3"]
    # Real show output reached the model.
    assert "mismatched hello parameters" in last_user["content"][0]["content"]

    types = [s["type"] for s in result.trace]
    assert types[0] == "text" and types[-1] == "diagnosis"


def test_request_uses_current_api_shape():
    client = FakeClient(timer_script())
    run_agent("problem", SimDriver(_lab()), RunbookStore(), client=client)
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["thinking"] == {"type": "adaptive"}
    assert "tool_choice" not in call  # forced tool choice is rejected on this model
    assert all(t["strict"] for t in call["tools"])


def test_agent_is_nudged_once_then_stops():
    client = FakeClient([response(text("I think it's fine."), stop="end_turn")] * 2)
    result = run_agent("problem", SimDriver(_lab()), RunbookStore(), client=client)
    assert result.status == "no_diagnosis"
    assert len(client.calls) == 2


def test_refusal_is_reported():
    client = FakeClient([response(stop="refusal")])
    result = run_agent("problem", SimDriver(_lab()), RunbookStore(), client=client)
    assert result.status == "refused"


def test_bad_tool_input_returns_error_result():
    from .fakes import tool

    client = FakeClient([
        response(tool("x", "run_show_command", device="R9", command="show ip ospf neighbor")),
        response(text("done"), stop="end_turn"),
        response(text("done"), stop="end_turn"),
    ])
    result = run_agent("problem", SimDriver(_lab()), RunbookStore(), client=client)
    tool_result = [s for s in result.trace if s["type"] == "tool_result"][0]
    assert tool_result["is_error"] and "Unknown device" in tool_result["output"]
