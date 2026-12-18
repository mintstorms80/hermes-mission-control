#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
critique_only.py - standalone critique retry.

Re-scores an existing draft with the Critic model only. Used by the
calibration step (CLAUDE.md, стъпка 7) where the same draft must be
scored N times against different salts / critics to separate
sigma_writer from sigma_critic.

Why this exists:
  loop.py's critic retry is built into the main run() loop (lines
  1098-1134) and --draft-file records the result in runs.db -
  contaminating the dashboard's calibration stats with retries that
  are not independent measurements.

This script:
  - imports chat, critic_system, extract_json, evaluate, _numbered,
    strip_publishing_kit, veo_scan, structure_scan, looks_dropped
    directly from loop.py;
  - constructs the same (system, user) message pair the loop uses;
  - per-attempt nonce breaks the router's content-hash dedup;
  - records every result in studio/critique_only_log.jsonl -
    never in runs.db;
  - accepts --critic / --base / --domain / --nonce / --out so any
    (draft, critic, base) combination is a clean measurement.

Stdlib only, to match loop.py's discipline (one env, no extras).

Usage
-----
  python studio/critique_only.py \\
      --draft-file "$LOCALAPPDATA/hermes/content/writer/<file>.md" \\
      --critic liquid/lfm-2.5-2.6b:free \\
      --base http://127.0.0.1:11435/v1 \\
      --nonce a8f3e91c \\
      --out studio/critique_only_log.jsonl

Each invocation appends ONE JSONL line to the output file (use
>>  or the default append mode). Repeat with a different --nonce
to get an independent score on the same draft.

Sigma_critic monitoring (LOCAL-DELTAS.md ДОПЪЛНЕНИЕ 04.09.2):
  --repeats N    run N independent measurements in one invocation,
                 each with its own --nonce. N>=2 is what feeds the
                 sigma_critic monitor in the JSONL log.
  --aggregate F  skip scoring, read JSONL file F and print
                 sigma_critic per draft_id. Alerts when sigma > 1.0.
  --rollup [F]   skip scoring, read JSONL file F (default:
                 studio/critique_only_log.jsonl) and print the MEAN
                 sigma per critic over (critic, draft) groups with
                 n >= 2 repeats - the "critic with sigma < 0.5"
                 metric (CLAUDE.md cycle 2, step 4).

Auto-fallback (LOCAL-DELTAS.md ДОПЪЛНЕНИЕ 04.09.4):
  --bases U1,U2  comma-separated list of base URLs to try in order.
                 On HTTP 4xx/5xx, RouterError, or JSONDecodeError from
                 a base, the next base is tried automatically. Overrides
                 --base when set. JSONL records add `bases_tried` and
                 `base_fallback` so the operator can audit which base
                 produced each score.

Example:
  python studio/critique_only.py \\
      --draft-file "$LOCALAPPDATA/hermes/content/writer/<file>.md" \\
      --critic gemini/gemini-3.1-flash-lite-preview \\
      --bases https://openrouter.ai/api/v1,http://localhost:20128/v1 \\
      --repeats 3

  python studio/critique_only.py \\
      --aggregate studio/critique_only_log.jsonl
