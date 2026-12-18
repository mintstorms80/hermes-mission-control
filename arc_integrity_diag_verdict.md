# arc_integrity draft-file diagnostic — closure note (22.08.2026)

Mirrors the veo_feasible Checkpoint 6 protocol (veo_feasible_diag_verdict.md).
READ-ONLY diagnostic: no code touched, rubrics.json untouched,
VEO-FEASIBLE-FEATS.staging.md untouched (`py_compile studio/loop.py` clean).

## Verdict: DISCRIMINATES — 08-11 §3 premise disproven

hermes-status-2026-08-11.md §3 claimed arc_integrity gave IDENTICAL scores
(2.0) for an extreme (broken) draft vs a control (clean) draft, never isolated
from veo_feasible, never re-run under production critic config. Isolated test
under production conditions (critic GEMINI, --draft-file, --max-rounds 1):

| Draft | arc_integrity | veo_feasible | hook | audio | total | run | critic tok in |
|---|---|---|---|---|---|---|---|
| `studio/diag/arc_intact_draft.txt` | **3.0** | 3.0 | 4.0 | 6.0 | 3.70 PASS | `486b10d1dd04` | 1642 |
| `studio/diag/arc_broken_draft.txt` | **2.0** | 3.0 | 3.0 | 4.0 | 2.85 PASS | `7286702fd31f` | 1640 |

delta = 3.0 − 2.0 = **+1.0 > 0, direction correct → axis discriminates.**
Per protocol this is a binary probe; no magnitude threshold applied.

## Single-variable design

Same topic (ръждясала градинска порта под дъжд, A1), frame copied 1:1 from
draft_candle.txt. Beats 1 and 3 byte-identical between the two files; beat 2
differs ONLY in connective tissue: INTACT presses weeds fresh around the
hinge ("something passed in the night") and withholds the guest; BROKEN is
pure rust decay with zero antecedent for beat 3's key-on-handle payoff.
Parity controls measured post-hoc: shot-2 PROMPT words 67 vs 69, subject-LCS
shot1→shot2 17/17, shot1→shot9 9/9 (min 8). Both files pre-validated through
the REAL loop.py veo_scan()/structure_scan(): CLEAN (no veto short-circuit).

## Cross-check interpretation (logged caveat)

Block spec: veo_feasible "should replicate Checkpoint 6's discriminating
behavior". Measured: 3.0 / 3.0 — identical. Read here as ENVIRONMENT-HEALTH
check, not literal separation demand: this pair holds physics constant BY
DESIGN (only arc coherence varies), and Checkpoint 6's own provenance work
attributed its 3.0↔4.0 movement to theme physics, not noise. A vf delta here
would indicate bleed-through/noise, not health. Health signals present:
critic tokens 1642/1640 (>100 floor), both runs passed scans cleanly,
statuses PASSED, totals ordered sanely, target axis moved in the predicted
direction. A reader insisting on the literal clause may re-open this; the
raw data above is sufficient to re-adjudicate without a re-run.

## Secondary observations (not blockers for this binary probe)

1. Fabricated blocking_issues persist: INTACT critique cites "close-up of
   human eyes" and a "Golden Retriever with blue collar"; BROKEN cites a
   "vintage bicycle". Neither object exists in any draft (zero humans, one
   gate). Same fabrication class as the historical Yorkie. Numbers track
   input; prose does not — matches rubrics.json `_calibration` warning.
2. Non-target axes also moved: hook −1.0, audio_caption −2.0 although their
   input lines are byte-identical between drafts. Axis-level specificity is
   imperfect; only arc_integrity's movement is causally licensed by the
   manipulation. Reinforces treating this as binary, not magnitude, evidence.

## Closure per Checkpoint 10 pattern

Premise disproven → NO code change, NO rubrics.json change, arc_integrity
keeps weight 0.3 and threshold stays as configured. Note:
`script-engine-checkpoint.md` does not exist in this workspace (verified by
glob); this file serves as the closure record in its place, alongside the
predecessor's veo_feasible_diag_verdict.md.

## Deviations from block spec (approved pre-run by orchestrator)

- `--topic` appended (argparse-required, loop.py:1209–1211).
- `--max-rounds 1` forced (rubrics default is now 3; rounds 2–3 would call
  the writer and measure the model, not the text).
- `$env:HERMES_HOME = <workspace>\kbcol-home` set (prevents orphan
  save_artifact PermissionError rows outside the server session; both runs
  closed as `passed`, artifacts under kbcol-home\content\writer\).
- Beat 2 parity fix applied after orchestrator review (BROKEN shot 2 padded
  60→69 PROMPT words, ТЕКСТ 3→6 words, pure decay matter, no agent link).

## Artifacts

- `studio/diag/arc_intact_draft.txt`, `studio/diag/arc_broken_draft.txt`
- `studio/diag/diag_arc_intact.log`, `studio/diag/diag_arc_broken.log`
- runs.db runs `486b10d1dd04…` / `7286702fd31f…` (+ iterations rows)
- board.db.system_audit row `arc_integrity_draft_file_diagnostic`

---

# ДОБАВКА: Step 7 stability replication (22.08.2026, същия ден) — ВЕРДИКТЪТ ПО-ГОРЕ Е ОТМЕНЕН

Повторение на двата файла непокътнати, идентични условия (--max-rounds 1,
GEMINI, HERMES_HOME redirect, --topic, последователно):

| Draft | Прогон | vf | arc | hook | audio | общо |
|---|---|---|---|---|---|---|
| INTACT | `479673aa2eb8` | 3.0 | 3.0 | 4.0 | 6.0 | 3.70 |
| BROKEN | `0291af79b366` | 3.0 | **3.0** | **4.0** | **5.0** | 3.55 |

INTACT: нула отклонение по всичките 4 оси. BROKEN: **+1.0 по три оси
едновременно** (arc 2.0→3.0, hook 3.0→4.0, audio 4.0→5.0), vf стои на 3.0.
Наблюдаваната амплитуда на wobble е ≥1.0 точки — извън предположената
±0.0–0.5 зона на блока.

## Последици

1. **delta=1.0 от първия тест е вътре в шума на един прогон.** При
   повторението INTACT и BROKEN вече са ИДЕНТИЧНИ по arc_integrity (и двете
   3.0) — точният симптом от твърдението в §3 от 08.11 се възпроизвежда при
   новите прогоны. Първоначалната диагноза вероятно е наблюдавала реален
   шум, а не остаряло измерване.
2. **Вердикт "discriminates" е свален до "неразрешено при n=1"; поредицата
   НЕ се затваря.** rubrics.json не е пипнат; осът не е пипната. Изисква се
   n≥5 репликация на рамо преди какъвто и да е извод.
3. **veo_feasible е 3.0 във всичките 4 прогона върху два различни текста** —
   съгласува се с историческия му профил (разсейване 0.10): детермина
   поведение там, където моделните оси люлеят с цяла точка при temp 0.2.
4. **Шумът е структурен, не инцидентен:** всеки критик-позив носи свеж
   uuid nonce + review id (`loop.py:969-976`) — байт-идентична чернова
   никога не стига два пъти като еднакъв промпт. Детерминизъм без промяна
   на кода е невъзможен; само n≥1 статистика е налична.
5. Cross-ref: данните дават емпирично основание на margin≥1.5 политиката
   от Checkpoint 10 — при wobble ±1.0 нищо под ~1.5 не е решимо при n=1.

Audit: board.db.system_audit ред `arc_integrity_stability_replication`
(#2085, статус PASS — изпълнението мина чисто; PASS тук означава
"прогоните завършени", НЕ "стабилност потвърдена").
