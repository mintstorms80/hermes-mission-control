# Inter-Agent Communication Protocol

Central handoff contract for the Hermes Mission Control multi-agent fleet
(Scout → Scribe → Reach, with Dev as platform maintainer and Orchestrator as
coordinator). All handoffs cross the `board.db` pipeline; every handoff MUST be
audited in `board.db.system_audit` with the receiving stage's `actor`.

## Pipeline

```
Trends / gap analysis
        │
        ▼
[SCOUT] ──handoff A──► [SCRIBE] ──handoff B──► [REACH] ──handoff C──► [ORCHESTRATOR/DEV]
        primary_keyword      veo_prompt                       is_published
        lsi_cluster          caption                          published_at
        potential_score      hashtags                         platform
                             script_score
```

## Handoff Schema A — Scout → Scribe

Exactly three fields. `potential_score` is an unbounded float ratio derived from
traffic/engagement signals — it is NOT on a 0.0–10.0 scale, and it is NOT
comparable to the 4.2 quality gate (that gate is `script_score`, enforced later
by Scribe/Orchestrator).

> **Amended 2026-09-27 (owner-approved, finding D.4 / F1 — contract amended,
> not the formula).** Previous wording, retained verbatim for the record:
> "*Exactly three fields. `potential_score` is a float 0.0–10.0 (Scout's own
> signal estimate, NOT the gate score — the gate is enforced later by
> Scribe/Orchestrator).*" The 0.0–10.0 bound was false: `server.py::_potential_score()`
> returns `round((search_volume / effective_creators) * (1 + growth_pct/100), 2)`
> (missing/non-positive `creators` → `_DEFAULT_CREATORS = 4415.0`; `volume <= 0`
> → `0.0`), an unbounded ratio. Measured 2026-09-27 against `board.db` read-only:
> over the 427 ingested trend terms the value ranges 0.0 … 108131.37 (388/427
> exceed 10.0); `tasks.potential_score` max = 108131.37 over 151 non-null rows.
> `potential_score` ≠ `script_score` — per `.hermes/plans/PLAN_fleet-2026-09-07-5agents.md`
> line 54: "`potential_score` (Scout) ≠ `script_score` (Scribe)". Evidence:
> `docs/HANDOFF-AUDIT.md`.

```json
{
  "primary_keyword": "string",
  "lsi_cluster": ["keyword_a", "keyword_b"],
  "potential_score": 45926.39
}
```

- `primary_keyword`: the winning keyword from trend/gap analysis.
- `lsi_cluster`: semantically related terms to weave into the script.
- `potential_score`: Scout's unbounded traffic/engagement ratio
  (`search_volume / effective_creators × (1 + growth_pct/100)`), not a 0–10
  score and not comparable to `script_score`/the 4.2 gate. The example value
  above is a real measured row (illustration of shape only); the previous
  example `7.4` implied the false 0.0–10.0 bound and was replaced on
  2026-09-27 (owner-approved D.4/F1). Evidence: `docs/HANDOFF-AUDIT.md`.

## Handoff Schema B — Scribe → Reach

Exactly four fields. A `script_score ≥ 4.2` (Orchestrator gate) is REQUIRED before
this handoff is authorized; Scribe does not publish, it ships the publishing kit.

```json
{
  "veo_prompt": "single ▸ VEO ПРОМПТ block (Step-10 format)",
  "caption": "publish-ready caption string",
  "hashtags": ["#tag1", "#tag2", "#tag3"],
  "script_score": 4.6
}
```

- `veo_prompt`: the final approved Veo-3 prompt (Step-10 format, gated by
  `veo_scan()` / `structure_scan()`).
- `caption`: human-readable, publish-ready.
- `hashtags`: array of strings, no leading `#` in peers if the consumer prefers
  bare tags — declare the convention in the receiving stage and stay consistent.
- `script_score`: Scribe's evaluation (0.0–10.0). Values below 4.2 signal that
  this handoff is a DRAFT, not approved content.

## Handoff Schema C — Reach → Orchestrator/Dev

Exactly three fields. Reach is the ONLY stage that mutates external publish
state; Orchestrator/Dev read the result.

```json
{
  "is_published": true,
  "published_at": "2026-08-16T14:00:00Z",
  "platform": "telegram"
}
```

- `is_published`: boolean. `false` + empty/`null` fields = publish failed.
- `published_at`: ISO-8601 UTC timestamp. `null`/absent when not published.
- `platform`: one of `telegram`, `discord`, `tiktok` (future channels must be
  added here before use).

## Handoff Schema D — Analyst → Orchestrator (dashboard bus)

Dashboard-only. Analyst explains `runs.db` analytics and tells Orchestrator what to do next.

```json
{
  "weak_axis": "arc_integrity",
  "avg_score": 3.65,
  "threshold": 4.2,
  "recommendation": "Пусни един измерен прогон в generation режим",
  "next_agent": "scribe"
}
```

- Triggered by `Analytics → 🤖 Обясни ми` (free `nvidia/nano-omni`).
- Persisted as `system_audit` row `actor='agent:analyst'`.
- Orchestrator reads it on next `Планирай следващ ход`.

## Handoff Schema E — Any → Chat (cross-tab context)

Dashboard-only. Chat agent receives cross-tab snapshot with every user question.

```json
{
  "q": "какво да правя днес?",
  "context": {
    "overview": {"sessions": 5, "agents": "scout:idle, scribe:active"},
    "trends_top": ["funny cats", "dog tricks"],
    "studio_top": ["кучето избира:4.85"],
    "tasks_pending": 3,
    "library_docs": 12
  }
}
```

- Produced by `Chat` таб `sendChat()` (free `nvidia/nano-omni`), persisted in `board.db.chat`.
- Every other agent's latest output is visible to Chat via `D` snapshot.

## Dashboard Bus — `/api/agents/*`

Free-model agents do NOT call each other directly. They talk through `board.db`:

```
Trends Scout (free nano) ──A──► Studio Scribe (free nano) ──B──► Tasks Reach
      ▲                           │                              │
      └───────── Orchestrator (free super-120b, най-мощният free) ◄─┘
              ▲           │            ▲
        Analyst (nano)  Dev (nano)  Librarian/SessionGuard/Chat (nano)
```

- Transport: `studio/agent_runner.py` (stdlib, mirrors `loop.py` fallback logic) + `studio/agents.json` (single source of truth).
- Endpoints: `POST /api/agents/run` (one agent, 2s rate limit per agent), `GET /api/agents/status` (cfg + audit + queue).
- All calls are free (`:free` suffix) — verified 07.09.2026: only 16 `:free` exist on OpenRouter for this key; all agents map to them (`nemotron-super-120b:free` for orchestrator, `nano-omni` for most others, `liquid` for critic).
- Audit: every `/api/agents/run` writes `system_audit` `actor='agent:<name>'`.

## Compatibility Rules

1. A downstream stage MUST tolerate every field missing/`null` and treat it as
   "no data", never crash.
2. Schema changes are additive only; renames/removals require a version bump in
   this header and sysadmin approval via audit log.
3. Every handoff (A, B, C) MUST produce exactly one `system_audit` row. Correlation
   is by the shared `primary_keyword` (Handoffs A→B) and by `platform`+`published_at`
   (Handoff C).
4. `script_score ≥ 4.2` is the hard handoff-B gate. Reach MUST refuse to publish
   below it and report back with `is_published=false`.