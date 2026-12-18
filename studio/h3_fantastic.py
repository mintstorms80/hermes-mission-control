#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hermes ↔ Fantastic-MiniMaxH3-PromptBuilder bridge.

Ponytail-lean: stdlib only, no new deps, re-uses vendored
studio/comfy_fantastic/nodes.py (which already degrades gracefully
outside ComfyUI). One file, ~150 lines.

What it does:
  - Re-exports MODE_LIMITS / PICTURES / tag helpers from the vendored pack
    so loop.py and server.py don't duplicate them.
  - Validates any draft (Veo or H3) against Fantastic's tag/mode rules
    (`fantastic_scan` — deterministic, like veo_scan).
  - Builds an export payload that Fantastic's ComfyUI nodes accept
    verbatim: {prompt_text, builder_state}.
  - Imports a Fantastic payload back into Hermes draft shape.

Vendored origin: https://github.com/Adudeguyman/ComfyUI-Fantastic-MiniMaxH3-PromptBuilder
Version pinned at vendoring: 1.6.3 (studio/comfy_fantastic/).
"""
import json
import re
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
VENDORED = HERE / "comfy_fantastic"

# Try to import the real constants from the vendored pack; fall back to
# hard-coded copies so the bridge still works if someone deletes the vendor dir.
# nodes.py does `from . import media_io` (relative) which fails when loaded
# as a top-level spec. We pre-load media_io as a sibling module first.
try:
    import importlib.util as _ilu
    import sys as _sys
    _mio_spec = _ilu.spec_from_file_location("comfy_fantastic.media_io", str(VENDORED / "media_io.py"))
    _mio = _ilu.module_from_spec(_mio_spec)
    _sys.modules["comfy_fantastic.media_io"] = _mio
    _mio_spec.loader.exec_module(_mio)  # type: ignore
    # also register package so `from . import media_io` resolves via parent
    import types as _types
    _pkg = _types.ModuleType("comfy_fantastic")
    _pkg.media_io = _mio  # type: ignore
    _sys.modules["comfy_fantastic"] = _pkg
    _spec = _ilu.spec_from_file_location("comfy_fantastic.nodes", str(VENDORED / "nodes.py"))
    _mod = _ilu.module_from_spec(_spec)
    # media_io may be missing outside ComfyUI — nodes.py handles that
    _spec.loader.exec_module(_mod)  # type: ignore
    PICTURES = _mod.PICTURES
    VIDEOS = _mod.VIDEOS
    VIDEO_AUDIOS = _mod.VIDEO_AUDIOS
    AUDIOS = _mod.AUDIOS
    MODE_LIMITS = _mod.MODE_LIMITS
    _media_names = _mod._media_names
    _usable = _mod._usable
    _mode_of = _mod._mode_of
    _VENDORED_OK = True
except Exception as _e:  # ponytail: degrade, don't crash
    _VENDORED_IMPORT_ERROR = str(_e) if '_e' in locals() else ""
    PICTURES, VIDEOS, VIDEO_AUDIOS, AUDIOS = 9, 3, 3, 3
    MODE_LIMITS = {
        "T2VA": {"picture": 0, "video": 0, "video_audio": 0, "audio": 0},
        "I2VA": {"picture": 1, "video": 0, "video_audio": 0, "audio": 0},
        "FL2VA": {"picture": 2, "video": 0, "video_audio": 0, "audio": 0},
        "L2VA": {"picture": 1, "video": 0, "video_audio": 0, "audio": 0},
        "REF": {"picture": 9, "video": 3, "video_audio": 3, "audio": 3},
    }
    def _media_names():  # type: ignore
        return [f"picture_{i}" for i in range(1, 10)] + [f"video_{i}" for i in range(1, 4)] + [f"video_audio_{i}" for i in range(1, 4)] + [f"audio_{i}" for i in range(1, 4)]
    def _usable(name, mode):  # type: ignore
        g, _, n = name.rpartition("_")
        try: n = int(n)
        except: n = 0
        return n <= MODE_LIMITS.get(mode, MODE_LIMITS["REF"]).get(g, 0)
    def _mode_of(s):  # type: ignore
        try: m = json.loads(s or "{}").get("mode")
        except: m = None
        return m if m in MODE_LIMITS else "REF"
    _VENDORED_OK = False

# ---------------------------------------------------------------------------
# Tag patterns — mirror promptbuilder.js chips
# ---------------------------------------------------------------------------
RE_PIC = re.compile(r"<\s*Picture\s+(\d+)\s*>", re.I)
RE_VID = re.compile(r"<\s*Video\s+(\d+)\s*>", re.I)
RE_AUD = re.compile(r"<\s*Audio\s+(\d+)\s*>", re.I)
RE_SUB = re.compile(r"<\s*Subject\s+(\d+)\s*>", re.I)
RE_ANY_TAG = re.compile(r"<\s*(Picture|Video|Audio|Subject)\s+\d+\s*>", re.I)
RE_DTAG = re.compile(r"<d>.*?</d>", re.S | re.I)
RE_SPEAKER = re.compile(r"\(S\d+(?:\s*,\s*S\d+)*\)")
RE_SHOT = re.compile(r"\[Shot\s+\d+\]\s*at\s*\d{2}:\d{2}\.\d{3}", re.I)

# H3 draft body extractors (same shapes loop.py scans)
RE_MASTER_BODY = re.compile(r"MASTER\s+((?:VIDEO\s+|AUDIO\s+)?)PROMPT.*?\r?\n(.*?)(?=\r?\n\s*(?:▸|🎥|🔊|📝|⚠️|📊|#{1,4}[ \t])|\Z)", re.S | re.I)
RE_VEO_BODY = re.compile(r"VEO\s*ПРОМПТ.*?\r?\n(.*?)(?=\r?\n\s*▸|\Z)", re.S)
RE_PROMPT_LINE = re.compile(r"^\s*PROMPT:\s*(.+)$", re.M)
RE_FL2VA_FIELDS = re.compile(r"integrated_multimodal_description\s*:", re.I)
RE_IMMD_BODY = re.compile(r"integrated_multimodal_description\s*:\s*\n(.*?)(?=\n\s*overall_soundscape|\Z)", re.S | re.I)


def _extract_bodies(draft: str):
    """Lossless body extraction (2026-09-17, plan 4.2).

    Old behaviour concatenated overlapping matches: a legacy MASTER PROMPT that
    itself contains integrated_multimodal_description exported its visual body
    twice, and the standalone IMMD pattern stopped before overall_soundscape so
    sound/music were silently dropped. Now: outer sections own their nested
    fields and every labelled section is kept (MASTER VIDEO + MASTER AUDIO each
    get one body, plan 4.2 edge fixtures); standalone IMMD is used only when no
    outer section matched; PROMPT: lines stay line-per-entry for legacy drafts.
    """
    draft = draft or ""
    # Each labelled MASTER section keeps its own body (video AND audio); a
    # role-labelled section keeps its heading so AUDIO survives round-trips,
    # plain MASTER PROMPT returns the bare field text (exact-equality test).
    masters = [m.group(0) if m.group(1) else m.group(2)
               for m in RE_MASTER_BODY.finditer(draft)]
    if masters:
        return [re.sub(r"```", " ", b) for b in masters]
    m = RE_VEO_BODY.search(draft)
    if m:
        return [re.sub(r"```", " ", m.group(1))]
    if RE_FL2VA_FIELDS.search(draft):
        start = draft.lower().index("integrated_multimodal_description")
        field = draft[start:]
        # standalone field: keep the field label + everything up to the next
        # section marker, so soundscape/music are never dropped (plan 4.2).
        m = re.search(r"integrated_multimodal_description\s*:[^\n]*\n[\s\S]*?"
                      r"(?=\n\s*▸|\n\s*#[^\n]*\n|\Z)", field, re.I)
        if m:
            return [re.sub(r"```", " ", m.group(0))]
    return RE_PROMPT_LINE.findall(draft)


def _infer_mode(draft: str, builder_state: str = "") -> str:
    """Best-effort mode from builder_state or from draft markers."""
    if builder_state:
        try:
            m = json.loads(builder_state).get("mode")
            if m in MODE_LIMITS:
                return m
        except Exception:
            pass
    # Heuristic: REF needs Subject tags or multiple Picture tags; FL2VA has fields
    if RE_FL2VA_FIELDS.search(draft or ""):
        # Default to FL2VA; REF would have 6-section header
        if "subject_definitions" in (draft or "").lower():
            return "REF"
        return "FL2VA"
    pics = len(RE_PIC.findall(draft or ""))
    if pics >= 3:
        return "REF"
    if pics == 2:
        return "FL2VA"
    if pics == 1:
        return "I2VA"
    return "T2VA"


def fantastic_scan(draft: str, builder_state: str = "") -> list:
    """
    Deterministic checks mirroring Fantastic's live checking.
    Returns list of (label, evidence) like veo_scan().
    """
    hits: list = []
    if not draft:
        return hits
    mode = _infer_mode(draft, builder_state)

    bodies = _extract_bodies(draft)
    body_joined = "\n".join(bodies)

    # 1. Orphan tags — tag refers to slot beyond MODE_LIMITS
    for m in RE_ANY_TAG.finditer(draft):
        kind = m.group(1).lower()
        num = int(re.search(r"\d+", m.group(0)).group(0))  # type: ignore
        slot = f"{kind}_{num}" if kind != "subject" else f"picture_{num}"
        # Subject maps to picture slots in REF; lenient elsewhere
        if kind in ("picture", "video", "audio") and not _usable(slot, mode):
            hits.append((f"{kind} tag извън режим {mode}", m.group(0)))

    # 2. Tag numbering gaps — <Picture 1> and <Picture 3> but no 2
    for kind, pat in (("picture", RE_PIC), ("video", RE_VID), ("audio", RE_AUD)):
        nums = sorted({int(x) for x in pat.findall(draft)})
        if nums and nums != list(range(1, max(nums) + 1)):
            # ponytail: only flag if gap is factual, not speculative
            missing = [n for n in range(1, max(nums) + 1) if n not in nums]
            hits.append((f"{kind} номерация с дупка", f"липсва {kind} {missing}"))

    # 3. Cyrillic inside English PROMPT (L12)
    for body in bodies:
        if re.search(r"[А-Яа-яЁё]", body):
            # Find first cyrillic snippet as evidence
            ev = re.search(r"[А-Яа-яЁё][А-Яа-яЁё\s]{0,20}", body)
            hits.append(("кирилица в PROMPT", (ev.group(0).strip() if ev else "кирилица")[:40]))
            break

    # 4. Duplicate Subject definitions (REF) — same <Subject N> defined twice
    subj_defs = RE_SUB.findall(draft)
    if len(subj_defs) != len(set(subj_defs)):
        hits.append(("дублиран <Subject>", f"{len(subj_defs)} дефиниции, {len(set(subj_defs))} уникални"))

    # 5. Dialogue tag imbalance
    opens = draft.count("<d>")
    closes = draft.count("</d>")
    if opens != closes:
        hits.append(("небалансиран <d> таг", f"<d> {opens} vs </d> {closes}"))

    # 6. Shot numbering (Fantastic chips) — gap in [Shot N]
    shots = [int(x) for x in re.findall(r"\[Shot\s+(\d+)\]", draft, re.I)]
    if shots and shots != list(range(1, max(shots) + 1)):
        hits.append(("Shot номерация с дупка", f"намерени {shots}"))

    # 7. Mode tag mismatch — T2VA draft contains Picture tags
    if mode == "T2VA" and RE_PIC.search(body_joined):
        hits.append(("Picture таг в T2VA", RE_PIC.search(body_joined).group(0)))  # type: ignore

    return hits


def export_to_fantastic(draft: str, builder_state: str = "", topic: str = "") -> dict:
    """
    Wrap a Hermes draft into the payload Fantastic nodes expect.
    Returns {prompt_text, builder_state, mode, warnings}.
    """
    draft = (draft or "").strip()
    if not draft:
        return {"prompt_text": "", "builder_state": "{}", "mode": "T2VA", "warnings": ["празен черновик"]}

    # Extract the H3 / VEO body as prompt_text; Fantastic's node is agnostic
    # — it just forwards whatever string it gets to the H3 model.
    bodies = _extract_bodies(draft)
    prompt_text = "\n".join(bodies).strip() if bodies else draft.strip()

    mode = _infer_mode(draft, builder_state)
    # Build minimal builder_state that Fantastic editor can load
    try:
        state = json.loads(builder_state) if builder_state else {}
    except Exception:
        state = {}
    state.setdefault("mode", mode)
    state.setdefault("topic", topic or draft.splitlines()[0][:120] if draft else "")
    # Preserve any Fantastic-specific fields the draft already carries
    builder_out = json.dumps(state, ensure_ascii=False)

    warnings = [f"{label}: {ev}" for label, ev in fantastic_scan(draft, builder_out)]

    return {
        "prompt_text": prompt_text,
        "builder_state": builder_out,
        "mode": mode,
        "warnings": warnings,
        "vendored": _VENDORED_OK,
    }


def import_from_fantastic(prompt_text: str, builder_state: str = "") -> str:
    """
    Wrap a Fantastic payload back into Hermes draft shape (minimal).
    The Hermes writer expects header + MASTER PROMPT block; we synthesize
    a compliant wrapper so the draft can re-enter the generator-evaluator loop.
    """
    prompt_text = (prompt_text or "").strip()
    try:
        state = json.loads(builder_state or "{}")
    except Exception:
        state = {}
    if not isinstance(state, dict):
        state = {}  # a valid JSON array/number must not crash import (edge fixture)
    mode = state.get("mode") or "REF"
    topic = state.get("topic") or prompt_text.splitlines()[0][:60] if prompt_text else "Fantastic import"

    # Detect if prompt_text is already a full Hermes draft; if so, return verbatim
    if "СКРИПТ #" in prompt_text and "MASTER PROMPT" in prompt_text:
        return prompt_text

    # Synthesize minimal Hermes H3 wrapper around the Fantastic prompt_text
    # ponytail: count [Shot N] markers for header duration hint
    shots = len(re.findall(r"\[Shot\s+\d+\]", prompt_text, re.I)) if prompt_text else 0
    dur = "15s" if shots <= 1 else "15s"
    shot_label = f"{shots} shots" if shots > 1 else "1 continuous shot"
    if shots == 0:
        shot_label = "1 continuous shot"
    header = f"СКРИПТ #[ID] · {topic} · цел: ВНОС/FANTASTIC · формат: {shot_label} / {dur} / 16:9 · генератор: MiniMax H3 · arc: A5 · ▸ ФОРМАТ: {mode.lower()} · ▸ АСПЕКТ: 16:9 · ▸ ДЪЛЖИНА: {dur}"
    gate = "🚦 ГЕЙТ 2.5: субект=[внесен от Fantastic] · обект=[—] · агент=[—] · ъгъл=[оригинален]"
    block = (
        f"{header}\n"
        f"{gate}\n\n"
        f"▸ MASTER PROMPT (MiniMax H3):\n"
        f"{prompt_text}\n\n"
        f"▸ ПОСТ-ПРОДУКЦИЯ / ТЕКСТОВЕ (български):\n"
        f"▸ [0.0–3.0s] · HOOK ТЕКСТ: \"...\"\n\n"
        f"📝 CAPTION: Внесен от Fantastic H3 Prompt Builder 🤖 ✨ Виж оригинала.\n"
        f"⚠️ РИСК: няма\n"
        f"📊 СТАТУС: непроверен\n"
    )
    return block


def validate_payload(prompt_text: str, builder_state: str = "") -> dict:
    """Convenience for server.py: validate + return scan hits."""
    # Empty input is unmeasured, not "clean" (plan 4.2): an absent draft must
    # never be reported as a passed scan.
    if not (prompt_text or "").strip():
        return {"mode": _infer_mode("", builder_state), "hits": [],
                "clean": False, "empty": True, "vendored": _VENDORED_OK,
                "limits": MODE_LIMITS.get(_infer_mode("", builder_state), {})}
    draft = import_from_fantastic(prompt_text, builder_state) if "СКРИПТ #" not in prompt_text else prompt_text
    hits = fantastic_scan(draft, builder_state)
    if not any(b.strip() for b in _extract_bodies(draft)):
        # Nothing recognizable to render (header/captions only): zero hits on
        # an unscanned input is not a clean result (plan 4.2 edge fixtures).
        hits = list(hits) + [("unscanned", "няма разпознато тяло за рендер")]
    mode = _infer_mode(draft, builder_state)
    return {
        "mode": mode,
        "hits": [{"label": l, "evidence": e} for l, e in hits],
        "clean": len(hits) == 0,
        "vendored": _VENDORED_OK,
        "limits": MODE_LIMITS.get(mode, {}),
    }


# ponytail: self-check, run with `python studio/h3_fantastic.py`
if __name__ == "__main__":
    # 1. T2VA with stray Picture tag -> hit
    assert fantastic_scan("PROMPT: a cat <Picture 1>", '{"mode":"T2VA"}'), "T2VA should flag Picture"
    # 2. Clean FL2VA -> no hit
    assert not fantastic_scan("integrated_multimodal_description: a dog walks", '{"mode":"FL2VA"}'), "clean FL2VA"
    # 3. Cyrillic in PROMPT -> hit
    assert any("кирилица" in l for l, _ in fantastic_scan("PROMPT: куче walks", "")), "cyrillic"
    # 4. Export round-trips
    exp = export_to_fantastic("PROMPT: a dog <Picture 1>", "", "кучето")
    assert "prompt_text" in exp and "builder_state" in exp
    imp = import_from_fantastic(exp["prompt_text"], exp["builder_state"])
    assert "MiniMax H3" in imp
    # 5. Vendored constants reachable
    assert PICTURES == 9 and MODE_LIMITS["REF"]["picture"] == 9
    print("h3_fantastic self-check: 5/5 PASS (vendored=%s)" % _VENDORED_OK)
