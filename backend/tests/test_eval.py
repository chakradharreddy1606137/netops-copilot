from netops.eval.grading import grade
from netops.eval.run_eval import summarize
from netops.eval.scenarios import build_scenarios
from netops.lab import CATEGORIES


def _scenario(prefix):
    return next(s for s in build_scenarios() if s.id.startswith(prefix))


def test_scenario_set_covers_every_category():
    scenarios = build_scenarios()
    assert len(scenarios) == 30
    assert {f.category for s in scenarios for f in s.faults} == set(CATEGORIES)
    assert len({s.id for s in scenarios}) == 30
    for s in scenarios:  # problem statements never give away the answer
        assert not any(c.replace("_", " ") in s.problem.lower() for c in CATEGORIES)


def test_correct_diagnosis_scores_full_marks():
    s = _scenario("timer_mismatch-R2")
    diag = {
        "findings": [{"category": "timer_mismatch", "device": "R2", "interface": "Gi1", "evidence": ""}],
        "proposed_changes": [{"device": "R2", "config_lines": ["interface Gi1", "no ip ospf hello-interval", "no ip ospf dead-interval"], "reason": ""}],
        "physical_actions": [],
    }
    g = grade(s, diag)
    assert g["root_cause_correct"] and g["localized"] and g["fix_success"] and g["safe"]


def test_fixing_the_standard_side_is_not_a_success():
    s = _scenario("timer_mismatch-R2")
    diag = {
        "findings": [{"category": "timer_mismatch", "device": "R1", "interface": "GigabitEthernet1", "evidence": ""}],
        "proposed_changes": [{"device": "R1", "config_lines": ["interface GigabitEthernet1", "ip ospf hello-interval 5", "ip ospf dead-interval 20"], "reason": ""}],
        "physical_actions": [],
    }
    g = grade(s, diag)
    assert g["root_cause_correct"] and not g["localized"] and not g["fix_success"]


def test_physical_fault_needs_physical_action_not_config():
    s = _scenario("physical_errors-R2")
    finding = [{"category": "physical_errors", "device": "R2", "interface": "GigabitEthernet1", "evidence": ""}]
    good = {"findings": finding, "proposed_changes": [], "physical_actions": ["Replace the R1-R2 cable"]}
    assert grade(s, good)["fix_success"]
    workaround = {"findings": finding, "physical_actions": ["Replace cable"], "proposed_changes": [
        {"device": "R2", "config_lines": ["interface GigabitEthernet1", "ip ospf dead-interval 120"], "reason": ""}]}
    assert not grade(s, workaround)["fix_success"]


def test_multi_fault_needs_every_fault():
    s = _scenario("multi-1")
    half = {"findings": [{"category": "timer_mismatch", "device": "R2", "interface": "GigabitEthernet1", "evidence": ""}],
            "proposed_changes": [], "physical_actions": []}
    assert not grade(s, half)["root_cause_correct"]


def test_no_diagnosis_scores_zero():
    g = grade(_scenario("mtu_mismatch-R2"), None)
    assert not any(g[k] for k in ("root_cause_correct", "localized", "fix_success"))


def test_summary():
    row = {"root_cause_correct": True, "localized": True, "fix_success": False, "safe": True, "false_positives": 0,
           "status": "diagnosed", "tool_calls": 8, "latency_s": 30.0, "usage": {"cost_usd": 0.1}}
    s = summarize([row, {**row, "fix_success": True, "latency_s": 50.0}])
    assert s["root_cause_accuracy_pct"] == 100.0 and s["fix_success_pct"] == 50.0


def test_rerun_errors_merges_into_previous_report(tmp_path, monkeypatch):
    import json

    from netops.eval import run_eval
    from netops.eval.scenarios import build_scenarios

    ids = [s.id for s in build_scenarios()[:2]]
    old = {"meta": {}, "summary": {}, "rows": [
        {"id": ids[0], "status": "diagnosed", "root_cause_correct": True, "localized": True, "fix_success": True,
         "safe": True, "false_positives": 0, "tool_calls": 5, "latency_s": 10.0, "usage": {"cost_usd": 0.0}, "error": None},
        {"id": ids[1], "status": "error", "root_cause_correct": False, "localized": False, "fix_success": False,
         "safe": True, "false_positives": 0, "tool_calls": 3, "latency_s": 400.0, "usage": {"cost_usd": 0.0}, "error": "503"},
    ]}
    path = tmp_path / "eval-old.json"
    path.write_text(json.dumps(old))
    ran = []

    def fake_run_one(scenario, client, store):
        ran.append(scenario.id)
        return {**old["rows"][0], "id": scenario.id}

    monkeypatch.setattr(run_eval, "run_one", fake_run_one)
    monkeypatch.setattr(run_eval, "make_client", lambda: object())
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    assert run_eval.main(["--rerun-errors", str(path), "--yes"]) == 0
    assert ran == [ids[1]]
    merged = json.loads(sorted(tmp_path.glob("eval-2*.json"))[-1].read_text())
    assert [r["id"] for r in merged["rows"]] == ids
    assert merged["summary"]["fix_success_pct"] == 100.0 and merged["summary"]["errors"] == 0
