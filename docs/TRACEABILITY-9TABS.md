# Traceability — 9-tab manual checklist (FAZA 6.3)

Audit of the nine unchecked boxes in
`.hermes/plans/2026-09-10_203351_hermes-full-rework-ui-modules.md` (lines 234-242)
against the live `index.html`.

- **Method:** static measurement only — `grep -n -i` for the exact selector / class
  token, scoped to each panel's line region. No server was started; `server.py` was
  read (never written) to identify the endpoint each missing element would need.
- **File measured:** `index.html`, 5736 lines, md5 `f83682b82f384618efa06f2d975bfec0`.
- **Panel regions:** `#p-overview` L539 · `#p-studio` L704 · `#p-analytics` L976 ·
  `#p-sessions` L1113 · `#p-tasks` L1173 · `#p-schedule` L1288 · `#p-library` L1329 ·
  `#p-trends` L1374 · `#p-chat` L1651. All 9 ids present, 1 hit each.
- **Result:** 3 fully implemented, 6 partially implemented, 0 fully absent.

| Tab | Claimed element | Present | Evidence (count + location) |
|---|---|---|---|
| Overview | 5 KPI + breakdown + feed s chips | **yes** | `.kpi` count 5 (CSS L16, container L640, `#sys-kpis` L1627, render L3809). `.kpi` container L640 holds exactly 5 cards L641-646: `#ov-runs`, `#ov-score`, `#ov-pass`, `#ov-queue`, `#ov-tok`. Breakdown: `breakdown` count 1 → `#ov-gate` "Gate breakdown" + `#ov-gate-bar` L647. Feed: `#feed` L665, rendered L2161-2172; each row emits `.badge` (L2166) + `.tag ok\|bad` (L2167) + `.ago` (L2168). `.chip` CSS L17-19, 25 hits. |
| Studio | live header + 3-round timeline + draft preview | **yes** | Live header `#st-live` L757-763: `#st-live-topic` L759, `#st-live-models` L760, `#st-live-state` L761, cross-links `#st-live-to-queue`/`#st-live-to-analytics` L762, 7-phase `.phrow` L764-772. Round timeline: `#st-live-roundrow` L777 (CSS L322 `#st-live .roundrow`), one pass/fail/`now` pip per attempted round at L2962-2974 driven by `meta.scores`; `#st-live-rounds-label` "кръг 0 / 0" L774. Draft preview: `#st-scribe` L729 → renders into `#st-result` L785, `#st-body` L797, `#st-veo` L794 (L4895-4901). |
| Analytics | histogram + avg po os + sparkline | **partial** | histogram **yes**: `<canvas id="an-hist">` L1062, drawn L4241-4244 with count `#an-hist-n` L1060. avg per axis **yes**: `#an-axes` L1040, rendered L4117-4126 (axis name + track fill + `avg.toFixed(2)` + n). sparkline **NO**: `sparkline` count 0 in index.html; `spark` count 1 file-wide (CSS `.spark` L20) with the only sparkline canvas `#spark` L657 on Overview, drawn by `drawSpark()` L2228. `#p-analytics` (L976-1112) contains 3 canvases (`#an-trend` L1030, `#an-scatter` L1057, `#an-hist` L1062) and 0 spark tokens. Needs: a sparkline canvas in `#p-analytics`; `sparkline` count 0 in server.py too (only a comment L610), so the plan's own `"sparkline": [` validation row has no backing field. |
| Sessions | heatmap + duration/model koloni | **partial** | duration/model **yes**: `#p-sessions` L1113-1172 table header L1160-1161 `<th>Msgs</th><th>Duration</th><th>Tokens in</th><th>Working dir</th>` under `<th>Model</th>` L1160, body `#sessrows` L1162. heatmap **NO in this tab**: `heat` count 11, all in Overview — `#heatmap` L681 and `#heatbars` L683 inside `#heat-block` L679-684 (`ACTIVITY HEATMAP · 30 дни × 24 часа`), rendered by `renderHeatmap()` L1880-1890 from `D.activity_heatmap`; `#p-sessions` contains no heat container. Needs: a heatmap container in `#p-sessions` bound to `activity_heatmap` (server.py:4762, served by `/api/state`). |
| Tasks | swimlanes + countdown | **partial** | swimlanes **yes**: `#b-lanes-btn` L1197 (title "Swimlanes по приоритет"), `#b-lanes` L1261 (`role="region" aria-label="Задачи по приоритет"`), `renderLanes()` L2454-2472 (lanes high/medium/low), `laneCard()` L2439-2452 with status `.badge` L2448; toggle binding L2475-2478. countdown **NO**: `countdown` count 0 in index.html; `laneCard` renders status badge, potential pill, score pill and `created_at` only — no due-date field. Needs: `due_at` on the board task payload + a countdown cell in `laneCard()`. |
| Schedule | ETA + toggle | **no** | ETA **NO**: `#sched-next` L1293 is assigned a job count, `cr.count+' JOB(S) REGISTERED'` (L2534), not a next-run time; `next_run` count 0 in index.html and server.py. toggle **NO**: `class="toggle"` count 4 file-wide — L689 (`#orc-toggle` Overview), L820 (`#q-notify-l` Studio), L980 (`#an-toggle` Analytics), L1463 (`#trn-gap-l` Trends); none in `#p-schedule` (L1288-1328). Job rows show a read-only ON/OFF `.tag` (L2540) with no control. Needs: `next_run` in the cron payload and an enable/disable toggle with its own POST route. |
| Library | prompt_sets + diff + risk chips | **partial** | risk chips **yes**: `risk` count 12; `openDoc()` L2642-2659 runs the 9-rule `RISK` array L2652 and renders hits as `<span class="tag bad">` into `#docview` L2657-2658. prompt_sets **NO in this tab**: `prompt_sets` count 0 in index.html — the prompt library is mounted in the **Studio** panel (`#pl-libcnt` L837, `#pl-raw` L844, `#pl-parse` L848, `#pl-out` L854, `#pl-save` L860) reading/writing `/api/prompts` (L3567, L3591; table `prompt_sets` server.py:1524, routes server.py:4979/5188-5192); `#p-library` (L1329-1373) has no prompt_sets UI. diff **NO**: `diff` count 1 file-wide, a prose string at L3252, no diff UI. Needs: the `/api/prompts` set list rendered in `#p-library` and a shot-diff view. |
| Trends | sparkline + LSI chips + sort | **partial** | LSI chips **yes**: `#trn-lsi-chips` L1497, `renderLsiChips()` L1511 (+ hijack 1512-1530, polling 1514), `lsi` count 11. sort **yes**: `th[data-sort]` CSS L142-145, 5 sortable headers L1471 (`term`,`volume`,`growth`,`creators`,`potential`), indicator `.trn-sort-ind` L144/L1471, handlers L5181-5192. sparkline **NO**: `sparkline` count 0; `#p-trends` (L1374-1650) contains **0** `<canvas>` and 0 `spark` tokens — the Trends table is plain rows. Needs: a sparkline canvas in `#p-trends` plus a `sparkline` array on `GET /api/trends` (the plan's validation row expects `"sparkline": [`; server.py has no such field). |
| Chat | bubbles + model badge | **yes** | Bubbles: `bubble` count 0 — implemented as `.msg` rows instead. CSS `.msg` L470, `.msg.user` L472 (`align-self:flex-end`), `.msg.agent` L474 (`flex-start`), `.msg .mt` L476; container `.chatbox` `#chatbox` L1654 (CSS L467), rendered L1893-1903 from `window.CHAT` (L1895-1902). Model badge: `badge` count 14, `#chat-model` L1659 set to `via <model>` at L5029; per-message model in the meta line L1899. |

## Legend
- **yes** — every claimed element measured present in that tab → plan box ticked `[x]`.
- **partial** — at least one claimed element missing in that tab → box left `[ ]` with the gap named.
- **no** — none of the claimed elements present → box left `[ ]`.

## Ticking rule applied
Only the 3 boxes whose every claimed sub-element is measurably present were ticked
(Overview, Studio, Chat). The 6 partial boxes keep `- [ ]`; a box is not "done" because
part of it is. Missing elements and the endpoint each would need are named in the plan
line, not implemented — this audit changed no source file.

## Un-ticked gaps, condensed
| Tab | Missing | Would need |
|---|---|---|
| Analytics | sparkline | a `sparkline` array on the analytics payload + a canvas in `#p-analytics` |
| Sessions | heatmap | a heatmap container in `#p-sessions` fed by `activity_heatmap` (`/api/state`) |
| Tasks | countdown | `due_at` on the board task payload + a cell in `laneCard()` |
| Schedule | ETA, toggle | `next_run` in the cron payload; an enable/disable POST route + control |
| Library | prompt_sets, diff | `/api/prompts` set list in `#p-library`; a shot-diff view |
| Trends | sparkline | a `sparkline` array on `GET /api/trends` + a canvas in `#p-trends` |

## Out of scope
`index.html`, `server.py`, `parser.js`, `library.html`, `studio/*` and every other
`.hermes/plans` file were read at most, never written. Test baseline unchanged
(`python -B -m unittest discover -s tests -p "test_*.py"` → 151 tests OK, not re-run
here since no code changed).
