"""Applies an approved change safely: dry-run, apply, verify, roll back on failure."""

from __future__ import annotations

from ..lab.config import ConfigError, apply_config
from ..lab.model import Lab


def _adjacency_states(lab: Lab) -> dict[str, str]:
    return {a.link.label(): a.state for a in lab.adjacencies()}


def apply_change(lab: Lab, proposed_changes: list[dict]) -> tuple[Lab, dict]:
    """Returns (lab_after, report). lab_after is the original lab when the
    change was rejected or rolled back, so callers can always keep it."""
    before_health = lab.health()
    before_states = _adjacency_states(lab)

    # 1. Dry run on a copy, so a bad line never half-applies to the network.
    candidate = lab.clone()
    log: list[str] = []
    try:
        for change in proposed_changes:
            log += apply_config(candidate, change["device"], change["config_lines"])
    except ConfigError as exc:
        return lab, {
            "outcome": "rejected",
            "reason": f"Dry run failed: {exc}",
            "applied": [],
            "health_before": before_health,
            "health_after": before_health,
        }

    # 2. Verify: nothing that was FULL may drop, and the result should be healthy.
    after_states = _adjacency_states(candidate)
    regressions = [
        link for link, state in before_states.items()
        if state == "FULL" and after_states.get(link) != "FULL"
    ]
    after_health = candidate.health()
    if regressions:
        return lab, {
            "outcome": "rolled_back",
            "reason": "The change would break working adjacencies: " + "; ".join(regressions),
            "applied": log,
            "health_before": before_health,
            "health_after": before_health,
        }

    fixed = [
        link for link, state in before_states.items()
        if state != "FULL" and after_states.get(link) == "FULL"
    ]
    return candidate, {
        "outcome": "verified" if after_health["healthy"] else "applied_partial",
        "reason": (
            "All adjacencies FULL and the network meets the standards."
            if after_health["healthy"]
            else "Applied without regressions, but the network is not fully healthy yet."
        ),
        "applied": log,
        "links_restored": fixed,
        "health_before": before_health,
        "health_after": after_health,
    }
