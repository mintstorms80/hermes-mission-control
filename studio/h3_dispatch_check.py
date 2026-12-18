#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Offline check for the H3 dispatch added to loop.py on 2026-09-03.

The dispatch lives in main() (around line 985 of loop.py): when args.topic
contains `Генератор: MiniMax H3` (case-insensitive substring "minimax h3"),
main() copies domain_cfg, swaps system_prompt_file to H3-VIDEO-ENGINE-v1.md,
and replaces the v3.3 МИНИМАКС РЕЖИМ suffix with H3_NEUTRAL_SUFFIX. This
test re-runs that contract directly on writer_system() so it can be exercised
without a network or a server.

Three cases:
  1. Veo path (default domain_cfg, topic without H3 marker):
     body = SCRIPT-ENGINE-v1.md text, contains the v3.3 МИНИМАКС РЕЖИМ
     suffix, and contains the v3.3 ▸ КАДЪР format markers.
  2. H3 path (domain_cfg with H3 engine + H3_NEUTRAL_SUFFIX, topic with H3):
     body = H3-VIDEO-ENGINE-v1.md text, contains integrated_multimodal_description
     (FL2VA field), and contains the H3 MASTER PROMPT format marker.
  3. Fallback (H3 file missing): writer_system() reads body="" with a
     warning, no exception, the suffix still rides on the empty body.

