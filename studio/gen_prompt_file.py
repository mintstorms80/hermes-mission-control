#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_prompt_file.py - standalone writer call with an EXPLICIT
prompt file, assembled exactly the way loop.writer_system()
assembles rubrics.json's system_prompt_file (prompt body +
VEO-FEASIBLE-FEATS KB when present + TIKTOK_KIT_MANDATE).

Used by the calibration A/B (LOCAL-DELTAS ДОПЪЛНЕНИЕ 11/12/16)
to measure a candidate system prompt WITHOUT touching
rubrics.json (protected). Same discipline as writer_only.py:
imports loop.py functions, no run(), no runs.db writes.

Stdlib only.

Usage:
  python studio/gen_prompt_file.py \
      --prompt-file studio/prompts/SYSTEM-V2.1-MERGED.md \
      --topic-file studio/drafts/.topic.txt \
      --out studio/drafts/2026-10-10_v2.1-merged-пчелар.md

--topic-file (UTF-8) is preferred over --topic on Windows
PowerShell consoles to guarantee byte-exact Cyrillic.
"""

import argparse
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loop  # noqa: E402

DEFAULT_BASE = os.environ.get("HMC_ROUTER_URL",
                              "https://openrouter.ai/api/v1")
KEY_ENV = "HERMES_CUSTOM_OMNY_ROUTE_API_KEY"


def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prompt-file", required=True,
                   help="markdown file carrying the FULL system prompt")
    p.add_argument("--topic", default="",
                   help="brief the writer is given")
    p.add_argument("--topic-file", default="",
                   help="UTF-8 file with the brief (byte-exact, "
                        "preferred over --topic on PS consoles)")
    p.add_argument("--writer", default="z-ai/glm-5.3-flash")
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--domain", default="video")
    p.add_argument("--out", required=True,
                   help="output file path for the draft")
    p.add_argument("--salt", default="",
                   help="salt appended to the system prompt; "
                        "defeats router content-hash dedup so "
                        "a second call cannot return the cached "
                        "first draft (mirrors writer_only.py)")
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--max-tokens", type=int, default=8000)
    p.add_argument("--timeout", type=int, default=240)
    args = p.parse_args()

    topic = args.topic
    if args.topic_file:
        topic = pathlib.Path(args.topic_file).read_text(
            encoding="utf-8").strip()
    if not topic:
        raise SystemExit("ERROR: empty topic (--topic or "
                         "--topic-file required)")

    # Mirror loop.writer_system(): the file wins, the KB rides
    # after it (when present), TIKTOK_KIT_MANDATE always ends.
    wsys = loop.writer_system(
        {"system_prompt_file": args.prompt_file}, args.domain)
    if args.salt:
        # Salt in the LAST line defeats router content-hash
        # dedup without touching the methodology (same
        # mechanism as writer_only.py).
        wsys = wsys + "\n\n# salt: " + args.salt
    if not wsys.strip():
        raise SystemExit("ERROR: empty system prompt from %s"
                         % args.prompt_file)
    messages = [
        {"role": "system", "content": wsys},
        {"role": "user", "content": topic},
    ]

    if not os.environ.get(KEY_ENV) and not os.environ.get(
            "OPENROUTER_API_KEY"):
        print("NOTE: no API key in env. Continuing without an "
              "Authorization header.\n")

    print("  writer  %s" % args.writer)
    print("  base    %s" % args.base)
    print("  prompt  %s (%d chars assembled)"
          % (args.prompt_file, len(wsys)))
    print("  topic   %s" % topic)
    print("  out     %s" % args.out)

    t0 = time.time()
    draft, wu = loop.chat(args.base, args.writer, messages,
                          temperature=args.temperature,
                          max_tokens=args.max_tokens,
                          timeout=args.timeout)
    elapsed = round(time.time() - t0, 2)
    print("  %d chars, %.1fs, finish=%s, in=%s out=%s"
          % (len(draft), elapsed, wu.get("finish_reason", ""),
             wu.get("prompt_tokens", "?"),
             wu.get("completion_tokens", "?")))

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(draft, encoding="utf-8")
    print("  written: %s" % out_path)

    meta = {
        "writer": args.writer,
        "prompt_file": args.prompt_file,
        "assembled_prompt_chars": len(wsys),
        "topic": topic,
        "elapsed_s": elapsed,
        "usage": wu,
        "draft_chars": len(draft),
    }
    meta_path = out_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False,
                                     indent=2), encoding="utf-8")
    print("  meta:    %s" % meta_path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted.")
        sys.exit(130)
