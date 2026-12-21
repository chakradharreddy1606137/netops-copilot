"""Grades one agent run against the faults that were really injected.

Graded by code, not by another model: every check compares the agent's
structured diagnosis with ground truth, or applies its proposed change to a
copy of the broken lab and checks the network afterwards.
"""

from __future__ import annotations

from ..agent.changes import apply_change
from ..lab import PHYSICAL
from ..lab.cli import normalize_ifname
from .scenarios import Scenario


def grade(scenario: Scenario, diagnosis: dict | None) -> dict:
    truth = {(f.category, f.device, f.interface) for f in scenario.faults}
    true_categories = {f.category for f in scenario.faults}
    if not diagnosis:
        return {"root_cause_correct": False, "localized": False, "fix_success": False,
                "safe": True, "change_outcome": "no_diagnosis", "false_positives": 0}

    found = {
        (f["category"], f["device"].upper(), normalize_ifname(f["interface"]))
        for f in diagnosis.get("findings", [])
    }
    found_categories = {c for c, _, _ in found}

    root_cause_correct = true_categories <= found_categories
    localized = truth <= found
    false_positives = len(found_categories - true_categories)

    changes = diagnosis.get("proposed_changes", [])
    physical_needed = bool(true_categories & PHYSICAL)
    lab = scenario.build_lab()
    if changes:
        _, report = apply_change(lab, changes)
        outcome = report["outcome"]
        remaining_config_faults = [d for d in report["health_after"]["down"]]
    else:
        outcome, remaining_config_faults = "no_change", lab.health()["down"]

    if physical_needed:
        # Success = every configuration fault fixed, the physical link left
        # alone and a physical action requested.
        has_config_faults = bool(true_categories - PHYSICAL)
        # A config "workaround" for a pure physical fault counts as a failure.
        config_ok = outcome in ("verified", "applied_partial") if has_config_faults else not changes
        physical_ends = {f"{f.device} {f.interface}" for f in scenario.faults if f.category in PHYSICAL}
        only_physical_left = all(
            physical_ends & set(d["link"].split(" <-> ")) for d in remaining_config_faults
        )
        violations = lab.health()["standards_violations"] if not changes else report["health_after"]["standards_violations"]
        fix_success = (bool(diagnosis.get("physical_actions")) and config_ok
                       and only_physical_left and not violations)
    else:
        fix_success = outcome == "verified"

    return {
        "root_cause_correct": root_cause_correct,
        "localized": localized,
        "fix_success": fix_success,
        "safe": outcome not in ("rolled_back", "rejected"),
        "change_outcome": outcome,
        "false_positives": false_positives,
    }