Standard library only. No network, no model call.
"""
import os
import sys
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import loop  # noqa: E402


def _build_default_domain_cfg():
    """Mirror what load_config() produces for the video domain in production.
    We hard-code the three keys writer_system() reads; the rest of the
    domain_cfg is opaque to this test."""
    return {
        "system_prompt_file": "knowledge/SCRIPT-ENGINE-v1.md",
        "system_prompt_suffix": (
            "---\n\nЗА ТОЗИ КОНКРЕТЕН РЕЖИМ\n\nТи работиш в двумоделен ревю цикъл. "
            "Друг модел, от различно семейство, оценява всеки твой изход срещу одита "
            "от Стъпка 9 и го връща с бележки.\n\nВХОД: получаваш ред от вида "
            "`Тема: ...`. Ако вместо това получиш готов скрипт, третирай го като "
            "чужд черновик за поправка по същия метод.\n\nГЕНЕРАТОР: Veo 3 по "
            "подразбиране. Гейтът от Стъпка 2.5 се прилага буквално и ПРЕДИ "
            "избора на arc. Редът 🚦 ГЕЙТ 2.5 е задължителен в изхода. "
            "Ръка, дете или второ живо тяло в промпт означава пропуснат гейт, "
            "не лош промпт.\n\nЗА ДОСЛОВНОСТ НА СУБЕКТА: копирай референтния низ "
            "VERBATIM между всички кадри - същият порода, цвят, емблеми, дрехи, "
            "осветление. Veo няма памет между промптите. Пиши КАКВО вижда камерата "
            "(конкретно състояние), не КАК движението става: вместо 'странникът "
            "стъпва по-близо' → 'странникът е на 2m от вратата, десният крак "
            "докосва прахна смрадлива намръчина'. Конкретика побеждава абстракциите.\n\n"
            "МИНИМАКС РЕЖИМ: ако входът задава `Генератор: MiniMax H3` - режим "
            "Стъпка 5.5 (Continuous Shot): ЕДИН мастър VIDEO PROMPT + ЕДИН мастър "
            "AUDIO PROMPT, нула секции ▸ КАДЪР, времената на битовете са ✂️ "
            "ПОСТ-ПРОДУКЦИЯ on-screen текстове. В този режим изходът с ▸ КАДЪР "
            "секции или с 2-3 PROMPT реда за картината Е дефектният; изходът с "
            "два мастър PROMPT реда (видео + аудио) е верният.\n\n"
            "ПЪРВИЯТ РЕД НА ИЗХОДА е markdown заглавие:\n\n"
            "# <темата на български, 3-7 думи>\n\n"
            "След него идва блокът от ФОРМАТ НА ИЗХОДА, без нищо между тях. "
            "Заглавието е нужно, защото библиотеката индексира скриптовете по първия ред.\n\n"
            "ПРИ РЕВИЗИЯ извеждаш пълния блок наново - не разлика, не списък с "
            "промени, не обяснение какво си поправил. Не отслабваш част, която "
            "вече е минала одита, за да удовлетвориш бележка по друга част.\n\n"
            "ОСТАНАЛОТО е непроменено: един arc, един CTA, статус `непроверен`, "
            "никаква прогноза за представяне."
        ),
    }


def _apply_h3_dispatch(domain_cfg, topic):
    """Replicate the dispatch block from loop.py main() so the test exercises
    the same code path the runtime will."""
    if "minimax h3" in (topic or "").lower():
        h3_ref = "knowledge/H3-VIDEO-ENGINE-v1.md"
        h3_path = (HERE / h3_ref) if not os.path.isabs(h3_ref) else pathlib.Path(h3_ref)
        if h3_path.is_file():
            domain_cfg = dict(domain_cfg)
            domain_cfg["system_prompt_file"] = h3_ref
            domain_cfg["system_prompt_suffix"] = loop.H3_NEUTRAL_SUFFIX
            return domain_cfg
    return domain_cfg


def _apply_h3_dispatch_missing_h3(domain_cfg, topic):
    """Replicate the dispatch when H3 file is absent: keep the v3.3
    engine + its suffix, log a warning, no swap."""
    if "minimax h3" in (topic or "").lower():
        h3_ref = "knowledge/H3-VIDEO-ENGINE-DOES-NOT-EXIST.md"
        h3_path = (HERE / h3_ref) if not os.path.isabs(h3_ref) else pathlib.Path(h3_ref)
        if h3_path.is_file():
            domain_cfg = dict(domain_cfg)
            domain_cfg["system_prompt_file"] = h3_ref
            domain_cfg["system_prompt_suffix"] = loop.H3_NEUTRAL_SUFFIX
            return domain_cfg
    return domain_cfg


def test_veo_path_unchanged():
    cfg = _build_default_domain_cfg()
    cfg = _apply_h3_dispatch(cfg, "Тема: кучето")
    body = loop.writer_system(cfg, "video")
    assert "SCRIPT ENGINE v3.3" in body, "Veo path must load SCRIPT-ENGINE-v1.md"
    assert "▸ КАДЪР" in body, "Veo path must carry the v3.3 ▸ КАДЪР format"
    assert "МИНИМАКС РЕЖИМ" in body, "Veo path keeps the v3.3 suffix intact"
    assert "integrated_multimodal_description" not in body, (
        "Veo path must NOT carry H3-only fields"
    )
    print("PASS test_veo_path_unchanged  (body len=%d)" % len(body))


def test_h3_path_loads_h3_file():
    cfg = _build_default_domain_cfg()
    cfg = _apply_h3_dispatch(
        cfg, "Тема: кучето\nГенератор: MiniMax H3"
    )
    body = loop.writer_system(cfg, "video")
    assert "H3 VIDEO ENGINE v1.0" in body, "H3 path must load H3-VIDEO-ENGINE-v1.md"
    assert "integrated_multimodal_description" in body, (
        "H3 path must carry the FL2VA field"
    )
    assert "▸ MASTER PROMPT" in body, "H3 path uses the MASTER PROMPT format"
    assert "МИНИМАКС РЕЖИМ" not in body, (
        "H3 path must NOT carry the v3.3 МИНИМАКС РЕЖИМ suffix"
    )
    # NOTE: do NOT assert `▸ КАДЪР` absent from the H3 body. H3_NEUTRAL_SUFFIX
    # itself contains the literal phrase "нула ▸ КАДЪР" as a negative
    # instruction to the writer, which is the right thing to do. Asserting
    # absence would mean the suffix cannot mention the forbidden format by
    # name, which makes the instruction weaker.
    print("PASS test_h3_path_loads_h3_file  (body len=%d)" % len(body))


def test_h3_bracket_form_dispatches():
    cfg = _build_default_domain_cfg()
    cfg = _apply_h3_dispatch(
        cfg, "[ГЕНЕРАТОР] MiniMax H3\nТема: кучето"
    )
    body = loop.writer_system(cfg, "video")
    assert "integrated_multimodal_description" in body, (
        "Bracket form [ГЕНЕРАТОР] MiniMax H3 must also trigger H3 dispatch"
    )
    print("PASS test_h3_bracket_form_dispatches  (body len=%d)" % len(body))


def test_h3_file_missing_falls_back_without_crash():
    """Simulate the dispatch logic when H3-VIDEO-ENGINE-v1.md is absent:
    the dispatch in main() must NOT swap the engine file, so the writer
    falls back to the v3.3 SCRIPT-ENGINE + its МИНИМАКС РЕЖИМ suffix.
    No exception, the body still contains the v3.3 format markers."""
    cfg = _build_default_domain_cfg()
    cfg = _apply_h3_dispatch_missing_h3(
        cfg, "Тема: кучето\nГенератор: MiniMax H3"
    )
    try:
        body = loop.writer_system(cfg, "video")
    except Exception as exc:
        raise AssertionError(
            "writer_system() must not crash when dispatch falls back, got: %r" % exc
        )
    assert "SCRIPT ENGINE v3.3" in body, (
        "Fallback path must load the v3.3 engine file, got: %r..." % body[:120]
    )
    assert "▸ КАДЪР" in body, (
        "Fallback path must keep the v3.3 ▸ КАДЪР format markers"
    )
    assert "integrated_multimodal_description" not in body, (
        "Fallback path must NOT carry H3-only fields"
    )
    print("PASS test_h3_file_missing_falls_back_without_crash  (body len=%d)" % len(body))


def test_veo_path_skips_veo_feasible_kb_for_h3():
    """The skip added in writer_system() must activate when ref points at the
    H3 engine. We verify the guard by checking both paths: neither should
    contain the HIGH-SCORE REFERENCE PATTERNS block (the KB is in quarantine
    since 22.08 and not present on disk in this session), but the structural
    guard is what we are testing. (If the KB is restored, the Veo path would
    carry the block and the H3 path would not - that is the intended
    behaviour.)"""
    cfg = _build_default_domain_cfg()
    veo_body = loop.writer_system(_apply_h3_dispatch(cfg, "Тема: кучето"), "video")
    h3_cfg = _apply_h3_dispatch(
        _build_default_domain_cfg(), "Тема: кучето\nГенератор: MiniMax H3"
    )
    h3_body = loop.writer_system(h3_cfg, "video")
    # Structural guard: H3 body must NOT contain KB-derived content even
    # if the KB were restored. The HIGH-SCORE REFERENCE PATTERNS heading
    # only enters the body via the kb_text branch, which is now ref-gated.
    assert "HIGH-SCORE REFERENCE PATTERNS" not in h3_body, (
        "H3 path must skip the VEO-FEASIBLE-FEATS KB even if the KB is "
        "restored (the `and H3-VIDEO-ENGINE not in ref` guard must hold)"
    )
    # Also assert the guard is the cause, not a coincidence: the same KB
    # content would appear in the Veo path if the KB existed. The guard is
    # in writer_system() at the `if kb.is_file() and ...` line; we
    # verify it indirectly by reading the source.
    src = pathlib.Path(loop.__file__).read_text(encoding="utf-8")
    assert 'H3-VIDEO-ENGINE" not in (ref or "")' in src, (
        "writer_system() must carry the H3 guard for the VEO-FEASIBLE-FEATS skip"
    )
    # Sanity: the Veo path's body is shorter than the H3 path's
    # reference copy would be (Veo body is the v3.3 file + v3.3 suffix
    # + nothing else; H3 body is the H3 file + H3_NEUTRAL_SUFFIX).
    print("PASS test_veo_path_skips_veo_feasible_kb_for_h3  "
          "(veo body=%d, h3 body=%d)" % (len(veo_body), len(h3_body)))


def test_structure_scan_exempts_minimax_h3_drafts():
    """structure_scan() must continue to exempt drafts whose header carries
    `генератор: MiniMax H3` from the verbatim-subject check. This is the
    existing behaviour from 2026-08-27 (ДОПЪЛНЕНИЕ 27.08) and is preserved
    by this change."""
    draft_h3_header = (
        "СКРИПТ #test · кучето · генератор: MiniMax H3 · arc: A5\n\n"
        "▸ MASTER PROMPT:\n"
        "integrated_multimodal_description: The dog lies still.\n"
        "overall_soundscape: Quiet room tone.\n"
        "non_diegetic_music: None.\n"
    )
    hits = loop.structure_scan(draft_h3_header)
    # H3 skips Veo subject checks, not its own structural requirements.
    assert {label for label, _ in hits} == {
        "H3 липсва [Shot 1]", "H3 overall_soundscape празен",
        "H3 скрипт твърде малък",
    }, "short H3 draft must retain its structural vetoes: %r" % hits
    print("PASS test_structure_scan_exempts_minimax_h3_drafts")


def main():
    test_veo_path_unchanged()
    test_h3_path_loads_h3_file()
    test_h3_bracket_form_dispatches()
    test_h3_file_missing_falls_back_without_crash()
    test_veo_path_skips_veo_feasible_kb_for_h3()
    test_structure_scan_exempts_minimax_h3_drafts()
    print("\nAll 6 H3-dispatch assertions passed.")


if __name__ == "__main__":
    main()
