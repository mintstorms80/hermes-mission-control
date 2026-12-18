#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""artifact_sync - additive sync of stray per-profile artifacts into the
canonical corpus (MOD-002 CP-002).

Why this exists
---------------
A CLI run (studio/loop.py) writes its artifact into the PROFILE content dir,
i.e. `<hermes-home>/profiles/<profile>/content/<agent>/`, while the dashboard
Library reads the CANONICAL corpus at `<hermes-home>/content/<agent>/`. On
this host the CLI wrote to `profiles/deepseek-worker/content/writer/` and the
artifact stayed invisible until copied by hand (LOCAL-DELTAS.md,
ДОПЪЛНЕНИЕ 23.09, step 1 re-run).

What it does
------------
Scans   <profiles-root>/*/content/<agent>/*.md          (source)
against <canon-root>/<agent>/<same file name>            (destination)
and copies every source whose FILE NAME is absent from the destination.
A name that already exists in the canonical corpus is reported SKIP-EXISTS
and left untouched.

Guarantees (MOD-002 guardrails)
-------------------------------
- additive only: never overwrites, never deletes, on either side; the
  canonical file always wins a name collision (re-checked at write time);
- default mode is --dry-run; nothing is written without --apply;
- convergent: a second --apply right after a successful one reports copied=0;
- per-run audit: stdout summary plus an optional --report <file> JSON dump
  (the list to audit / to roll back by hand if ever needed).

Exit codes
----------
0  ok (dry-run or apply; includes copied=0)
2  one or more copy errors (report still printed; earlier copies persist)
3  bad roots (profiles root missing)

Usage
-----
    python -B studio/artifact_sync.py --dry-run
    python -B studio/artifact_sync.py --apply --report sync_apply.json
"""

import argparse
import json
import os
import pathlib
import shutil
import sys
from datetime import datetime


def default_hermes_home():
    """This host's Hermes home: %LOCALAPPDATA%/hermes (profiles/ and content/
    live directly under it)."""
    local = os.environ.get("LOCALAPPDATA")
    base = pathlib.Path(local) if local else pathlib.Path.home() / "AppData" / "Local"
    return base / "hermes"


def _scan(canon_root, profiles_root):
    """One read-only pass over every `<profiles-root>/*/content/<agent>/*.md`.

    Returns a list of item dicts, sorted deterministically (profile, agent,
    file name), each with the action the file WOULD get:
      COPY        - name absent from the canonical corpus, a copy candidate
      SKIP-EXISTS - a file with this name already lives in the canonical
                    corpus; it wins unconditionally
    """
    items = []
    for prof_dir in sorted(profiles_root.glob("*")):
        content_dir = prof_dir / "content"
        if not content_dir.is_dir():
            continue
        for agent_dir in sorted(content_dir.iterdir()):
            if not agent_dir.is_dir():
                continue
            canon_agent = canon_root / agent_dir.name
            for src in sorted(agent_dir.glob("*.md")):
                if not src.is_file():
                    continue
                dst = canon_agent / src.name
                exists = dst.exists()
                try:
                    same = exists and src.samefile(dst)
                except OSError:
                    same = False
                items.append({
                    "profile": prof_dir.name,
                    "agent": agent_dir.name,
                    "src": str(src),
                    "dst": str(dst),
                    "action": "SKIP-EXISTS" if exists else "COPY",
                    "reason": ("same file as destination" if same else
                               "name already present in canonical corpus") if exists
                              else "name missing in canonical corpus",
                })
    return items


def sync(apply=False, canon_root=None, profiles_root=None):
    """Core routine; returns the report dict. No printing, no exits - safe to
    import and call from studio/housekeeping.py.

    apply=False (default) only reports; apply=True copies the candidates
    (never overwriting: an existing destination is SKIP-EXISTS).
    """
    home = default_hermes_home()
    canon_root = pathlib.Path(canon_root) if canon_root else home / "content"
    profiles_root = pathlib.Path(profiles_root) if profiles_root else home / "profiles"

    items = _scan(canon_root, profiles_root)
    candidates = [it for it in items if it["action"] == "COPY"]
    copied = 0
    errors = []

    if apply:
        for it in candidates:
            src = pathlib.Path(it["src"])
            dst = pathlib.Path(it["dst"])
            # Re-check at write time: the canonical file always wins, even if
            # it appeared between scan and copy.
            if dst.exists():
                it["action"] = "SKIP-EXISTS"
                it["reason"] = "destination appeared between scan and copy"
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)   # copy, never move; the source stays
                it["action"] = "COPIED"
                copied += 1
            except OSError as exc:
                it["action"] = "ERROR"
                it["reason"] = "%s: %s" % (type(exc).__name__, exc)
                errors.append(it)

    return {
        "ok": not errors,
        "mode": "apply" if apply else "dry-run",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "canon_root": str(canon_root),
        "profiles_root": str(profiles_root),
        "scanned": len(items),
        "candidates": len(candidates),
        "copied": copied,
        "skipped_exists": sum(1 for it in items if it["action"] == "SKIP-EXISTS"),
        "errors": len(errors),
        "items": items,
    }


def _print_report(report):
    # Cyrillic file names break cp1252 consoles; force UTF-8 like
    # studio/critique_only.py does for the same reason.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print("artifact_sync mode=%s" % report["mode"])
    print("  profiles_root %s" % report["profiles_root"])
    print("  canon_root    %s" % report["canon_root"])
    print("  scanned=%d candidates=%d copied=%d skip_exists=%d errors=%d"
          % (report["scanned"], report["candidates"], report["copied"],
             report["skipped_exists"], report["errors"]))
    for it in report["items"]:
        if report["mode"] == "dry-run" and it["action"] == "COPY":
            label = "COPY        "     # would copy
        else:
            label = "%-12s" % it["action"]
        print("  %s %s/%s  %s" % (label, it["agent"], it["profile"],
                                  pathlib.Path(it["src"]).name))
        if it["action"] == "ERROR":
            print("               %s" % it["reason"])


def main(argv=None):
    home = default_hermes_home()
    ap = argparse.ArgumentParser(
        description="Additive sync: copy stray profile artifacts into the "
                    "canonical corpus; never overwrites, never deletes.")
    ap.add_argument("--apply", action="store_true",
                    help="actually copy candidates (default: report only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report only; the default, kept for symmetry")
    ap.add_argument("--report", default="",
                    help="write the full JSON report to this file")
    ap.add_argument("--canon-root", default=str(home / "content"),
                    help="canonical corpus root (default: <hermes-home>/content)")
    ap.add_argument("--profiles-root", default=str(home / "profiles"),
                    help="profiles root (default: <hermes-home>/profiles)")
    args = ap.parse_args(argv)
    if args.apply and args.dry_run:
        ap.error("--apply and --dry-run are mutually exclusive")

    profiles_root = pathlib.Path(args.profiles_root)
    if not profiles_root.is_dir():
        print("artifact_sync: profiles root not found: %s" % profiles_root,
              file=sys.stderr)
        return 3

    report = sync(apply=args.apply,
                  canon_root=pathlib.Path(args.canon_root),
                  profiles_root=profiles_root)
    _print_report(report)
    if args.report:
        pathlib.Path(args.report).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  report_written %s" % args.report)
    return 2 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
