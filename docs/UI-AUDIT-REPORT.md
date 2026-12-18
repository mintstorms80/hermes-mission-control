# UI-AUDIT-REPORT — агрегат от 8 паралелни одита (2026-09-10, deleg_f8bd6fbb)

Билдове в синхрон: HMC_BUILD=UI_BUILD=2026-09-08.fantastic-h3-v1. Сървър down по време на одита — safe.
Бекъпи: server.pre-full-rework.py, index.pre-full-rework.html, studio/loop.pre-full-rework.py. Без git — .pre- конвенция.

## 1 · server.py (4625l, stdlib-only)
Helpers: `_snapshot`, `ro_query` (mode=ro + query_only, fallback snapshot), `rows_to_dicts`, `safe` (never kills snapshot), `_content_path` + `_artifact_text` whitelists.
Потвърдено ЛИПСВАТ: `/api/runs`, `/api/overview/detail`. Ран-данни само през `/api/studio/jobs` (live) + `/api/snapshot` + `/api/studio/analytics`.
Missing за детайлен UI: per-round token split (usage_json се парсва и се изхвърля — оцелява само peak critic prompt_tokens); gate breakdown per round (няма threshold/verdict поле); queue latency (done[] без created/started/finished, pending са strings); per-round draft_chars серия/durations/nonce; single-run JSON endpoint (сега: scan на analytics list или md download).

## 2 · Overview (#p-overview:515)
KPI: opsfoot (f-sess/f-ev/f-err/f-today/f-up) + grid5 (s-int/s-tools/s-msgs/s-tin/s-cache) + throughput hero (tp-num/tp-sub/canvas spark, drawSpark:1662, events-only).
Конзола: radar (radardots, top-8 models), directive ticker 2.6s, host bars (cpub/memb/diskb/dbsize), gw 4-state + gwnotice, buildpill/checkBuild, orc-panel (автомат само при score>=4.2).
Feed: 14 нови, badge/tag/ago, без филтър. Предложения (reuse): run timeline = mirror на job.meta в orc-state; token sparkline = 2-ри path в drawSpark; gate bar = съществуващ .scorebar; score chips = badge pattern, праг 4.2 единствен източник.

