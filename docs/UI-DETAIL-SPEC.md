# UI-DETAIL-SPEC (9 таба, reuse-first, без нови deps)

Инварианти: server.py stdlib-only; index.html single-file (patch с уникални anchors, никога write_file); loop.py/knowledge/rubrics НЕ се пипат (Фаза 5 = SKIP); HMC_BUILD+UI_BUILD се bump-ват заедно; сървърът се спира преди редакция на server.py (Windows lock), старт САМ ръчно (run-hidden.vbs).

## Overview (#p-overview)
KPI row: Runs 24h / Avg Score / Pass Rate / Queue Depth / Tokens 24h — всеки .num + .fine + .track>.fill; данни: /api/snapshot + /api/studio/analytics (без нов endpoint). Gate breakdown bar: един .scorebar от последните scored axes, veto = червен tint (съществуващ CSS). Recent feed: съществуващите 14 + score chips (badge pattern, праг 4.2 единствен). Run timeline mirror: phase + lastScore от job.meta в orc-state (1 ред). Token sparkline: 2-ри stroke в drawSpark. Poll: съществуващите цикли (snapshot + SSE), без нов таймер.

## Studio (#p-studio)
Live header: topic (copy) + writer/critic/domain badge + state `phase · verdict · mm:ss` (j.elapsed_s → mm:ss). Phase chips съществуващи; до regex/structure chips — veo_scan/structure_scan outcome badge (чисто/N находки, данните от H3 validate пътя). Round pips: title="кръг i · X.XX" (копирано от history:2557). Под axes: blocking_issues chips (от meta.blocking_issues или axes.filter(blocking)). Draft preview: съществуващите st-veo/st-kit/st-body; scribe минава през showResult (Veo split + kit + copy), meta = "чернова · Scribe" (не се смесва с measured). Queue done-rows: + score + artifact file (от D.studio.runs) → кликабилно към history.

## Analytics (#p-analytics)
Histogram: canvas#an-hist, 20 buckets 0–10 step 0.5, client-side от AN.runs[].final_score с текущия valid/mode филтър; drawHist() ~15л до drawTrend. Avg-per-axis таблица от AN.axes.valid (avg/min/max/n/blocked) — същия масив като баровете. Sparkline runs/ден: съществуващ an-trend. Филтри: an-toggle + an-modes (не се пипат). Export an-csv/an-json + analyst an-ask — непокътнати.

## Sessions (#p-sessions)
+ Duration колона (last−started, всичко в payload) + output_tokens (в payload). Heatmap: НЕ нов — slice на renderHeatmap 30x24 → 7x24 вариант от D.activity_heatmap. Donut/modelcards/srcpills/toolbars — непокътнати.

## Tasks (#p-tasks)
Swimlanes по priority вътре във всяка status колона (high/medium/low, pc цветове, render-only, O(n) при 35 реда). Score badge S X.XX до potpill (t.score вече в DB). Countdown: mm:ss до retry от next_attempt_at само когато wiring-ът от Фаза 2 го експонира; дотогава — скрит (не placeholder). DnD/bulk/add/edit — непокътнати.

## Schedule (#p-schedule)
Cron таблица + enabled pill (вече в payload — само render) + toggle (jobs.json write път, втора стъпка). Next ETA: парс на schedule expr или raw expr текст (без lib). Executions ≤30 + gateway блок — непокътнати. BUGFIX (1 ред): D.crons.execs → D.crons.executions в #sched-explain.

## Library (#p-library + library.html)
Dashboard: prompt_sets таблица (след Фаза 2 ако се напълни; сега 0 реда → empty state) + diff viewer side-by-side от shots[] + regex badges (RISK[] 9 патерна, verbatim port от library.html в docview header). library.html: header libcnt + RISK legend + per-shot chips + copy-per-shot/copy-all + search highlight; KEY hermes_prompt_library_v1 непокътнат; parse() 4 формата непокътнат.

## Trends (#p-trends)
Sparkline колона: inline-SVG от byTerm/hist (вече построен в loadTrends). LSI chips: split на keyword_cluster по , → кликабилни chips към cluster полето + brief-term. Sort (TRN_COLS/TRN_SORT) + gap toggle + потенциал формула — непокътнати. keyword_cluster 0/68 — без server-side editing преди fix.

## Chat (#p-chat)
Bubbles CSS-only (десен user / ляв agent) + model badge colorFor(model) + timestamp (вече в header). {text,model} POST + /api/models + fallbacks + localStorage — непокътнати. Без markdown в чата (md() съществува, добавя се при 2 paste-а с код).

## Фаза 2 (сървър, минимална — 1 wiring + 1 fix, без /api/overview/detail и /api/runs)
2.1 SELECTs в studio_analytics()/studio_data(): добави usage_json split (writer in/out, critic in/out) + per-round durations — колоните ги има, само се четат. 2.2 queue_status(): pending като обекти {topic,created_at} + done[] +created_at/started_at/finished_at + _q_next_due_in в payload. Без нови маршрути. Проверка: curl /api/studio/analytics | grep usage; curl /api/studio/queue | grep next_due.

## Отворено преди Фаза 6
Праг canonical: rubrics.json video threshold 2.8 vs документирано 4.2. Без редакция до отговор — тестовете в 6.1 assert-ват текущото поведение, не прага.
