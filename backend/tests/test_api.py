import time

import pytest
from fastapi.testclient import TestClient

import netops.api.main as api

from .fakes import FakeClient, timer_script


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "AUDIT_PATH", tmp_path / "audit.jsonl")
    api.state.lab = api.build_default_lab()
    api.state.injected = []
    api.state.incidents = {}
    api.state.client = FakeClient(timer_script())
    return TestClient(api.app)


def _wait(client, incident_id):
    for _ in range(100):
        inc = client.get(f"/api/incidents/{incident_id}").json()
        if inc["status"] != "investigating":
            return inc
        time.sleep(0.05)
    raise AssertionError("agent did not finish")


def test_full_incident_flow(client):
    topo = client.post("/api/lab/inject", json={"faults": [
        {"category": "timer_mismatch", "device": "R2", "interface": "GigabitEthernet1"}]}).json()
    assert not topo["health"]["healthy"]

    inc = client.post("/api/incidents", json={"problem": "R1 lost its OSPF neighbor R2"}).json()
    inc = _wait(client, inc["id"])
    assert inc["status"] == "awaiting_approval"
    assert any(s["type"] == "tool_call" for s in inc["trace"])

    # Nothing changes until a person approves.
    assert not client.get("/api/topology").json()["health"]["healthy"]

    inc = client.post(f"/api/incidents/{inc['id']}/approve", json={"reviewer": "kc"}).json()
    assert inc["status"] == "resolved"
    assert inc["change"]["outcome"] == "verified"
    assert client.get("/api/topology").json()["health"]["healthy"]

    events = [e["event"] for e in client.get("/api/audit").json()]
    assert {"incident_opened", "diagnosis", "change_verified", "faults_injected"} <= set(events)


def test_reject_leaves_network_unchanged(client):
    client.post("/api/lab/inject", json={"faults": [
        {"category": "timer_mismatch", "device": "R2", "interface": "GigabitEthernet1"}]})
    inc = _wait(client, client.post("/api/incidents", json={"problem": "OSPF down R1-R2"}).json()["id"])
    inc = client.post(f"/api/incidents/{inc['id']}/reject", json={"note": "change freeze"}).json()
    assert inc["status"] == "rejected"
    assert not client.get("/api/topology").json()["health"]["healthy"]
    # Cannot approve after rejecting.
    assert client.post(f"/api/incidents/{inc['id']}/approve", json={}).status_code == 409


def test_bad_fault_is_rejected_without_changing_lab(client):
    r = client.post("/api/lab/inject", json={"faults": [
        {"category": "mtu_mismatch", "device": "R1", "interface": "GigabitEthernet1"},
        {"category": "mtu_mismatch", "device": "R9", "interface": "GigabitEthernet1"}]})
    assert r.status_code == 400
    assert client.get("/api/topology").json()["health"]["healthy"]


def test_console_is_read_only(client):
    assert client.post("/api/devices/R1/show", json={"command": "show ip ospf neighbor"}).status_code == 200
    assert client.post("/api/devices/R1/show", json={"command": "conf t"}).status_code == 400
