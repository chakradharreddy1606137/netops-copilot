import pytest

from netops.agent.changes import apply_change
from netops.lab import CATEGORIES, Fault, build_default_lab, inject
from netops.lab.cli import CommandError, run_show
from netops.lab.config import ConfigError, apply_config
from netops.rag.store import RunbookStore

# The fix an engineer following the runbooks would apply, per fault category,
# for a fault on R2 GigabitEthernet1 (the R1-R2 link, 10.0.12.2/30).
FIXES = {
    "interface_shutdown": ["interface GigabitEthernet1", "no shutdown"],
    "ip_subnet_mismatch": ["interface GigabitEthernet1", "ip address 10.0.12.2 255.255.255.252"],
    "area_mismatch": ["interface GigabitEthernet1", "ip ospf 1 area 0"],
    "timer_mismatch": ["interface GigabitEthernet1", "no ip ospf hello-interval", "no ip ospf dead-interval"],
    "mtu_mismatch": ["interface GigabitEthernet1", "no ip mtu"],
    "acl_blocks_ospf": ["interface GigabitEthernet1", "no ip access-group EDGE-FILTER in"],
    "auth_mismatch": ["interface GigabitEthernet1", "no ip ospf authentication", "no ip ospf authentication-key"],
    "passive_interface": ["router ospf 1", "no passive-interface GigabitEthernet1"],
}


def test_default_lab_is_healthy():
    lab = build_default_lab()
    health = lab.health()
    assert health["healthy"]
    assert health["adjacencies_full"] == health["adjacencies_total"] == 5


@pytest.mark.parametrize("category", CATEGORIES)
def test_each_fault_breaks_exactly_one_link(category):
    lab = build_default_lab()
    inject(lab, Fault(category, "R2", "GigabitEthernet1"))
    health = lab.health()
    assert not health["healthy"]
    assert health["adjacencies_full"] == 4
    assert health["down"][0]["link"] == "R1 GigabitEthernet1 <-> R2 GigabitEthernet1"


@pytest.mark.parametrize("category", sorted(FIXES))
def test_runbook_fix_restores_health(category):
    lab = build_default_lab()
    inject(lab, Fault(category, "R2", "GigabitEthernet1"))
    after, report = apply_change(lab, [{"device": "R2", "config_lines": FIXES[category]}])
    assert report["outcome"] == "verified", report
    assert after.health()["healthy"]


def test_fixing_the_wrong_side_is_not_verified():
    # Matching the healthy side to the bad timers brings OSPF up but breaks the standards.
    lab = build_default_lab()
    inject(lab, Fault("timer_mismatch", "R2", "GigabitEthernet1"))
    _, report = apply_change(
        lab,
        [{"device": "R1", "config_lines": ["interface GigabitEthernet1", "ip ospf hello-interval 5", "ip ospf dead-interval 20"]}],
    )
    assert report["outcome"] == "applied_partial"


def test_change_that_breaks_a_working_link_is_rolled_back():
    lab = build_default_lab()
    inject(lab, Fault("mtu_mismatch", "R2", "GigabitEthernet1"))
    original, report = apply_change(
        lab,
        [
            {"device": "R2", "config_lines": ["interface GigabitEthernet1", "no ip mtu"]},
            {"device": "R3", "config_lines": ["interface GigabitEthernet3", "shutdown"]},
        ],
    )
    assert report["outcome"] == "rolled_back"
    assert original is lab


def test_unsupported_config_is_rejected_before_anything_applies():
    lab = build_default_lab()
    _, report = apply_change(lab, [{"device": "R1", "config_lines": ["interface GigabitEthernet1", "no shutdown", "reload"]}])
    assert report["outcome"] == "rejected"
    with pytest.raises(ConfigError):
        apply_config(lab.clone(), "R1", ["write erase"])


@pytest.mark.parametrize("address", [
    "10.0.12.0 255.255.255.252",  # network address
    "10.0.12.3 255.255.255.252",  # broadcast address
    "10.0.12.2 0.0.0.3",  # wildcard mask instead of a subnet mask
    "10.0.12.2 30",  # prefix length instead of a subnet mask
])
def test_unusable_ip_address_is_rejected(address):
    lab = build_default_lab()
    inject(lab, Fault("ip_subnet_mismatch", "R2", "GigabitEthernet1"))
    after, report = apply_change(lab, [{"device": "R2", "config_lines": ["interface GigabitEthernet1", f"ip address {address}"]}])
    assert report["outcome"] == "rejected", report
    assert after is lab


def test_duplicate_ip_is_not_verified():
    # Right subnet, but the address R1 already uses on the same link.
    lab = build_default_lab()
    inject(lab, Fault("ip_subnet_mismatch", "R2", "GigabitEthernet1"))
    after, report = apply_change(
        lab, [{"device": "R2", "config_lines": ["interface GigabitEthernet1", "ip address 10.0.12.1 255.255.255.252"]}]
    )
    assert report["outcome"] == "applied_partial", report
    assert not after.health()["healthy"]
    assert "Duplicate address 10.0.12.1" in run_show(after, "R2", "show logging")


def test_show_commands_are_read_only():
    lab = build_default_lab()
    with pytest.raises(CommandError):
        run_show(lab, "R1", "configure terminal")
    assert "FULL" in run_show(lab, "R1", "show ip ospf neighbor")
    assert "ip address 10.0.12.1" in run_show(lab, "R1", "show run int gi1")


def test_logs_name_the_problem():
    lab = build_default_lab()
    inject(lab, Fault("area_mismatch", "R3", "GigabitEthernet2"))
    assert "mismatched area ID" in run_show(lab, "R4", "show logging")


def test_runbook_search_finds_relevant_section():
    store = RunbookStore()
    top, _ = store.search("neighbor stuck in EXSTART")[0]
    assert top.runbook == "40-mtu-mismatch"
    top, _ = store.search("which side to fix timer mismatch standard")[0]
    assert top.runbook in ("00-network-standards", "20-ospf-timers")
