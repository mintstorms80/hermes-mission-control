# UI-AUDIT (измерено 2026-09-10, Фаза 0.3)

Builds в синхрон: HMC_BUILD=UI_BUILD=2026-09-08.fantastic-h3-v1. Сървър: down (port 51763 free) — safe за редакция.
Бекъпи: server.pre-full-rework.py, index.pre-full-rework.html, studio/loop.pre-full-rework.py. Без git в проекта (план 0.1 git branch е НЕВАЛИДЕН — ползва се .pre- конвенция).

## Маршрути (server.py, реални — не по план)
| Път | Хендлър |
|---|---|
| /api/snapshot | apply/snapshot |
| /api/board (+update/publish/delete/bulk/restore) | board fns |
| /api/trends (+status/upload/ingest/confirm/discard/use) | trends fns |
| /api/chat (GET+POST) | chat_send |
| /api/system/audit | audit |
| /api/prompts (+delete/wipe) | prompts |
| /api/studio/jobs, /api/studio/queue (+cancel/purge), /api/studio/run, /api/studio/analytics, /api/studio/analyst, /api/studio/rejected, /api/studio/report, /api/studio/export-veo | studio_* |
| /api/models, /api/model-config (GET+POST) | models_list/model_config |
| /api/content/read+save+delete | content |
| /api/agents/status, /api/agents/run | agents |
| /api/h3/fantastic/status+limits+validate+export+import | h3 |
| /api/export/runs+board+prompts, /api/import/board+prompts, /api/gateway/notify | export/import |

ЛИПСВАТ (планът ги предполага, ги няма): /api/overview/detail, /api/runs, /api/trends sparkline, /api/analytics (реалното е /api/studio/analytics).

## Табове (index.html, 9 бр.)
| Таб | Секция | Източник | Липсващи детайли |
|---|---|---|---|
| Overview | #p-overview:515 | /api/snapshot+/api/board | 5 KPI, gate breakdown, feed с chips |
| Studio | #p-studio:671 | /api/studio/jobs+queue/run, meta JSON | per-round timeline, blocking chips, veo badges |
| Analytics | #p-analytics:894 | /api/studio/analytics | histogram, avg по ос, sparkline |
| Sessions | #p-sessions:988 | sessions_data() | duration/model/tokens, heatmap 7x24 |
| Tasks | #p-tasks:1048 | /api/board | swimlanes, score badge, retry countdown |
| Schedule | #p-schedule:1141 | crons_data() | ETA, last exit, toggle |
| Library | #p-library:1182 | /api/prompts | diff viewer, regex badges |
| Trends | #p-trends:1227 | /api/trends | sparkline, LSI chips (gap: vol>10k && cr/vol<0.2) |
| Chat | #p-chat:1351 | /api/chat | bubbles, model badge |

## Фаза 1.1 — 8 паралелни read-only одита (deleg_f8bd6fbb, фон)
1 server.py routes · 2 Overview · 3 Studio · 4 Analytics+Sessions · 5 Tasks+Schedule · 6 Library+Trends+Chat · 7 loop.py+rubrics (защитен, само SKIP/need) · 8 board.db+runs.db+agents.json. Агрегат → docs/UI-AUDIT-REPORT.md, после UI-DETAIL-SPEC.md.