"""

import argparse
import json
import os
import pathlib
import sys
import time
import uuid

# Import public functions from loop.py rather than copy them.
# loop.py has no module-level side effects (everything lives in
# main()), so the import is safe. If loop.py ever starts doing
# work at import time, gate it on a __name__ == "__main__" guard.
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loop  # noqa: E402


DEFAULT_BASE = os.environ.get("HMC_ROUTER_URL", "http://localhost:20128/v1")
KEY_ENV = "HERMES_CUSTOM_OMNY_ROUTE_API_KEY"
LOG_PATH = HERE / "critique_only_log.jsonl"


def _load_rubrics():
    rubrics_path = HERE / "rubrics.json"
    try:
        return json.loads(rubrics_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("ERROR: rubrics.json unreadable (%s)" % exc)


def _resolve_domain(rubrics, domain):
    domains = rubrics.get("domains", {})
    if domain not in domains:
        raise SystemExit("ERROR: unknown domain '%s'. Available: %s"
                         % (domain, ", ".join(sorted(domains))))
    return domains[domain]


def _build_messages(draft, topic, critic_sys, nonce):
    """Same shape loop.py uses at lines 1104-1114, minus the brief that
    is optional here (we usually know what the brief was when the
    draft was written). Subject is passed via --topic if known."""
    user_msg = (
        "Review id %s-a%d. Every line is prefixed with 'NNN| ' for transport "
        "only - ignore the prefix, it is not part of the script. The draft is "
        "reproduced in full below; if you see a hash or placeholder instead of "
        "a script, say exactly DRAFT_NOT_RECEIVED and nothing else.\n\n"
        "Brief the writer was given:\n%s\n\n"
        "--- DRAFT BEGIN %s ---\n%s\n--- DRAFT END %s ---"
        % (uuid.uuid4().hex[:8], 1,
           topic or "(brief unknown - scoring a standalone draft)",
           nonce, loop._numbered(draft, nonce), nonce)
    )
    return [
        {"role": "system", "content": critic_sys},
        {"role": "user", "content": user_msg},
    ]


def _append_log(record, out_path):
    line = json.dumps(record, ensure_ascii=False)
    with open(out_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _draft_id_from_path(draft_file):
    """Stable id for grouping repeats in the JSONL log.
    Uses the file's basename without extension so the same draft run
    from different absolute paths still groups together."""
    p = pathlib.Path(draft_file)
    stem = p.stem
    return stem.replace("\\", "_").replace("/", "_")


def _aggregate_sigma(jsonl_path):
    """Group records by draft_id, compute stddev(scores) for drafts
    with >= 2 non-dropped measurements. Emit a per-draft summary line.

    Implementation note: stddev is the sample stddev (n-1 denominator).
    Mirrors the convention used in DELTAS 04.09 (sigma_Тест4crit).
    """
    import math
    # Cyrillic in draft_id breaks cp1252 PowerShell consoles. Force UTF-8
    # so the table prints cleanly regardless of the host shell.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    by_draft = {}
    if not jsonl_path.is_file():
        raise SystemExit("ERROR: --aggregate file not found: %s" % jsonl_path)
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("dropped"):
                continue
            score = rec.get("score")
            if not isinstance(score, (int, float)):
                continue
            # derive draft_id on the fly for old records that lack it
            did = rec.get("draft_id") or _draft_id_from_path(rec.get("draft_file", ""))
            by_draft.setdefault(did, []).append(float(score))
    if not by_draft:
        print("  no scored records found in %s" % jsonl_path)
        return 0
    print("  draft_id                           n   scores          sigma")
    print("  ------------------------------------------------ ---------------")
    n_alert = 0
    for did, scores in sorted(by_draft.items()):
        n = len(scores)
        if n < 2:
            print("  %-35s  %d   (need >=2 for sigma)" % (did[:35], n))
            continue
        mean = sum(scores) / n
        var = sum((s - mean) ** 2 for s in scores) / (n - 1)
        sigma = math.sqrt(var)
        flag = ""
        if sigma > 1.0:
            flag = "  *** ALERT: critic noise > 1.0"
            n_alert += 1
        print("  %-35s  %d   %s   sigma=%.2f%s"
              % (did[:35], n,
                 "[" + ", ".join("%.2f" % s for s in scores) + "]",
                 sigma, flag))
    if n_alert:
        print("\n  %d draft(s) above the 1.0 sigma_critic alert threshold."
              % n_alert)
        print("  See LOCAL-DELTAS.md ДОПЪЛНЕНИЕ 04.09.2 for action.")
    return 0


def _rollup_sigma(jsonl_path):
    """Mean critic noise (sigma) per critic over repeat measurements.

    A critic's noise is only meaningful on REPEATS OF THE SAME DRAFT, so:
    group the JSONL records by (critic_model, draft_id); for every group with
    n >= 2 non-dropped, scored records compute the sample stddev (n-1, the
    same convention as --aggregate); print the per-group detail lines and the
    per-critic MEAN of those sigmas. This is the "critic with sigma < 0.5"
    metric from CLAUDE.md cycle 2, step 4 (MOD-002 CP-005).
    """
    import math
    # Cyrillic in draft_id breaks cp1252 consoles; force UTF-8, as
    # _aggregate_sigma() does for the same reason.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if not jsonl_path.is_file():
        raise SystemExit("ERROR: --rollup file not found: %s" % jsonl_path)
    groups = {}
    totals = {}
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("dropped"):
                continue
            score = rec.get("score")
            if not isinstance(score, (int, float)):
                continue
            critic = rec.get("critic_model") or "(unknown)"
            did = rec.get("draft_id") or _draft_id_from_path(rec.get("draft_file", ""))
            groups.setdefault((critic, did), []).append(float(score))
            totals[critic] = totals.get(critic, 0) + 1
    if not groups:
        print("  no scored records found in %s" % jsonl_path)
        return 0

    per_critic = {}
    for (critic, did), scores in sorted(groups.items(),
                                        key=lambda kv: (kv[0][0], kv[0][1] or "")):
        n = len(scores)
        if n < 2:
            continue
        mean = sum(scores) / n
        sigma = math.sqrt(sum((s - mean) ** 2 for s in scores) / (n - 1))
        per_critic.setdefault(critic, []).append((did, n, sigma, scores))

    print("  critic                                   groups(n>=2)  meas(n)  mean sigma")
    print("  " + "-" * 72)
    if not per_critic:
        # An empty table is a result too: state it explicitly, with counts.
        print("  no (critic, draft) groups with n of 2 or more - nothing to average.")
        print("  per-critic scored measurements: %s"
              % ", ".join("%s n=%d" % (c, totals[c]) for c in sorted(totals)))
        return 0
    for critic, rows in sorted(per_critic.items()):
        mean_sigma = sum(r[2] for r in rows) / len(rows)
        flag = "  *** sigma < 0.5 - meets the cycle-2 unlock bar" if mean_sigma < 0.5 else ""
        print("  %-40s  %11d  %7d  %8.2f%s"
              % (critic, len(rows), totals[critic], mean_sigma, flag))
        for did, n, sigma, scores in rows:
            print("        %-40s n=%d  %s  sigma=%.2f"
                  % ((did or "(no draft_id)")[:40], n,
                     "[" + ", ".join("%.2f" % s for s in scores) + "]", sigma))
    missing = sorted(set(totals) - set(per_critic))
    if missing:
        print("")
        print("  critics with no n>=2 group (single measurements only):")
        for critic in missing:
            print("  %-40s  n=%d" % (critic, totals[critic]))
    print("")
    print("  meas(n) = all scored measurements for the critic; mean sigma = mean of the")
    print("  per-(critic, draft) sample sigmas shown above (CLAUDE.md cycle 2, step 4).")
    return 0


def _score_once(base, critic, draft, topic, domain_cfg, nonce, timeout):
    """One critic call: returns (critique_dict, dropped, usage, raw_text)."""
    critic_sys = loop.critic_system(domain_cfg)
    messages = _build_messages(draft, topic, critic_sys, nonce)
    t0 = time.time()
    ctext, cu = loop.chat(base, critic, messages,
                          temperature=0.2, max_tokens=6000, timeout=timeout)
    cu = dict(cu)
    cu["elapsed_s"] = cu.get("elapsed_s", round(time.time() - t0, 2))
    try:
        critique = loop.extract_json(ctext)
    except (ValueError, json.JSONDecodeError) as exc:
        critique = {"scores": {}, "blocking_issues": ["critic returned malformed JSON"],
                    "improvements": [], "verdict": "unparseable"}
        critique["_parse_error"] = str(exc)
    dropped = ("DRAFT_NOT_RECEIVED" in (ctext or "")) \
              or loop.looks_dropped(ctext, critique) \
              or (critique.get("verdict") == "unparseable")
    return critique, dropped, cu, ctext


def main():
    # Three-mode CLI: scoring (needs --draft-file + --critic), --rollup
    # (mean sigma per critic) and --aggregate (sigma per draft_id). We
    # peek at argv first to decide which parser to build so no mode
    # rejects another mode's flags.
    if "--rollup" in sys.argv:
        p = argparse.ArgumentParser(description=__doc__,
                                    formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("--rollup", nargs="?", const=str(LOG_PATH),
                       default=str(LOG_PATH),
                       help="print mean sigma per critic over (critic, draft) "
                            "groups with n >= 2 repeats; optional JSONL path "
                            "(default: studio/critique_only_log.jsonl)")
        args = p.parse_args()
        return _rollup_sigma(pathlib.Path(args.rollup))
    score_mode = ("--aggregate" not in sys.argv)
    if score_mode:
        p = argparse.ArgumentParser(description=__doc__,
                                    formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("--draft-file", required=True,
                       help="UTF-8 file with an existing draft to re-score")
        p.add_argument("--critic", required=True,
                       help="critic model id (e.g. liquid/lfm-2.5-2.6b:free)")
        p.add_argument("--topic", default="",
                       help="original brief that produced this draft (optional, "
                            "improves critic context)")
        p.add_argument("--base", default=DEFAULT_BASE,
                       help="OpenAI-compatible base URL (default: HMC_ROUTER_URL "
                            "or http://localhost:20128/v1)")
        p.add_argument("--bases", default="",
                       help="comma-separated list of base URLs to try in order; "
                            "if one fails (HTTP 4xx/5xx, timeout, JSONDecode), "
                            "the next one is tried automatically. Overrides "
                            "--base when set. Mirrors the auto-fallback "
                            "described in LOCAL-DELTAS.md ДОПЪЛНЕНИЕ 04.09.4.")
        p.add_argument("--domain", default="video",
                       help="rubric domain (default: video)")
        p.add_argument("--nonce", default="",
                       help="transport salt to defeat router content-dedup; "
                            "auto-generated if empty")
        p.add_argument("--out", default=str(LOG_PATH),
                       help="JSONL output file (default: studio/critique_only_log.jsonl)")
        p.add_argument("--timeout", type=int, default=180,
                       help="per-call timeout in seconds (default: 180)")
        p.add_argument("--attempts", type=int, default=2,
                       help="max retry attempts if the draft drops at the critic "
                            "(default: 2, mirroring loop.py)")
        p.add_argument("--repeats", type=int, default=1,
                       help="independent measurements in a single invocation, "
                            "each with its own --nonce (default: 1). Set >=2 to "
                            "feed the sigma_critic monitor in LOCAL-DELTAS.md "
                            "04.09.2.")
        args = p.parse_args()
        args.aggregate = ""
    else:
        # Aggregate-only mode: no --draft-file, no --critic required.
        p = argparse.ArgumentParser(description=__doc__,
                                    formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("--aggregate", required=True,
                       help="JSONL log file to summarise by draft_id")
        args = p.parse_args()
        return _aggregate_sigma(pathlib.Path(args.aggregate))

    draft_path = pathlib.Path(args.draft_file)
    draft_id = _draft_id_from_path(str(draft_path))
    if not draft_path.is_file():
        raise SystemExit("ERROR: --draft-file not found: %s" % args.draft_file)
    draft = draft_path.read_text(encoding="utf-8")
    nonce = args.nonce or uuid.uuid4().hex[:12]

    rubrics = _load_rubrics()
    domain_cfg = _resolve_domain(rubrics, args.domain)
    # Evaluate() reads threshold from domain_cfg - mirror loop.py's sync at line 933.
    threshold = float(domain_cfg.get("threshold", 0.0))

    # Kit metadata must never feed the critic's scoring and must not be
    # regex-vetoed (mirrors loop.py lines 1069-1071).
    score_body = loop.strip_publishing_kit(draft)

    veo_hits = loop.veo_scan(score_body)
    struct_hits = loop.structure_scan(score_body)

    if not os.environ.get(KEY_ENV) and not os.environ.get("OPENROUTER_API_KEY"):
        print("NOTE: %s and OPENROUTER_API_KEY not set. Continuing without Authorization header -"
              % KEY_ENV)
        print("      fine for a local router that does not require one.\n")

    print("  draft   %d chars (%d after KIT strip)" % (len(draft), len(score_body)))
    print("  regex   %d hit(s)" % len(veo_hits))
    for lbl, frag in veo_hits:
        print("            %-22s -> %s" % (lbl, frag))
    print("  форма   %d hit(s)" % len(struct_hits))
    for lbl, frag in struct_hits:
        print("            %-30s -> %s" % (lbl, frag))
    print("  critic  %s" % args.critic)
    print("  base    %s" % args.base)
    print("  nonce   %s" % nonce)
    print("  repeats %d" % args.repeats)
    print("  out     %s" % args.out)

    # If --repeats > 1, run the scoring block multiple times with fresh
    # nonces. Each iteration logs one independent JSONL record so that
    # _aggregate_sigma() can compute stddev(scores) per draft_id.
    last_return = 0
    for repeat_idx in range(1, args.repeats + 1):
        if args.repeats > 1:
            nonce = uuid.uuid4().hex[:12]
            print("\n  ----- repeat %d / %d (nonce=%s) -----"
                  % (repeat_idx, args.repeats, nonce))
        return_code = _run_once(args, draft_path, draft, draft_id, score_body,
                                veo_hits, struct_hits, threshold, nonce,
                                domain_cfg)
        if return_code > last_return:
            last_return = return_code
    return last_return


def _parse_bases(args):
    """Return ordered list of base URLs to try.

    --bases (comma-separated) takes priority over --base (single). When
    --bases is empty we wrap --base into a one-element list so the rest
    of the run-once logic stays branch-free.
    """
    if args.bases:
        return [b.strip() for b in args.bases.split(",") if b.strip()]
    return [args.base]


def _run_once(args, draft_path, draft, draft_id, score_body, veo_hits,
              struct_hits, threshold, nonce, domain_cfg):
    """One end-to-end scoring attempt (may itself retry across bases).

    Fallback sequence:
      for each base in args.bases:
          for attempt in 1..args.attempts:
              try _score_once()
              break on first non-dropped
              on RouterError / JSONDecode / TimeoutError -> next base

    Writes exactly one JSONL line per (repeat_idx) regardless of how
    many internal retries happened, but adds:
      - base_url        : the base that produced the score (or last tried)
      - bases_tried     : ordered list of bases actually hit
      - base_fallback   : True if score came from a non-first base
    Returns the shell exit code: 0 = pass, 1 = fail, 2 = dropped, 3 = error.
    """
    critique, dropped, cu, ctext = None, True, {}, ""
    last_exc = None
    bases = _parse_bases(args)
    bases_tried = []      # ordered list of bases that were attempted
    score_base = bases[0] # default for log; overwritten when we score

    for base_idx, base in enumerate(bases):
        bases_tried.append(base)
        for attempt in range(1, args.attempts + 1):
            attempt_nonce = nonce if attempt == 1 else uuid.uuid4().hex[:12]
            if attempt > 1:
                print("  critic  scoring... retry on base %d/%d with nonce=%s"
                      % (base_idx + 1, len(bases), attempt_nonce))
            try:
                critique, dropped, cu, ctext = _score_once(
                    base, args.critic, score_body, args.topic, domain_cfg,
                    attempt_nonce, args.timeout)
                last_exc = None
                score_base = base
                if not dropped:
                    break
                if attempt < args.attempts:
                    print("  critic  draft did not reach on %s - retrying (attempt %d/%d)"
                          % (base, attempt, args.attempts))
            except loop.RouterError as exc:
                last_exc = exc
                print("  ROUTER ERROR on %s (attempt %d/%d): %s"
                      % (base, attempt, args.attempts, exc), file=sys.stderr)
                # Router-level failure -> move to next base immediately
                break
            except (json.JSONDecodeError, ValueError) as exc:
                last_exc = exc
                print("  PARSE ERROR on %s (attempt %d/%d): %s"
                      % (base, attempt, args.attempts, exc), file=sys.stderr)
                # Bad payload from this base -> move to next base
                break
        if not dropped:
            break
        if base_idx < len(bases) - 1:
            print("  critic  base %s failed (%s) - falling back to %s"
                  % (base, type(last_exc).__name__ if last_exc else "dropped",
                     bases[base_idx + 1]))

    base_fallback = (score_base != bases[0])

    if last_exc is not None and (dropped or critique is None):
        # Out of attempts on the last base, or a base-level error - log
        # the failure and exit cleanly instead of raising a traceback.
        record = {
            "timestamp": dt_now_iso(),
            "nonce": nonce,
            "draft_id": draft_id,
            "draft_file": str(draft_path),
            "topic": args.topic,
            "critic_model": args.critic,
            "base_url": score_base,
            "bases_tried": bases_tried,
            "base_fallback": base_fallback,
            "domain": args.domain,
            "threshold": threshold,
            "dropped": True,
            "router_error": str(last_exc),
            "veo_hits": veo_hits,
            "structure_hits": struct_hits,
        "fantastic_hits": fantastic_hits if 'fantastic_hits' in locals() else [],
        }
        _append_log(record, args.out)
        return 1

    if dropped:
        # draft never reached the critic on any base
        print("\nDRAFT NEVER ARRIVED on any base")
        print("  Tried: %s" % bases_tried)
        print("  The router replaced the draft with a hash reference and the")
        print("  critic's provider could not resolve it. Transport failure,")
        print("  not a bad script - so no score is recorded for it.")
        record = {
            "timestamp": dt_now_iso(),
            "nonce": nonce,
            "draft_id": draft_id,
            "draft_file": str(draft_path),
            "topic": args.topic,
            "critic_model": args.critic,
            "base_url": score_base,
            "bases_tried": bases_tried,
            "base_fallback": base_fallback,
            "domain": args.domain,
            "threshold": threshold,
            "dropped": True,
            "usage": cu,
            "raw_head": (ctext or "")[:200],
            "veo_hits": veo_hits,
            "structure_hits": struct_hits,
        }
        _append_log(record, args.out)
        return 2

    score, passed, scores, blocking = loop.evaluate(critique, domain_cfg)
    if veo_hits:
        blocking = list(blocking) + ["regex: " + h[0] for h in veo_hits]
        passed = False
    if struct_hits:
        blocking = list(blocking) + ["форма: " + h[0] for h in struct_hits]
        passed = False
    # Fantastic H3 bridge — mirrors loop.py veto (only for H3 header)
    try:
        _is_h3_c = "minimax" in (draft.splitlines()[0] if draft else "").lower()
        if 'fantastic_hits' in locals() and fantastic_hits and _is_h3_c:
            blocking = list(blocking) + ["fantastic: " + h[0] for h in fantastic_hits]
            passed = False
    except Exception:
        pass

    print("  score   %.2f / 10 %s" % (score, "PASS" if passed else "FAIL"))
    for axis in domain_cfg["axes"]:
        v = scores.get(axis["id"], 0)
        flag = "  <-- BLOCKING" if axis["id"] in [b.split("<")[0] for b in blocking] else ""
        print("          %-14s %s %4.1f%s" % (axis["id"], loop.bar(v), v, flag))
    if critique.get("verdict"):
        print("  verdict: %s" % str(critique["verdict"])[:150])
    if base_fallback:
        print("  base    %s (FALLBACK from %s)"
              % (score_base, bases[0]))

    record = {
        "timestamp": dt_now_iso(),
        "nonce": nonce,
        "draft_id": draft_id,
        "draft_file": str(draft_path),
        "topic": args.topic,
        "critic_model": args.critic,
        "base_url": score_base,
        "bases_tried": bases_tried,
        "base_fallback": base_fallback,
        "domain": args.domain,
        "threshold": threshold,
        "dropped": False,
        "score": score,
        "passed": bool(passed),
        "scores": scores,
        "blocking_issues": critique.get("blocking_issues", []),
        "improvements": critique.get("improvements", []),
        "verdict": critique.get("verdict", ""),
        "blocking": blocking,
        "usage": cu,
        "veo_hits": veo_hits,
        "structure_hits": struct_hits,
    }
    _append_log(record, args.out)
    return 0 if passed else 1


def dt_now_iso():
    import datetime as _dt
    return _dt.datetime.now().isoformat(timespec="seconds")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted.")
        sys.exit(130)