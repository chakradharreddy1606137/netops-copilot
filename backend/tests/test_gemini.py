import pytest

from netops import config
from netops.agent import gemini
from netops.agent.agent import run_agent
from netops.eval import run_eval
from netops.eval.scenarios import build_scenarios
from netops.lab import Fault, build_default_lab, inject
from netops.lab.drivers import SimDriver
from netops.rag.store import RunbookStore

from .fakes import TIMER_DIAGNOSIS
from .gemini_fakes import FakeGemini, call, gemini_timer_script, rate_limited, reply, say


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    sleeps = []
    monkeypatch.setattr(gemini.time, "sleep", sleeps.append)
    monkeypatch.setattr(gemini, "PACER", gemini.Pacer(rpm=600))
    return sleeps


def _lab():
    lab = build_default_lab()
    inject(lab, Fault("timer_mismatch", "R2", "GigabitEthernet1"))
    return lab


def _run(client):
    return run_agent("R1 and R2 lost OSPF", SimDriver(_lab()), RunbookStore(), client=client)


def test_gemini_loop_diagnoses_with_same_trace_as_claude():
    client = FakeGemini(gemini_timer_script())
    result = _run(client)
    assert result.status == "diagnosed"
    assert result.provider == "gemini"
    assert result.diagnosis["findings"][0]["category"] == "timer_mismatch"
    assert result.tool_calls == 4
    assert [s["type"] for s in result.trace] == [
        "text", "tool_call", "tool_result", "tool_call", "tool_result", "tool_call", "tool_result", "diagnosis",
    ]
    assert "Neighbor ID" in result.trace[2]["output"]
    assert result.usage.input_tokens == 2700 and result.usage.output_tokens == 600
    assert result.usage.cost_usd == 0.0
    assert result.model == "gemini-3.8-flash"


def test_gemini_request_shape():
    client = FakeGemini(gemini_timer_script())
    _run(client)
    cfg = client.calls[0]["config"]
    assert cfg.automatic_function_calling.disable is True
    assert cfg.tool_config.function_calling_config.mode == "AUTO"
    names = [f.name for f in cfg.tools[0].function_declarations]
    assert names == ["list_devices", "run_show_command", "search_runbooks", "submit_diagnosis"]
    assert "additionalProperties" not in str(cfg.tools[0].function_declarations[3].parameters_json_schema)
    assert "NetOps Copilot" in cfg.system_instruction
    assert client.calls[0]["model"] == config.DEFAULT_MODELS["gemini"]


def test_model_content_is_sent_back_unchanged_with_tool_results():
    client = FakeGemini(gemini_timer_script())
    _run(client)
    first_reply = gemini_timer_script()[0].candidates[0].content
    second_request = client.calls[1]["contents"]
    assert second_request[1].role == "model"
    assert second_request[1].parts[1].thought_signature == first_reply.parts[1].thought_signature
    results = second_request[2].parts
    assert results[0].function_response.name == "run_show_command"
    assert results[0].function_response.id == "g1"
    assert "Neighbor ID" in results[0].function_response.response["output"]
    # Calls without an id from the model get none back either.
    third = client.calls[2]["contents"][4].parts
    assert [p.function_response.id for p in third] == [None, None]


def test_missing_diagnosis_fields_are_filled_in():
    partial = {"summary": "timers", "findings": [{"category": "timer_mismatch", "device": "R2", "interface": "Gi1"}]}
    result = _run(FakeGemini([reply(call("submit_diagnosis", **partial))]))
    d = result.diagnosis
    assert d["proposed_changes"] == [] and d["physical_actions"] == [] and d["confidence"] == "low"
    assert d["findings"][0]["evidence"] == ""


def test_nudges_once_when_no_tool_is_called():
    client = FakeGemini([reply(say("Looks like a timer issue.")), reply(call("submit_diagnosis", **TIMER_DIAGNOSIS))])
    result = _run(client)
    assert result.status == "diagnosed"
    assert "submit_diagnosis" in client.calls[1]["contents"][-1].parts[0].text


def test_rate_limit_is_retried_after_requested_delay(no_waiting):
    script = gemini_timer_script()
    client = FakeGemini([rate_limited(), *script])
    result = _run(client)
    assert result.status == "diagnosed"
    assert len(client.calls) == 4
    assert max(no_waiting) >= 2.0  # waited at least the retryDelay the API asked for


def test_daily_quota_stops_with_clear_error():
    result = _run(FakeGemini([rate_limited(per_day=True)]))
    assert result.status == "error"
    assert "daily request quota" in result.error


def test_bad_key_is_reported():
    from google.genai import errors

    bad = errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "API key not valid. Please pass a valid API key."}})
    result = _run(FakeGemini([bad]))
    assert result.status == "error" and result.error.startswith("Authentication failed")


def test_safety_block_is_a_refusal():
    result = _run(FakeGemini([reply(finish="SAFETY")]))
    assert result.status == "refused"


def test_eval_skips_remaining_scenarios_once_daily_quota_is_spent(monkeypatch):
    monkeypatch.setattr(run_eval, "QUOTA_SPENT", run_eval.threading.Event())
    scenarios = build_scenarios()[:2]
    client = FakeGemini([rate_limited(per_day=True)])
    first = run_eval.run_one(scenarios[0], client, RunbookStore())
    second = run_eval.run_one(scenarios[1], client, RunbookStore())
    assert first["status"] == "error" and second["status"] == "skipped"
    summary = run_eval.summarize([first, second])
    assert summary["scenarios"] == 1 and summary["skipped"] == 1


@pytest.mark.parametrize("env,expected", [
    ({}, "gemini"),
    ({"GEMINI_API_KEY": "AIza-x"}, "gemini"),
    ({"ANTHROPIC_API_KEY": "sk-ant-x"}, "anthropic"),
    ({"ANTHROPIC_API_KEY": "& C:\\path\\save_key.ps1"}, "gemini"),
    ({"ANTHROPIC_API_KEY": "sk-ant-x", "GEMINI_API_KEY": "AIza-x"}, "gemini"),
    ({"GEMINI_API_KEY": "AIza-x", "NETOPS_PROVIDER": "anthropic"}, "anthropic"),
])
def test_provider_resolution(monkeypatch, env, expected):
    for k in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "NETOPS_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert config.resolve_provider() == expected


def test_missing_gemini_key_explains_where_to_get_one(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="aistudio.google.com/apikey"):
        gemini.make_gemini_client()


def test_request_timeout_is_retried(no_waiting):
    class ReadTimeout(Exception):
        pass

    client = FakeGemini([ReadTimeout("timed out"), *gemini_timer_script()])
    assert _run(client).status == "diagnosed"
    assert len(client.calls) == 4
