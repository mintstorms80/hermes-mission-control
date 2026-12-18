"""Pin rule 7 of structure_scan(): render discipline (per-shot 8s, 9:16).

2026-12-13: the live queue accepted a draft whose header said "5 кадъра /
25s / вертикално" with no 9:16 anywhere. Parser tolerance let it through, so
the operator would have rendered the whole script as ONE clip - the exact
thing CLAUDE.md (render discipline, 22.09 x3) and LOCAL-DELTAS 2322 forbid
(1 блок = 1 клип от 8s, 9:16).

The rule is scoped to the multi-shot form (a draft that declares [x-y s]
spans); the MiniMax H3 continuous-shot template must stay untouched.
"""
import importlib.util
import os
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "loop", os.path.join(os.path.dirname(__file__), "..", "studio", "loop.py"))
loop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(loop)

S = "стар светъл лабрадор с кафяво яке"


def _draft(header, spans):
    lines = [header]
    for i, (span, text) in enumerate(spans, 1):
        lines += ["▸ КАДЪР %d %s" % (i, span), "PROMPT: %s" % text]
    return "\n".join(lines)


# 2026-12-13: the arc is 3 round-length shots and the hook is its own marker
# line (2-2.5s), so no shot has to be 3s to satisfy rule 1.
GOOD = _draft("СКРИПТ #1 · тема · формат: 3 кадъра × 8s / 24s / 9:16", [
    ("[0.0–8.0s]", "%s седи в кухнята" % S),
    ("[0.0–8.0s]", "%s поглежда празната купа" % S),
    ("[0.0–8.0s]", "%s яде доволно" % S),
]).replace("▸ КАДЪР 1", "▸ ХУК [0.0–2.5s] · първите секунди\n▸ КАДЪР 1", 1)


