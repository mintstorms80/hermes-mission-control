# Hermes Mission Control

Read-only dashboard for a **local Hermes desktop install on Windows**.

Built against a real machine, not a template. Every panel maps to a data source
that was verified to exist before the code was written.

---

## Quick start

1. Copy this whole folder anywhere you like, e.g. `C:\Users\<you>\hermes-mission-control\`
2. Double-click **`start.bat`**
3. Browser opens at <http://127.0.0.1:8765>

That's it. No pip, no npm, no build step, no VPS, no SSH tunnel.

`start.bat` finds Python in this order:

| # | Location |
|---|---|
| 1 | `%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe` (bundled, 3.11) |
| 2 | `python` on PATH |
| 3 | `py -3` launcher |

---

## Where the data comes from

`HERMES_HOME` is auto-detected — on this machine it resolves to
`C:\Users\<you>\AppData\Local\hermes`. Override it by uncommenting the
`set "HERMES_HOME=..."` line in `start.bat`.

| Source | Used for | Access |
|---|---|---|
| `state.db` → `sessions` | session count, tokens, cost, cwd | read-only |
| `state.db` → `messages` | activity feed, tool usage, 7-day chart | read-only |
| `state.db` → `session_model_usage` | per-model token split, donut, radar | read-only |
| `kanban.db` | Hermes' own task board | read-only |
| `projects.db` | projects + discovered repos | read-only |
| `cron/executions.db` | scheduler run history | read-only |
| `gateway_state.json`, `state/gateway.*`, `gateway-starts.log` | gateway liveness, uptime, restarts | read-only |
| `skills/` | installed skill count | read-only |
| `memories/USER.md` | stored user facts | read-only |
| `board.db` *(next to server.py)* | **your** personal task board | read-write |
| `<HERMES_HOME>/content/<agent>/*.md` | agent long-form output | read-write |

**`.env` is never opened.** It holds API keys and nothing here needs them.

### How read-only is enforced

Two layers. First a `file:...?mode=ro` URI connection plus `PRAGMA query_only=1`.
If that fails — which can happen when SQLite wants to recover a hot WAL — it falls
back to an mtime-cached snapshot copy in `%TEMP%\hermes_mc_snapshots\`. The live
file is never opened for writing on either path.

Verified: MD5 of `state.db`, `kanban.db`, `projects.db`, `executions.db` and
`gateway_state.json` were byte-identical before and after a full exercise of every
endpoint, including create/update/delete cycles.

---

## Tabs

**Overview** — gateway liveness, host CPU/RAM/disk, model-load radar, rotating
directive line, 5 stat cards, 7-day throughput sparkline, live activity feed.

**Sessions** — per-model cards with token share, token-distribution donut,
filterable session log, tool usage ranking.

**Tasks** — your personal drag-and-drop board (`board.db`, seeded with 8 real
next-steps), plus Hermes' own kanban shown read-only beside it.

**Schedule** — Hermes native cron jobs, ticker health, gateway restart history,
recent executions.

**Library** — markdown documents agents save under `content/<agent>/`.
Create, read, edit, download, delete. Renderer is built in — no CDN.

---

## What it deliberately does *not* pretend

The dashboard shows **warnings instead of fake green lights**. On a fresh install
you will see, at the top of Overview:

- *Gateway is stopped* — when the heartbeat is older than 90 seconds. Note that
  `gateway_state.json` keeps reporting `"running"` after a shutdown; the dashboard
  reconciles it against `state/gateway.lifecycle.json` plus the heartbeat, and
  trusts the heartbeat.
- *No platforms connected* — until Discord or Telegram is bound, no persistent
  agent can run, so any "5 agents online" display would be a lie.

Two counters look contradictory and both are correct:

| Counter | Meaning |
|---|---|
| **Messages** | `SUM(sessions.message_count)` — Hermes' own counter, excludes tool messages |
| **Events** | `COUNT(*)` on `messages` — every row, including `tool` and `assistant` |

They are shown separately rather than silently reconciled.

---

## Security notes

- Binds to `127.0.0.1` only. Nothing is reachable from the network.
- The content endpoints validate the agent name against a fixed list
  (`orchestrator, scout, scribe, reach, dev`) and reject any filename containing
  `/`, `\` or `..`, or not ending in `.md`. Traversal attempts were tested and
  rejected.
- Every value rendered into the DOM passes through an HTML escape first.

## Changing the port

Set `HMC_PORT` before launching, or edit `PORT` at the top of `server.py`.
The URL inside `start.bat` must match.

## Files

```
server.py     read-only backend, Python stdlib only
index.html    single-file UI, no build step
start.bat     Windows launcher
board.db      created on first run - your tasks
```

---

## Beyond the dashboard

The UI has grown to **10 tabs** (the list above describes the original five; `CLAUDE.md` holds the current file map).
The repo also contains **Script Studio**: a local two-model generator-evaluator loop for video scripts
(`studio/loop.py`, method in `studio/knowledge/SCRIPT-ENGINE-v1.md`). Everything runs locally: no cloud, no VPS.
Scripts are pasted by hand into Veo 3 (no API on the subscription plan).

## Tests

```
python -B tests/verify_all.py
```

Runs the `unittest` suite (contract: at least 271 OK), every `tests/*.cjs` except the helper `anchor_count.cjs`
(at least 17/17) and the inline-script syntax check. `pytest` is **not** used here, although `pytest.ini` exists.
On Windows set `PYTHONIOENCODING=utf-8` if your shell is not UTF-8.

On a fresh clone create the two local databases once (two tests read them):

```
python -B -c "import server; server.board_init()"
python -B -c "import sys; sys.path.insert(0,'studio'); import loop; loop.db_init()"
```

## Documentation map

| Where | What |
|---|---|
| `CLAUDE.md` | current project map, verify contract, working rules |
| `docs/MODULE-MAP.md` | auto-generated route/surface map (`python scripts/module-map.py`) |
| `docs/UI-AUDIT.md`, `docs/UI-DETAIL-SPEC.md`, `docs/TRACEABILITY-9TABS.md` | UI audits and specs |
| `docs/STUDIO-PLAN-INDEX.md`, `docs/CRITIC-AGENT-SPEC.md`, `docs/TIKTOK-SCRIPT-ESSENCE.md` | Script Studio plan and agent specs |
| `studio/knowledge/` | script-engine methodology and local deltas |

## Status of this repository

- Windows-first (batch/PowerShell launchers); Python 3 standard library only for the server.
- `board.db`, `runs.db`, logs, media and virtualenvs are deliberately **not** in git (`.gitignore`); they are created locally.
- Working logs, plans and agent-kit state of the original workspace are not part of this repository.
- License: MIT, see `LICENSE`.
