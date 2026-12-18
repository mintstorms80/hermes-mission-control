#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
writer_only.py - standalone writer call, no run/db side effects.

Used by Test 4 of the calibration step (CLAUDE.md, стъпка 7) to compare
two drafts from the same writer + same prompt + different salts, so we
can measure sigma_writer separately from sigma_critic.

Mirrors critique_only.py's discipline: imports public loop.py functions
(chat, writer_system, strip_publishing_kit), does NOT call run() and
does NOT write to runs.db. Output is a single file per call.

Stdlib only.

Usage
-----
  python studio/writer_only.py \\
      --topic "емоционални моменти с любимци" \\
      --writer minimax/minimax-m3:free \\
      --base http://localhost:20128/v1 \\
      --salt a8f3e91c \\
      --out studio/drafts/writer-test.md
"""

import argparse
import os
import pathlib
import sys
import time
import uuid

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loop  # noqa: E402


DEFAULT_BASE = os.environ.get("HMC_ROUTER_URL", "http://localhost:20128/v1")
KEY_ENV = "HERMES_CUSTOM_OMNY_ROUTE_API_KEY"


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--topic", required=True)
    p.add_argument("--writer", default="minimax/minimax-m3:free")
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--domain", default="video")
    p.add_argument("--salt", default="",
                   help="salt prepended to writer system prompt; otherwise "
                        "writer call hashes identically on every invocation "
                        "and the second call returns the cached first draft")
    p.add_argument("--out", required=True,
                   help="output file path")
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--max-tokens", type=int, default=8000)
    p.add_argument("--timeout", type=int, default=240)
    args = p.parse_args()

    rubrics_path = HERE / "rubrics.json"
    try:
        rubrics = __import__("json").loads(rubrics_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("ERROR: rubrics.json unreadable (%s)" % exc)
    domain_cfg = rubrics.get("domains", {}).get(args.domain)
    if not domain_cfg:
        raise SystemExit("ERROR: unknown domain '%s'" % args.domain)

    salt = args.salt or uuid.uuid4().hex[:12]
    wsys = loop.writer_system(domain_cfg, args.domain)
    if salt:
        # Salt in the LAST line of the system prompt defeats router content-hash
        # dedup without touching the methodology itself (CLAUDE.md: don't
        # modify loop.py or SCRIPT-ENGINE-v1.md without justification).
        wsys = wsys + "\n\n# salt: " + salt
    messages = [
        {"role": "system", "content": wsys},
        {"role": "user", "content": args.topic},
    ]

    if not os.environ.get(KEY_ENV):
        print("NOTE: %s is not set. Continuing without an Authorization header." % KEY_ENV)
        print("      fine for a local router that does not require one.\n")

    print("  writer  %s" % args.writer)
    print("  base    %s" % args.base)
    print("  salt    %s" % salt)
    print("  topic   %s" % args.topic)
    print("  out     %s" % args.out)

    t0 = time.time()
    draft, wu = loop.chat(args.base, args.writer, messages,
                          temperature=args.temperature,
                          max_tokens=args.max_tokens,
                          timeout=args.timeout)
    elapsed = round(time.time() - t0, 2)
    body = strip_kit_for_test(draft)
    print("  %d chars, %.1fs, finish=%s, in=%s out=%s"
          % (len(draft), elapsed, wu.get("finish_reason", ""),
             wu.get("prompt_tokens", "?"), wu.get("completion_tokens", "?")))

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(body, encoding="utf-8")
    print("  written: %s" % out_path)

    meta_path = out_path.with_suffix(".meta.json")
    meta = {
        "writer": args.writer,
        "salt": salt,
        "topic": args.topic,
        "elapsed_s": elapsed,
        "usage": wu,
        "draft_chars": len(body),
    }
    meta_path.write_text(__import__("json").dumps(meta, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    print("  meta:    %s" % meta_path)
    return 0


def strip_kit_for_test(text):
    """Drop the trailing TIKTOK PUBLISHING KIT block from the writer output
    before critique_only re-scores it. The KIT is publishing metadata, not
    part of the render - it must never feed the regex vetoes or the critic."""
    if loop.strip_publishing_kit is not None:
        return loop.strip_publishing_kit(text)
    # Fallback if import fails
    import re
    cut = text.find("### TIKTOK PUBLISHING KIT")
    return text[:cut].rstrip() + "\n" if cut > 0 else text


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted.")
        sys.exit(130)