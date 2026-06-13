# KubeSentinel Live Dashboard

A futuristic, neon-on-dark web dashboard that visualizes the LangGraph agent
operating in real time. It is served by the existing FastAPI app — no separate
frontend toolchain, no Node, one command.

![KubeSentinel Dashboard](assets/dashboard.png)

> Screenshot placeholder — capture `/dashboard/` after launching (see below) and
> save as `docs/assets/dashboard.png`.

---

## Launch

```powershell
py -3.12 -m agent.cli dashboard
# → http://127.0.0.1:8000/dashboard/
```

Options: `--host`, `--port/-p`, `--reload`. The dashboard is mounted on the same
FastAPI app as the Alertmanager webhook, so `/health` and `/webhook/alert` keep
working alongside it.

---

## What you see

- **Status pill** — `SIMULATED` or `LIVE` (see modes below).
- **Scenario launcher** — click `OOMKilled`, `HighErrorRate`, `ImagePullBackOff`,
  or `HighLatency` to trigger a run.
- **Agent pipeline** — the 8 LangGraph nodes grouped into DETECT → REASON → ACT.
  Each node lights up and pulses as its Server-Sent Event arrives, then locks in
  with a ✓. The conditional route actually taken (`remediate` ≥ 0.70,
  `re-investigate` < 0.40, or `escalate`) is highlighted.
- **Confidence gauge** — animated radial gauge; color shifts green/amber/red
  against the routing thresholds.
- **Root Cause Analysis** — the diagnosis, the proposed fix (type badge, target,
  and the exact `kubectl`/diff/config snippet), and the full markdown RCA report.
- **RAG runbook hits** — retrieved runbooks with cosine-similarity bars.
- **Metrics row** — measured MTTR, test count, core coverage, and RAG similarity
  range from [docs/metrics.md](metrics.md).
- **Recent runs** — click any past run to replay its result.

---

## How it works

`POST /api/demo/{scenario}` and `GET /api/demo/{scenario}/stream` drive the real
compiled LangGraph state machine via `graph.stream(stream_mode="updates")`. Each
node's update is captured into an in-memory run record and emitted as one SSE
event, which the browser consumes with `EventSource` to animate the pipeline.

| Endpoint | Purpose |
|---|---|
| `GET /api/metrics` | Mode, scenario list, node order, measured metrics |
| `GET /api/runs` | Recent run summaries (most recent first) |
| `GET /api/runs/{id}` | Full run detail (events, diagnosis, fix, RCA, RAG hits) |
| `POST /api/demo/{scenario}` | Run a scenario to completion, return the record |
| `GET /api/demo/{scenario}/stream` | Same run, streamed as SSE node events |

The run store is a bounded, in-process ring buffer — intentionally
**non-persistent**. This is a portfolio dashboard, not an incident system of
record; history resets when the process restarts.

---

## Simulated vs Live

The dashboard demo is a **synthetic showcase**: it always uses `MockToolkit`
(canned incident data) and a scripted retriever (canned runbook hits aligned
with the seed runbooks), so it runs instantly and **fully offline** with no
Supabase or cluster dependency. The only component that can go live is the
reasoning LLM:

| Mode | When | Reasoning |
|---|---|---|
| **SIMULATED** | No `OPENROUTER_API_KEY`, or `DASHBOARD_SIMULATE=true` | Deterministic scripted `ReasoningOutput` per scenario |
| **LIVE** | `OPENROUTER_API_KEY` set and `DASHBOARD_SIMULATE` off | Real Llama-3.3-70B via OpenRouter (the same path as the CLI `demo`) |

- Set `DASHBOARD_SIMULATE=true` in `.env` to force the deterministic offline
  showcase even when a key is present (useful for reliable recruiter demos).
- In LIVE mode there is no artificial per-node delay — real LLM latency
  dominates (~55s/call on the free tier; see [metrics.md](metrics.md)).
- The scripted model is **never** a silent stand-in for a real run: the CLI
  `demo` command still requires a real key, and the UI badge always states which
  mode produced a result.

The real RAG store, real cluster, GitHub PRs, and Slack approval gate are
exercised by the `live` CLI command and the webhook autotrigger — see
[demo-flow.md](demo-flow.md) and [safety-boundaries.md](safety-boundaries.md).