## 3 · Studio (#p-studio:671)
Queue (#q-*): topics/go/stop/retries/notify/state/body; done-rows без score/run-id/timestamp/duration. Stalled логика вярна.
Live (#st-live + renderLive): meta topic/writer/critic/domain/phase/final_status/round/max_rounds/threshold/scores/passed/axes/error; phase chips, round pips (само pass/fail, без tooltip), axes last-round-only, err ред.
Draft: scribe пише raw textContent (без showResult път — без score header/Veo split/copy/kit); st-result/st-veo/st-kit/st-body съществуват; history #st-list вече има trail chips + axis bars + inline script.
Предложения: tooltip върху pips (готово в history:2557); blocking_issues chips под axes; veo/structure badges до phase row (данните ги има в H3 validate); elapsed mm:ss; scribe през showResult; queue done-rows + score/file от D.studio.runs.

## 4 · Analytics + Sessions
Analytics (#p-analytics:894, /api/studio/analytics:2805): 5 stat cards, 4 визуала (an-trend/drawTrend, an-axes, an-block, an-scatter/drawScatter), an-list 4 колони (Тема/Вход критик/Оценка/Действие). JSON: buckets/modes/totals_by_mode/axes_by_mode/blocking_by_mode, per-run id/topic/domain/status/final_score/rounds/threshold/created/finished/writer/critic/tokens/artifact/draft_chars/axes/blocking/trail/valid/reason/mode/critic_tokens. Валидност _classify (ok/unmeasured/critic_starved/no_iterations/abandoned), cutoff 2026-08-10.
Sessions (#p-sessions:988, sessions_data:466): Active/Idle/Dormant, modelcards≤8, donut, 4 stats, srcpills, toolbars; таблица 7 колони LIMIT 25 (без duration). Непоказвани но налични: title/branch/started/ended/end_reason/output_tokens/cache/cost/archived/pinned.
Предложения: histogram 20 buckets client-side (canvas#an-hist + drawHist ~15л); avg-per-axis таблица от AN.axes.valid (0 backend); 7x24 = slice на съществуващ 30x24 renderHeatmap (не нов); Sessions +Duration/+output_tokens без query change.

## 5 · Tasks + Schedule
Tasks (#p-tasks:1048): личен board (35: ready_for_veo 27/done 6/in_progress 1/pending 1) + kanban read-only отдолу. Карта: id/title/notes(220ch)/priority dot/created_at; Veo extras (potpill/pubpill/Copy); score в DB но НЕ се рендва; няма assignee (вярно — само kanban.db го има).
Schedule (#p-schedule:1141, crons_data:720): колони schedule/name/detail/executions(≤30)/gateway; ГАП: enabled се fetch-ва но не се рендва; sched-next без next-fire; #sched-explain чете ГРЕШЕН ключ D.crons.execs вместо D.crons.executions — винаги "all green" (root-cause, 1 ред); next_attempt_at съществува server-side (_q_next_due_in) но не се експонира; queue failed (16, next_attempt_at=NULL) невидими тук.
Предложения: swimlanes по priority (render-only); score badge до potpill (0 миграция); retry countdown mm:ss (само wiring); cron ETA + enabled toggle; fix sched-explain ключа.

## 6 · Library + Trends + Chat
Корекция: dashboard Library НЕ ползва /api/prompts — това е Studio prompt store. Library = D.content.docs + /api/content/*. library.html (206l): KEY hermes_prompt_library_v1, parse() 4 формата, RISK[] 9 regex (само там).
Trends (#p-trends:1227): ingest card, stats, trn-live queue, таблица 8 колони + използвай; gap предикат потвърден:4083 (vol>10k && cr>0 && cr/vol<0.2), toggle 4298; keyword_cluster 0/68 populated; byTerm/hist вече се строи (4045) — sparkline е безплатен.
Chat (#p-chat:1351): flat .msg.user/.agent, header ТИ/АГЕНТ·model·timestamp, POST {text,model}, models от /api/models + fallbacks.
Предложения: diff viewer side-by-side от shots[] (без fetch); RISK[] port 9 патерна в docview header (verbatim const); trend sparkline inline-SVG от hist; LSI chips split по ,; chat bubbles CSS-only + colorFor(model).

## 7 · loop.py + rubrics + model-config (ЗАЩИТЕНИ — verdict: SKIP фаза 5)
Vetoes само: veo_scan (regex:) + structure_scan (форма:) + fantastic H3-only. max_tokens 6000/t0.2. Provider ред правилен (split-base след provider). Config: nemotron-nano-omni writer + liquid critic, openrouter.
Оси video: veo_feasible .30/arc_integrity .30/hook .25/audio_caption .15, passed = weighted>=threshold AND no blocking. Critic schema: blocking_issues≤5/improvements≤3/verdict/scores. Iterations пази: score_total/passed/scores_json/blocking_json/critique_json(20k)/draft_chars/usage_json{writer,critic}. Meta scored: scores/axes/verdict.
ДИСКРЕПАНЦИЯ: rubrics.json video threshold = 2.8, не 4.2 — 4.2 живее само в проза/история. Без редакция (защитен файл) — нужен canonical отговор.
SKIP: blocking_issues/improvements се вадят от critique_json — нови колони = нова схема за 0 нова информация.

## 8 · DB + roster (read-only, mode=ro)
tasks 35 / prompt_sets 0 (празна — нищо за expose) / trends 68 / chat 4 (тест junk) / studio_queue 45 (completed 29/failed 16) / system_audit 15427 (requeue/defer шум 14.5k, чети с LIMIT + NOT IN филтър) / runs 178 (passed 126 avg 4.37, ROUTER_ERROR 22, NULL score 11) / iterations 197 (blocking 66, стари 6-осни vs нови 4-осни scores_json — парсвай generic).
agents.json = single source, 10 агента (orchestrator/scribe/critic/scout/analyst/session_guard/dev/librarian/reach/chat), всички openrouter :free.
No-migration expose list: runs всички колони + iterations (round/score/passed/draft_chars/created + scores_json/blocking_json/critique_json.blocking_issues+improvements/usage_json.writer) + tasks (title/status/priority/score/potential_score/created/updated) + queue (topic/status/domain/attempt/exit_code/cluster/suffix/created/started/finished) + trends terms_json + audit (LIMIT 100, без requeue/defer) + agents.json статично. НЕ expose: prompt_sets.*, tasks.notes/is_published, chat.

## Конфликти/решения
- Agency roster (GIS/reddit) е ирелевантен — ползван е план-слайс паралелизъм вместо персони.
- /api/overview/detail + /api/runs НЕ трябват (YAGNI) — snapshot + /api/studio/analytics + jobs покриват; нужен е само 1 wiring (usage/latency SELECTs) + 1 bugfix (sched-explain ключ).
- Фаза 5 SKIP. Праг 2.8 vs 4.2 — отворен въпрос преди Фаза 6.
