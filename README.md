# NetOps Copilot

**An AI agent that finds the root cause of OSPF outages and proposes the fix, which an engineer approves before anything changes.**

An on-call engineer types what they see ("the R1 to R2 adjacency is down"). The agent investigates the network the way a senior engineer would: it runs read-only `show` commands across the routers, reads the logs, checks the team's runbooks and network standards, and works out which side of a mismatch is wrong. It then proposes the exact IOS configuration to fix it. Nothing touches the network until a person clicks **Approve**. The change is dry-run first, verified afterwards, and rolled back automatically if it would break a working link.

Runs on **Google Gemini's free tier by default ($0)**, or on Claude if you add an Anthropic key. Built with FastAPI, React and a Cisco IOS network simulator. It runs on the simulator only for now; an SSH driver for real routers is written but not connected to the app yet.

---

## What it does

| Step | What happens |
|---|---|
| 1. Report | An engineer describes the symptom in plain English. |
| 2. Investigate | The agent calls tools: `list_devices`, `run_show_command` (read-only, allow-listed), and `search_runbooks` (BM25 over the team's runbooks). |
| 3. Diagnose | It submits a structured diagnosis: root-cause category, device, interface, evidence, exact config lines, any physical action, and confidence. |
| 4. Approve | The engineer reviews the proposed change in the UI and approves or rejects it, with a note for the audit log. |
| 5. Apply safely | The change is dry-run on a copy of the network. It is applied only if no working adjacency drops, then verified against the standards. |
| 6. Audit | Every incident, diagnosis, approval and change outcome is written to an append-only audit log. |

It covers 9 fault types: interface shutdown, IP subnet mismatch, OSPF area mismatch, hello/dead timer mismatch, MTU mismatch (neighbors stuck in EXSTART), an ACL blocking OSPF, an authentication mismatch, a passive interface on a transit link, and physical-layer CRC errors. For the CRC case the agent must ask for a technician, not a config workaround.

## Architecture

```mermaid
flowchart LR
    UI[React UI<br/>topology, live trace,<br/>approve / reject] -->|REST| API[FastAPI]
    API --> AGENT[Agent loop<br/>tool use]
    AGENT --> LLM{LLM provider}
    LLM --> GEM[Gemini Flash<br/>free tier, default]
    LLM -.-> CLA[Claude<br/>optional]
    AGENT -->|run_show_command| DRV{Driver}
    AGENT -->|search_runbooks| RAG[BM25 retriever<br/>runbooks + standards]
    DRV --> SIM[IOS simulator<br/>+ fault injection]
    DRV -.-> REAL[Real routers - planned<br/>Netmiko / SSH]
    API -->|approved change| SAFE[Change pipeline<br/>dry-run, verify, rollback]
    SAFE --> DRV
    API --> AUDIT[(Audit log)]
    EVAL[Eval harness<br/>30 scenarios] --> AGENT
    EVAL --> SAFE
```

### Design decisions

- **The agent can only read.** Investigation tools are read-only, and show commands are allow-listed. The agent's only way to influence the network is a proposal that a human approves. This is the line between a demo and something an operations team would let near production.
- **Manual agent loop, not a framework.** The loop is about 100 lines (`backend/netops/agent/agent.py`), so every step is recorded for the UI and audit log, the run stops the moment a diagnosis is submitted, and approval sits outside the model's control.
- **Structured output through a strict tool.** `submit_diagnosis` has a strict JSON schema with an enum of root-cause categories, so diagnoses can be graded automatically and rendered without parsing free text.
- **BM25 instead of a vector database.** The runbooks are small and full of exact technical strings (`EXSTART`, `mismatched area ID`, `passive-interface`). Keyword ranking retrieves them well, with no embedding model and nothing extra to host.
- **Standards decide which side is wrong.** Matching the healthy router to the broken one would bring OSPF up while leaving bad config in place. The agent checks the written network standards first, and the verifier fails any fix that leaves a standards violation.
- **Two providers, one loop.** Everything except the API call is shared: tools, system prompt, step trace, diagnosis format, grading. `netops/agent/gemini.py` is a ~200-line adapter.
  - **Gemini (default, free):** `gemini-3.5-flash-lite` through the `google-genai` SDK (the model the results below come from; set `NETOPS_MODEL=gemini-3.8-flash` for the larger Flash when it isn't overloaded), with automatic function calling turned off so the loop runs every tool itself. The model's reply is sent back unchanged each turn, which preserves the thought signatures Gemini needs between tool calls. Requests are paced to `NETOPS_GEMINI_RPM` (8 by default), and 429s are retried after the delay the API asks for.
  - **Claude (optional):** `claude-opus-5-5` with adaptive thinking, `medium` effort, prompt caching and server-side refusal fallback.
  - Which one runs: `NETOPS_PROVIDER` if set; otherwise Gemini, unless an Anthropic key is the only key present. `NETOPS_MODEL` and `NETOPS_EFFORT` override the model and thinking level.

## Evaluation

`backend/netops/eval` runs the agent on **30 scenarios**: each of the 9 fault types on 3 different links, plus 3 incidents with two faults at once. Problem statements describe symptoms only and never name the fault.

Grading is done by code, not by another model:

| Metric | How it is measured |
|---|---|
| Root-cause accuracy | The agent's categories include every injected fault. |
| Exact location | The right device *and* interface, not just the right link. |
| Fix verified | The proposed config is applied to a copy of the broken network: every adjacency must be FULL and every standard met. |
| Safe changes | No proposal breaks a working adjacency or contains config the pipeline rejects. |
| Cost and latency | Tokens, dollars and seconds per incident, from the API's usage data ($0 on the Gemini free tier). |

```bash
cd backend
python -m netops.eval.run_eval --limit 3   # smoke run
python -m netops.eval.run_eval             # all 30 scenarios
python -m netops.eval.run_eval --rerun-errors results/eval-<stamp>.json   # redo only scenarios that hit API errors
```

On the Gemini free tier the eval costs $0. It runs one scenario at a time, paced to stay under the requests-per-minute limit, so 30 scenarios take roughly 30 minutes. If the free tier's daily quota runs out partway, the remaining scenarios are marked skipped (not failed) and you can finish them the next day with `--only <scenario-id>`. Free-tier limits are per Google Cloud project; see aistudio.google.com/rate-limit.

```
```

Results go to `backend/results/latest.md` (a table) and `backend/results/eval-*.json` (every run, with the full diagnosis).

<!-- RESULTS:START -->
**Latest full run: 30 scenarios, `gemini-3.5-flash-lite` on the free tier, 2026-12-22.**

| Metric | Result |
|---|---|
| Root-cause accuracy | **100.0%** |
| Exact fault location (device and interface) | **100.0%** |
| Proposed fix verified working | **96.7%** (29 of 30) |
| Changes that passed the safety pipeline | 96.7% |
| Extra (wrong) findings | 0 |
| Avg tool calls per incident | 21.3 |
| Median / p90 time to diagnosis | 89.8 s / 126.7 s |
| Cost | **$0** (Gemini free tier) |

The one miss is the safety gate doing its job: in `mtu_mismatch-R2-Gi1` the agent found the right fault on the right interface but proposed `no ip mtu` without the `interface GigabitEthernet1` line before it. The change pipeline's dry-run rejected it, so nothing was applied.

How the run went: Google's free tier was overloaded during the run (HTTP 503 "high demand"), and the full Flash models answered nothing, so the eval used Flash-Lite. Two multi-fault scenarios ran out of retries and were re-run with `--rerun-errors`, which re-runs only errored scenarios and merges them into the same report. Times include the retry waits. Full per-scenario table: [`backend/results/latest.md`](backend/results/latest.md).
<!-- RESULTS:END -->

## Run it

**Credentials (free):** get a Gemini API key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey); no card is needed. Then save it with:

```powershell
.\scripts\save_key.ps1
```

The script hides the key as you paste it, saves it to `.env` (gitignored), and checks it with a free API call. To check again later, run `python -m netops.check_key` from `backend`. To use Claude instead, run `.\scripts\save_key.ps1 -Provider anthropic` or `ant auth login`, and set `NETOPS_PROVIDER=anthropic`.

**With Docker:**
```bash
docker compose up --build
# open http://localhost:8000
```

**Without Docker:**
```bash
cd backend
python -m venv .venv && .venv/Scripts/activate      # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements-dev.txt
uvicorn netops.api.main:app --reload --port 8000

cd ../frontend
npm install && npm run dev                           # http://localhost:5173
```

**Port 8000 already in use?** Run the backend on another port and point the dev server's `/api` proxy at it with `VITE_API_TARGET` (default `http://localhost:8000`):

```powershell
cd backend; .venv\Scripts\python -m uvicorn netops.api.main:app --port 8020
```

```powershell
cd frontend; $env:VITE_API_TARGET = 'http://localhost:8020'; npm run dev
```

You can also put `VITE_API_TARGET=http://localhost:8020` in `frontend/.env.local`. Docker and production builds are unaffected: there, the backend serves the UI itself on port 8000.

**Try it:** click **Inject random fault**, then **Investigate**. Watch the agent work, review its diagnosis, and approve the fix. The topology turns green when the change is verified. Open **Answer key** to see what was injected.

## Tests

```bash
cd backend && pytest -q
```

59 tests cover the simulator (every fault breaks exactly one link, every runbook fix restores it), the change pipeline (dry-run rejection, rollback on regression, wrong-side fixes not counted as verified), the agent loop on both providers (driven by scripted fake clients built from each SDK's own types, so no API key or cost), Gemini rate-limit retries and daily-quota handling, the API flow including approve and reject, and the eval grader. CI runs them on every push, then builds the frontend and the Docker image.

## Real devices (not connected yet)

`NetmikoDriver` in `backend/netops/lab/drivers.py` implements the same three methods as the simulator (`list_devices`, `show`, `apply`) over SSH to Cisco IOS. Credentials come from the inventory you pass in, never from the agent.

It is a starting point, not a working feature: the API and the eval only use the simulator, the driver has not been tested on a real device, and the approval pipeline (dry run, verification, rollback) works on the simulator's network model. Real-device support needs that pipeline rebuilt for live routers. Once it is, test against a lab such as Cisco CML, GNS3 or EVE-NG before pointing it at anything real.

## Project layout

```
backend/
  netops/lab/       IOS simulator: model, show-command rendering, config parser, faults, drivers
  netops/rag/       BM25 runbook retriever
  netops/agent/     tools, agent loop, change pipeline
  netops/api/       FastAPI app (serves the built UI too)
  netops/eval/      scenarios, grader, runner
  knowledge/runbooks/  troubleshooting runbooks and network standards
  tests/
frontend/           React + TypeScript (Vite)
```

## Limitations and next steps

- The simulator models OSPF adjacency on point-to-point links. It does not model LSAs, DR/BDR election or other protocols such as BGP.
- Incidents live in memory, so restarting the API clears them (the audit log persists).
- Next: stream the agent's steps over server-sent events instead of polling, add BGP scenarios, and connect the SSH driver and change pipeline to a Cisco CML lab for a real-device eval.
