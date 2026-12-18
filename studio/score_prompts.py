"""
Deterministic Veo 3 prompt scorer — stdlib only.

Replicates the schema in veo_prompt_score.json (weights/blocking) and the
JS implementation already wired into index.html. Kept as a standalone module
so test_veo_score.py can import it without a browser.

No LLM. Pure regex + structure. The model-based veo_feasible axis in
rubrics.json is invalid (text model cannot predict video render); this is
the honest replacement.
"""
import json
import re
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "veo_prompt_score.json").read_text(encoding="utf-8"))

MOTION = ["run", "walk", "jump", "climb", "fall", "lift", "turn", "push", "pull",
          "spin", "sit", "stand", "carry", "drop", "pour", "splash", "shatter",
          "drift", "crawl", "swing", "roll", "step", "lean", "grab", "throw", "catch"]
ABSTRACT = ["show", "feel", "suggest", "represent", "symbolize", "express", "convey",
            "embody", "imply", "reflect", "mean", "evoke", "portray", "signify"]
CAMTERMS = ["close-up", "wide", "medium-shot", "over-the-shoulder", "low-angle",
            "high-angle", "aerial", "bird's-eye", "eye-level", "dutch", "static",
            "push-in", "pull-out", "tracking", "pan", "tilt", "pov", "handheld",
            "steadicam", "crane"]

# Mirrors loop.py veo_scan VEO_RISKS (subset that hits on short prompts).
RISK = [
    r"\b(hand|hands|finger|fingers|palm|wrist)\b",
    r"\b(child|baby|infant|toddler|kid)\b",
    r"\b(ears?\s+(perk|twitch|flick)|eyes?\s+(widen|narrow)|nostrils?\s+flare)\b",
    r"\b(dissolve|cut to|flashback|montage|jump cut|zoom in)\b",
    r"\b(two|three|four|five|six|seven|\d+)\s+(dogs|cats|people|men|women|birds|children|puppies|kittens)\b",
    r"\b(mirror|reflection in)\b",
    r"\b(splash|splashing|pouring|shatter|shattering)\b",
    r"\b(Steadicam)\b[\s\S]{0,60}\b(push-in|static)\b",
]


def _words(t):
    return re.findall(r"[a-zа-я0-9]+", t.lower())


def _lcs(a, b):
    A, B = _words(a), _words(b)
    best = 0
    for i in range(len(A)):
        for j in range(len(B)):
            if A[i] == B[j]:
                k = 0
                while i + k < len(A) and j + k < len(B) and A[i + k] == B[j + k]:
                    k += 1
                if k > best:
                    best = k
    return best


def parse_prompts(text):
    """Extract PROMPT: / ▸ VEO ПРОМПТ bodies — same regex family as index.html + loop.py."""
    shots = []
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^\s*PROMPT:\s*(.+)$", line)
        if m:
            shots.append(m.group(1).strip())
            continue
        m = re.match(r"^\s*[▸>]?\s*\**\s*(?:VEO\s*3?\s*)?(?:PROMPT|ПРОМПТ)\s*:?\s*(.*)$", line, re.I)
        if m:
            inline = m.group(1).strip()
            if inline and not inline.startswith("("):
                shots.append(inline)
    return shots


def score_draft(text):
    """Score a raw draft (markdown with PROMPT: lines). Returns dict with final/pass/metrics."""
    shots = parse_prompts(text)
    if not shots:
        return {"final": 0.0, "pass": False,
                "metrics": {k: {"sub": 0} for k in
                            ["SUBJECT_VERBATIM", "RISK_FREE", "SHOT_COUNT",
                             "PROMPT_LENGTH", "PHYSICAL_VERB", "SINGLE_ANGLE"]},
                "blocked": ["SUBJECT_VERBATIM", "SHOT_COUNT", "PROMPT_LENGTH"]}

    n = len(shots)
    risk_free = 1
    for s in shots:
        if any(re.search(rx, s, re.I) for rx in RISK):
            risk_free = 0
            break

    min_run = 99
    for i in range(n):
        for j in range(i + 1, n):
            min_run = min(min_run, _lcs(shots[i], shots[j]))
    verbatim = 1 if min_run >= 8 else 0

    shot_ok = 1 if (1 <= n <= 7) else 0
    len_ok = 1 if all(40 <= len(s.strip()) <= 450 for s in shots) else 0

    m = a = 0
    for s in shots:
        for w in _words(s):
            if w in MOTION:
                m += 1
            if w in ABSTRACT:
                a += 1
    phys = 0 if (m == 0 and a > 0) else 1 if (m > 0 and a == 0) else (1 if (m + a == 0) else max(0, min(1, m / (m + a))))

    max_d = 0
    for s in shots:
        d = sum(1 for w in _words(s) if w in CAMTERMS)
        max_d = max(max_d, d)
    angle = max(0, min(1, 1 - 0.5 * max(0, max_d - 1)))

    subs = {"SUBJECT_VERBATIM": verbatim, "RISK_FREE": risk_free,
            "SHOT_COUNT": shot_ok, "PROMPT_LENGTH": len_ok,
            "PHYSICAL_VERB": phys, "SINGLE_ANGLE": angle}

    blocked = []
    if not verbatim:
        blocked.append("SUBJECT_VERBATIM")
    if not risk_free:
        blocked.append("RISK_FREE")
    if not shot_ok:
        blocked.append("SHOT_COUNT")
    if not len_ok:
        blocked.append("PROMPT_LENGTH")

    if blocked:
        final = 0.0
    else:
        w = {k: met["weight"] for k, met in
             [(m["id"], m) for m in SCHEMA["metrics"]]}
        s = sum(w[k] * subs[k] for k in subs)
        final = round(10 * s, 2)

    return {"final": final, "pass": final > 0, "metrics": {k: {"sub": subs[k]} for k in subs},
            "blocked": blocked}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        print(json.dumps(score_draft(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")),
                          ensure_ascii=False, indent=2))
    else:
        print("usage: score_prompts.py <draft.md>")