class RenderDiscipline(unittest.TestCase):
    def names(self, draft):
        return [name for name, _ in loop.structure_scan(draft)]

    def test_clean_per_shot_draft_has_no_render_hits(self):
        self.assertNotIn("кадър над 8s", self.names(GOOD))
        self.assertNotIn("липсва 9:16", self.names(GOOD))

    def test_span_over_8s_is_a_hit(self):
        bad = _draft("СКРИПТ #2 · тема · формат: 2 кадъра / 20s / 9:16", [
            ("[0.0–2.5s]", "%s седи в кухнята" % S),
            ("[2.5–15.0s]", "%s яде доволно" % S),
        ]).replace("▸ КАДЪР 1", "▸ ХУК [0.0–2.5s] · първите секунди\n▸ КАДЪР 1", 1)
        self.assertIn("кадър над 8s", self.names(bad))

    def test_missing_aspect_ratio_is_a_hit(self):
        bad = _draft("СКРИПТ #3 · тема · формат: 3 кадъра / 24s / вертикално", [
            ("[0.0–8.0s]", "%s седи в кухнята" % S),
            ("[0.0–8.0s]", "%s яде доволно" % S),
        ])
        self.assertIn("липсва 9:16", self.names(bad))

    def test_1080x1920_counts_as_vertical(self):
        ok = _draft("СКРИПТ #4 · тема · формат: 2 кадъра / 16s / 1080x1920", [
            ("[0.0–8.0s]", "%s седи в кухнята" % S),
            ("[0.0–8.0s]", "%s яде доволно" % S),
        ])
        self.assertNotIn("липсва 9:16", self.names(ok))

    def test_publishing_kit_is_stripped_before_scanning(self):
        # The trailing ### TIKTOK PUBLISHING KIT is metadata, not script.
        draft = GOOD + "\n### TIKTOK PUBLISHING KIT\n#9:16 #dogs"
        stripped = loop.strip_publishing_kit(draft)
        self.assertNotIn("TIKTOK PUBLISHING KIT", stripped)
        self.assertEqual(loop.structure_scan(stripped), [])

    def test_kit_hashtags_cannot_satisfy_the_aspect_rule(self):
        # A "#9:16" hashtag in the KIT must not rescue a script that never
        # states 9:16 - the shipped draft is what gets rendered, not the tags.
        script = GOOD.replace("9:16", "вертикално")
        draft = script + "\n### TIKTOK PUBLISHING KIT\n#9:16 #dogs"
        stripped = loop.strip_publishing_kit(draft)
        self.assertIn("липсва 9:16", [n for n, _ in loop.structure_scan(stripped)])

    def test_non_round_clip_length_is_a_hit(self):
        # 7.5s is not a clip length any generator renders, so the operator would
        # have to stretch or trim it - the exact trimming the arc change removes.
        draft = _draft("СКРИПТ #12 · тема · формат: 3 кадъра / 15s / 9:16 · генератор: Gemini Omni Flash", [
            ("[0.0–2.5s]", "%s седи в кухнята" % S),
            ("[2.5–7.5s]", "%s вдига очи" % S),
            ("[7.5–15.0s]", "%s яде доволно" % S),
        ]).replace("▸ КАДЪР 1", "▸ ХУК [0.0–2.5s] · първите секунди\n▸ КАДЪР 1", 1)
        self.assertIn("кадър с некратна дължина", self.names(draft))

    def test_hook_marker_is_not_treated_as_a_clip(self):
        # The ХУК line is 2.5s on purpose - text pacing, not a render request.
        self.assertNotIn("кадър с некратна дължина", self.names(GOOD))

    def test_knowledge_arc_is_15s(self):
        # Автор 2026-12-13: only round clip lengths are renderable, so the arc is
        # 3 x 5s = 15s (Omni max). This keeps the doc and the code from drifting
        # apart silently - the writer reads the doc, the gate reads the draft.
        doc = (pathlib.Path(__file__).resolve().parent.parent
               / "studio" / "knowledge" / "SCRIPT-ENGINE-v1.md").read_text(encoding="utf-8")
        self.assertIn("3 кадъра × 5s / 15s", doc)
        self.assertIn("Бит 1 [0.0–5.0s]", doc)
        self.assertIn("Бит 2 [5.0–10.0s]", doc)
        self.assertIn("Бит 3 [10.0–15.0s]", doc)

    def _arc15(self, gen, with_hook=True):
        lines = ["СКРИПТ #10 · тема · формат: 3 кадъра × 5s / 15s / 9:16 · генератор: " + gen]
        if with_hook:
            lines.append("▸ ХУК [0.0–3.0s] · първите 3 секунди")
        for i, (span, text) in enumerate([
                ("[0.0–5.0s]", "%s седи в кухнята" % S),
                ("[5.0–10.0s]", "%s вдига очи" % S),
                ("[10.0–15.0s]", "%s яде доволно" % S)], 1):
            lines += ["▸ КАДЪР %d %s" % (i, span), "PROMPT: %s" % text]
        return "\n".join(lines)

    def test_five_second_beats_pass_on_both_generators(self):
        # 5s is the smallest round clip length, so the hook carries its own
        # marker inside frame 1 - otherwise the first interval reads as the hook.
        for gen in ("Veo 3", "Gemini Omni Flash"):
            self.assertEqual([], [n for n, _ in loop.structure_scan(self._arc15(gen))], gen)

    def test_five_second_frame_without_a_hook_marker_is_still_a_hit(self):
        # The bar is not lowered: no ХУК span means the 5s first frame reads as
        # a 5s hook and is rejected.
        self.assertIn("кука над 3s",
                      [n for n, _ in loop.structure_scan(self._arc15("Veo 3", with_hook=False))])

    def test_omni_allows_a_longer_clip(self):
        # Gemini Omni Flash renders up to 15s per clip (Автор, 2026-12-13), so a
        # 12s beat is renderable 1:1 there while Veo 3 would force a trim.
        omni = _draft("СКРИПТ #8 · тема · формат: 2 кадъра / 40s / 9:16 · генератор: Gemini Omni Flash", [
            ("[0.0–3.0s]", "%s седи в кухнята" % S),
            ("[3.0–15.0s]", "%s яде доволно" % S),
        ])
        self.assertNotIn("кадър над 15s", self.names(omni))
        self.assertNotIn("кадър над 8s", self.names(omni))

    def test_same_beat_on_veo_is_still_a_hit(self):
        veo = _draft("СКРИПТ #9 · тема · формат: 2 кадъра / 40s / 9:16 · генератор: Veo 3", [
            ("[0.0–3.0s]", "%s седи в кухнята" % S),
            ("[3.0–15.0s]", "%s яде доволно" % S),
        ])
        self.assertIn("кадър над 8s", self.names(veo))

    def test_continuous_shot_draft_is_not_touched(self):
        # MiniMax H3 path: one master prompt, no [x-y s] spans.
        h3 = ("СКРИПТ #5 · тема · генератор: MiniMax H3\n"
              "[Shot 1] %s седи в кухнята\n" % S)
        names = self.names(h3)
        self.assertNotIn("кадър над 8s", names)
        self.assertNotIn("липсва 9:16", names)


if __name__ == "__main__":
    unittest.main()
