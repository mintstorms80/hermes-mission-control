"""
Regression test for the deterministic Veo 3 prompt scorer (score_prompts.py).

Stdlib only. One assert per case. Run: python studio/test_veo_score.py
The model-based veo_feasible axis is invalid (CLAUDE.md); this validator is
the honest replacement and must catch drift / risk / over-shot / empty.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from score_prompts import score_draft, parse_prompts

ROOT = pathlib.Path(__file__).resolve().parent.parent  # hermes-mission-control/
WRITER = ROOT / "content" / "writer"


def P(*texts):
    return "\n".join(f"PROMPT: {t}" for t in texts)


# (A) CLEAN — verbatim subject across shots (>=8 shared words), zero risk.
# Mirrors golden set G1: the subject string is copied word-for-word, which
# is what Veo needs (no memory between prompts).
SUBJ = "a woven straw hat with a black ribbon band sits on a wooden table"
clean = P(
    f"Cinematic wide shot. {SUBJ}. Static camera.",
    f"Cinematic close-up. {SUBJ}. Static camera.",
)
s = score_draft(clean)
assert s["final"] > 0 and s["pass"] is True, s
assert s["metrics"]["SUBJECT_VERBATIM"]["sub"] == 1, s
assert s["metrics"]["RISK_FREE"]["sub"] == 1, s
print(f"  A clean      -> {s['final']:.2f} PASS  ok")

# (B) DRIFT — 2nd shot changes subject (no 8 shared words)
drift = P(
    "Cinematic wide shot. A red ball rolls across the floor. Static camera.",
    "Cinematic wide shot. A blue bicycle leans against the fence. Static camera.",
)
d = score_draft(drift)
assert d["metrics"]["SUBJECT_VERBATIM"]["sub"] == 0, d
assert d["final"] == 0 and d["pass"] is False, d
print(f"  B drift      -> {d['final']:.2f} FAIL  ok (SUBJECT_VERBATIM veto)")

# (C) RISK — hand in frame (VEO_RISKS hit)
risk = P(
    "Cinematic close-up. A hand reaches in and grabs the red ball. Static camera.",
)
r = score_draft(risk)
assert r["metrics"]["RISK_FREE"]["sub"] == 0, r
assert r["final"] == 0 and r["pass"] is False, r
print(f"  C risk       -> {r['final']:.2f} FAIL  ok (RISK_FREE veto)")

# (D) TOO MANY SHOTS — 9 prompts (blocking 1..7)
many = P(*[f"Cinematic shot number {i}. A red ball sits still. Static camera." for i in range(9)])
mm = score_draft(many)
assert mm["metrics"]["SHOT_COUNT"]["sub"] == 0, mm
assert mm["final"] == 0 and mm["pass"] is False, mm
print(f"  D 9-shots    -> {mm['final']:.2f} FAIL  ok (SHOT_COUNT veto)")

# (E) EMPTY — no PROMPT: lines, must not throw, final 0
empty = score_draft("just some text without any prompt lines")
assert empty["final"] == 0 and empty["pass"] is False, empty
print(f"  E empty      -> {empty['final']:.2f} FAIL  ok (no throw)")

# (F) REAL FILES — 2026-08-27_*.md must score ~10 after PROMPT_LENGTH fix ([40,450])
real_files = list(WRITER.glob("2026-08-27_*.md"))
if real_files:
    for f in real_files:
        txt = f.read_text(encoding="utf-8")
        shots = parse_prompts(txt)
        if not shots:
            print(f"  . {f.name}: no PROMPT lines found, skipped")
            continue
        rs = score_draft(txt)
        # After the [40,450] fix these should PASS (verbatim + no risk + 1-7 shots)
        assert rs["pass"] is True, f"{f.name}: expected PASS, got {rs}"
        print(f"  . {f.name}: {len(shots)} shots -> {rs['final']:.2f} PASS  ok")
else:
    print("  . no 2026-08-27_*.md found — skipping real-file check")

print("\nOK: clean/drift/risk/too-many/empty + real files regression green")
