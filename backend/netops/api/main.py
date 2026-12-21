"""HTTP API for NetOps Copilot.

Run locally:  uvicorn netops.api.main:app --reload
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..agent.agent import MODEL, PROVIDER, run_agent
from ..agent.changes import apply_change
from ..lab import CATEGORIES, PHYSICAL, Fault, build_default_lab, inject
from ..lab.cli import CommandError, run_show
from ..lab.drivers import SimDriver
from ..rag.store import RunbookStore

AUDIT_PATH = Path(os.environ.get("NETOPS_AUDIT_LOG", "audit.jsonl"))
STATIC_DIR = Path(os.environ.get("NETOPS_STATIC_DIR", Path(__file__).resolve().parents[3] / "frontend" / "dist"))


class State:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.lab = build_default_lab()
        self.injected: list[dict] = []
        self.incidents: dict[str, dict] = {}
        self.store = RunbookStore()
        self.client: Any = None  # tests swap in a fake client


state = State()


class LiveDriver(SimDriver):
    """Always reads the current lab, even after an approved change replaces it."""

    def __init__(self) -> None:
        pass

    @property
    def lab(self):  # type: ignore[override]
        return state.lab


def audit(event: str, **data: Any) -> None:
    entry = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **data}
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


app = FastAPI(title="NetOps Copilot", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])


# ---- models ---------------------------------------------------------------
class FaultIn(BaseModel):
    category: str
    device: str
    interface: str


class InjectIn(BaseModel):
    faults: list[FaultIn] = Field(default_factory=list)
    random_count: int = Field(0, ge=0, le=3)


class IncidentIn(BaseModel):
    problem: str = Field(..., min_length=5, max_length=2000)


class ReviewIn(BaseModel):
    reviewer: str = Field("engineer", max_length=100)
    note: str = Field("", max_length=1000)


class ShowIn(BaseModel):
    command: str


# ---- lab ------------------------------------------------------------------
def topology() -> dict:
    lab = state.lab
    return {
        "devices": [
            {"name": d.name, "router_id": d.router_id, "interfaces": [
                {"name": i.name, "ip": f"{i.ip}/{i.prefix}", "description": i.description} for i in d.interfaces.values()
            ]}
            for d in lab.devices.values()
        ],
        "links": [
            {"a": a.link.a_dev, "a_if": a.link.a_if, "b": a.link.b_dev, "b_if": a.link.b_if, "state": a.state}
            for a in lab.adjacencies()
        ],
        "health": lab.health(),
        "injected_faults": state.injected,
    }


@app.get("/api/status")
def status() -> dict:
    return {"ok": True, "model": MODEL, "provider": PROVIDER, "categories": CATEGORIES}


@app.get("/api/topology")
def get_topology() -> dict:
    with state.lock:
        return topology()


@app.post("/api/lab/reset")
def reset_lab() -> dict:
    with state.lock:
        state.lab = build_default_lab()
        state.injected = []
        audit("lab_reset")
        return topology()


@app.post("/api/lab/inject")
def inject_faults(body: InjectIn) -> dict:
    with state.lock:
        faults = [Fault(f.category, f.device, f.interface) for f in body.faults]
        if body.random_count:
            used = {(f.device, f.interface) for f in faults}
            links = list(state.lab.links)
            random.shuffle(links)
            for link in links[: body.random_count]:
                dev, ifname = random.choice(link.endpoints())
                if (dev, ifname) not in used:
                    faults.append(Fault(random.choice(CATEGORIES), dev, ifname))
        for f in faults:  # validate everything before touching the lab
            if f.category not in CATEGORIES:
                raise HTTPException(400, f"Unknown category {f.category}")
            if f.interface not in state.lab.devices.get(f.device, type("", (), {"interfaces": {}})).interfaces:
                raise HTTPException(400, f"Unknown device or interface: {f.device} {f.interface}")
        for f in faults:
            inject(state.lab, f)
            state.injected.append(f.to_dict())
        audit("faults_injected", count=len(faults))
        return topology()


@app.post("/api/devices/{device}/show")
def device_show(device: str, body: ShowIn) -> dict:
    with state.lock:
        try:
            return {"output": run_show(state.lab, device, body.command)}
        except CommandError as exc:
            raise HTTPException(400, str(exc))


# ---- incidents ------------------------------------------------------------
def _run_incident(incident_id: str, problem: str) -> None:
    inc = state.incidents[incident_id]

    def on_step(step: dict) -> None:
        inc["trace"].append(step)

    try:
        result = run_agent(problem, LiveDriver(), state.store, client=state.client, on_step=on_step)
    except Exception as exc:  # e.g. no API key configured: surface it instead of hanging
        inc.update(status="error", error=f"{type(exc).__name__}: {exc}", finished_at=time.time())
        audit("diagnosis", incident=incident_id, status="error", error=inc["error"])
        return
    data = result.to_dict()
    inc.update({k: v for k, v in data.items() if k != "trace"})
    inc["status"] = "awaiting_approval" if result.status == "diagnosed" else result.status
    if result.status == "diagnosed" and not result.diagnosis.get("proposed_changes"):
        inc["status"] = "needs_physical_action" if result.diagnosis.get("physical_actions") else "no_change_proposed"
    inc["finished_at"] = time.time()
    audit("diagnosis", incident=incident_id, status=inc["status"], diagnosis=result.diagnosis,
          usage=data["usage"], tool_calls=result.tool_calls, error=result.error)


@app.post("/api/incidents")
def create_incident(body: IncidentIn) -> dict:
    incident_id = uuid.uuid4().hex[:8]
    state.incidents[incident_id] = {
        "id": incident_id, "problem": body.problem, "status": "investigating",
        "trace": [], "created_at": time.time(), "diagnosis": None, "change": None,
    }
    audit("incident_opened", incident=incident_id, problem=body.problem)
    threading.Thread(target=_run_incident, args=(incident_id, body.problem), daemon=True).start()
    return state.incidents[incident_id]


@app.get("/api/incidents")
def list_incidents() -> list[dict]:
    return sorted(
        ({k: v for k, v in i.items() if k != "trace"} for i in state.incidents.values()),
        key=lambda i: i["created_at"], reverse=True,
    )


@app.get("/api/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict:
    if incident_id not in state.incidents:
        raise HTTPException(404, "No such incident")
    return state.incidents[incident_id]


@app.post("/api/incidents/{incident_id}/approve")
def approve(incident_id: str, body: ReviewIn) -> dict:
    inc = get_incident(incident_id)
    if inc["status"] != "awaiting_approval":
        raise HTTPException(409, f"Incident is {inc['status']}, not awaiting approval")
    with state.lock:
        new_lab, report = apply_change(state.lab, inc["diagnosis"]["proposed_changes"])
        state.lab = new_lab
        if report["outcome"] in ("verified", "applied_partial"):
            fixed_devices = {c["device"] for c in inc["diagnosis"]["proposed_changes"]}
            state.injected = [f for f in state.injected
                              if f["device"] not in fixed_devices or f["category"] in PHYSICAL]
    inc["change"] = {**report, "approved_by": body.reviewer, "note": body.note}
    inc["status"] = {"verified": "resolved", "applied_partial": "partially_resolved"}.get(report["outcome"], report["outcome"])
    audit("change_" + report["outcome"], incident=incident_id, reviewer=body.reviewer,
          applied=report["applied"], reason=report["reason"])
    return inc


@app.post("/api/incidents/{incident_id}/reject")
def reject(incident_id: str, body: ReviewIn) -> dict:
    inc = get_incident(incident_id)
    if inc["status"] != "awaiting_approval":
        raise HTTPException(409, f"Incident is {inc['status']}, not awaiting approval")
    inc["status"] = "rejected"
    inc["change"] = {"outcome": "rejected_by_reviewer", "reviewer": body.reviewer, "note": body.note}
    audit("change_rejected", incident=incident_id, reviewer=body.reviewer, note=body.note)
    return inc


@app.get("/api/audit")
def get_audit(limit: int = 100) -> list[dict]:
    if not AUDIT_PATH.exists():
        return []
    lines = AUDIT_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(line) for line in reversed(lines)]


# ---- frontend -------------------------------------------------------------
if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")
