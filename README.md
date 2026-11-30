# ReliefNet — Multi-Agent Disaster Management System

University semester project for **Agent Based Modeling** (LangChain & LangGraph).

**Research question:** How can multiple autonomous agents distribute limited rescue resources *fairly and efficiently* during a flood, compared with a traditional first-come-first-served (FIFO) rule system?

## Architecture
```mermaid
flowchart TD
  UI[React + Leaflet Dashboard] -->|REST + WebSocket| API[FastAPI]
  API --> SIM[Mesa-compatible ABM Core - pure Python]
  SIM --> LG[LangGraph Coordinator Graph]
  LG --> R[Rescue Agent] ; LG --> S[Supply Agent] ; LG --> H[Hospital Agent] ; LG --> M[Monitoring / Fairness Agent]
  M -->|unfair? re-plan cycle| LG
  LG --> LLM[LLM Factory: Gemini free -> OpenRouter free -> Mock offline]
  API --> DB[(SQLite default / PostgreSQL via DATABASE_URL)]
```

**ABM choice:** Mesa is in `requirements.txt` and the simulation follows Mesa's model/agent/step pattern, but the core is implemented in clean pure Python (`backend/app/simulation.py`) so the run never breaks on Mesa version API changes. Victims are cheap rule-based agents (not LLM calls) — only the 5 coordinator-level agents use the LLM, mirroring the hybrid design in the Generative Agents literature.

**Charts:** Recharts is used instead of Plotly.js — Plotly's bundle is heavy and brittle in Vite builds; Recharts gives the same KPI/comparison charts reliably (allowed fallback).

**Human-in-the-loop — what is actually live:**
1. **Live in the API/UI:** when medicine is scarce and critical victims exist in multiple zones, the simulation pauses (`paused_decision`) and the dashboard shows Approve/Reject. `POST /simulations/{id}/approve|reject` resumes it.
2. **LangGraph `interrupt()` demo:** `backend/scripts/hitl_demo.py` runs a full interrupt → SqliteSaver checkpoint → `Command(resume=...)` cycle. LangGraph checkpointing defaults to SQLite; PostgresSaver is the production option with `DATABASE_URL`.

## Run WITHOUT any API key (offline demo)
```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
cd ../frontend && npm install && npm run dev   # http://localhost:5173
```
No key = deterministic mock LLM. Everything, including tests, works.

## Add FREE LLM keys (optional)
Copy `.env.example` to `backend/.env`. Primary: Google Gemini free key (Google AI Studio, `GOOGLE_API_KEY`). Backup: OpenRouter free models (`OPENROUTER_API_KEY`, model ending `:free`). **No paid OpenAI is used anywhere.**

## Docker
`docker compose up --build` (add `--profile postgres` for PostgreSQL).

## API
`GET /health` · `POST/GET /simulations` · `POST /simulations/{id}/start|pause|step|steps|reset|approve|reject` · `GET /simulations/{id}/state|metrics|log` · `POST /compare` · `POST /hitl-demo` · `POST /chat` · `WS /ws/{id}`

**ReliefNet Assistant (`POST /chat`):** a context-aware chatbot in the dashboard (floating "Ask ReliefNet" button, bottom-right). It answers from static project knowledge (architecture, agents, metrics, performance story) plus the *live* state of the current simulation (tick, KPIs, per-zone stats, hospital occupancy, latest agent activity, pending HITL decision) injected per message. Free providers only via `llm_factory.llm_text` (Gemini → OpenRouter free → Mock); with no keys, a deterministic context-aware rule engine answers from the same knowledge + live state, so the bot works fully offline.

## Performance / speed design

A naive design calls the LLM 5–6 times **per tick** (coordinator, rescue, supply, hospital, monitor, reflection) — on a free LLM that made one live step take ~80 seconds. ReliefNet instead uses a **hybrid: LLM for strategy, rules for execution**.

- **Coordination ticks only.** The full LangGraph LLM coordination runs *only* when one of these fires: every 5th tick (`tick % 5 == 0`), fairness (Jain) **dropping** below 0.85, or a scarce-resource HITL conflict (which forces a coordination on the tick after the human decision). On all other ticks a **fast rule path** runs with **zero LLM network calls**: the deterministic rule agents act, the activity log shows entries labelled `(fast rule path — LLM coordination on tick N)`, and the **strategy from the last LLM coordination persists in simulation state** (`state.coordination.last_strategy`) and is reused.
- **Parallel LLM calls.** On a coordination tick, the four role advices (coordinator/rescue/supply/hospital) are fetched **concurrently** (thread pool) and passed into the LangGraph state; nodes — including monitor re-plan cycles — read advices from state instead of each blocking on a separate sequential call. A coordination tick costs roughly one LLM call's latency, not four-plus.
- **Timeout + graceful fallback.** Every real LLM call has a hard timeout (`LLM_TIMEOUT_SECONDS`, default 20s). A slow or hanging free provider falls back to the role's rule-based message for that tick, and the fallback is recorded in the agent activity log — a provider hang can never stall a demo.
- **Batch step endpoint.** `POST /simulations/{id}/steps` with `{"ticks": N}` (capped at 20) advances N ticks in one request and returns the final state, stopping early if a tick pauses for a HITL decision. The dashboard's Play mode uses it (3 ticks per call) instead of one request per tick.
- **Keep-alive.** `.github/workflows/keep-alive.yml` pings the Render health endpoint every 10 minutes (free on public repos) so the free instance does not spin down before a demo.
- **Caveat:** Render's free tier still spins down after ~15 min without requests and has a small CPU, so the *first* request after idle can take ~50s; the keep-alive workflow exists precisely to hide that during demos. Baseline mode is rule-only and never calls the LLM.

## Evaluation metrics (the research evidence)
Victims rescued, waiting & critical-waiting, average response time, resources remaining, hospital occupancy, **Jain's fairness index + Gini across zones**, per-zone rescued ratio. The **Comparison view** runs Baseline (FIFO, no coordinator) vs ReliefNet (severity + fairness coordinator) on the same seed and charts the difference.

## Tests
`cd backend && .venv/bin/pytest -q` — simulation tick, flood gradient, fairness metrics, LLM mock fallback, API lifecycle + comparison. All offline.

## Structure
```
backend/app/{main,simulation,agents_graph,llm_factory,metrics,db}.py, backend/tests/, backend/scripts/hitl_demo.py
frontend/src/App.tsx (dashboard, Leaflet map, charts, HITL UI, comparison)
docker-compose.yml
```
## Limitations
Synthetic Karachi-centred scenario (default 24.86, 67.0), not real disaster data; rescue capacity is a simple per-tick constant; Mesa is a pattern/dependency, core is pure Python by design (see above).
