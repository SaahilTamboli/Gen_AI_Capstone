# MSME-Incentive Saathi — LangGraph Skeleton & MCP Stubs (Days 2–3)

**Owner:** Team Member 3 (Agents & Orchestration Engineer)

Clean, modular LangGraph skeleton with SQLite checkpointing, visible plan + replanning, an `interrupt()` approval gate before `mock-portal.submit_application`, and lightweight MCP stubs so teammates can plug in their work directly.

---

## Codebase Structure

```text
msme_saathi/
├── state.py              # Typed EnterpriseProfile, ExecutionPlan, and MSMEState
├── checkpointer.py       # SQLite checkpointer (`SqliteSaver`) for crash/resume
├── graph.py              # StateGraph wiring, conditional routing, and Mermaid export
├── tools/
│   └── mcp_stubs.py      # Stub functions mirroring the 4 FastMCP servers (Team Member 2 plugs in here)
└── agents/
    ├── supervisor.py     # Visible plan + conditional routing + replanning branches
    ├── intake.py         # EnterpriseProfile intake + targeted follow-up question
    ├── eligibility.py    # Policy search + deterministic rule-engine calls
    ├── documents.py      # Document checklist + mismatch check
    └── application.py    # Draft -> Approval Gate `interrupt()` -> Submit -> Final reply (Team Member 4 plugs in here)
scripts/
└── demo.py               # End-to-end Akola Marathi demo with simulated SQLite restarts
tests/
└── test_graph.py         # Pytest suite (E2E, SQLite crash/resume, edit replan, reject, broaden replan)
```

---

## Where Teammates Plug In

- **Team Member 2 (Knowledge, Memory & Tools):** Replace the stub functions in `msme_saathi/tools/mcp_stubs.py` with `langchain-mcp-adapters` tools from the 4 FastMCP servers (`msme-policies-kb`, `rule-engine`, `doc-check`, `mock-portal`). Agent nodes already consume plain JSON dicts matching those signatures.
- **Team Member 4 (Control, Security & Deployment):** The local API runner owns HTTP resume, the approval gate signs exact drafts, and the tool boundary handles dispatch and audit. Use the handoff below to connect team adapters.
- **Team Member 1 (Product & Evaluation):** Drive golden personas through `build_graph(checkpointer=...)` and inspect `verdicts`, `questions_asked`, `plan.replans`, and `submission_result`.

---

## Run Tests & Demo

### Role 4 local API

```bash
python -m pip install -e ".[dev]"
python -m uvicorn msme_saathi.api:app --no-access-log
```

With Docker, run `docker compose up --build` from the repository root.
Open `http://127.0.0.1:8000/` for the interactive demo and `http://127.0.0.1:8000/docs` for the API. The demo uses synthetic policies and the local mock portal. Try the health and legacy chat endpoints using the commands below. On Windows, use `curl.exe` if PowerShell aliases curl.

```bash
curl http://127.0.0.1:8000/health/live
curl http://127.0.0.1:8000/health/ready
curl -H 'Content-Type: application/json' -d '{"message":"Which schemes might apply?"}' http://127.0.0.1:8000/api/chat
```

Chat runs in stub mode. The CLI demo exercises graph approval with the local mock portal. Set `SAATHI_APPROVAL_KEY` to a private, stable random value of at least 32 bytes to keep pending review signatures valid across processes. The default signing key is process-local.

See [integration contracts](docs/integration-contracts.md) and [threat model](docs/threat-model.md).

### Test suite and graph demo

```bash
python -m pytest -v
python -X utf8 scripts/demo.py
```
