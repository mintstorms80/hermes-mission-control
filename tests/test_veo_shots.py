"""Pin the tolerant _veo_shots extractor (2026-09-22.format-readers).

Regression context: the old strict `^PROMPT:` matched only the deprecated
per-beat montage format, so Export Veo returned the bare topic for every
script in the current Step-10 format (`▸ VEO ПРОМПТ:`), and the label is
written by a MODEL so it arrives decorated. Corpus: 297→327 artifacts yield
shots, 0 regressions on the old format. The same tolerant pattern lives in
parser.js — a change here should be mirrored there (see tests/check_parser_fixtures.cjs).
"""
import importlib.util
import os
import unittest

_spec = importlib.util.spec_from_file_location(
    "srv", os.path.join(os.path.dirname(__file__), "..", "server.py"))
srv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(srv)

OLD_BEATS = """КАДЪР 1 · HOOK
PROMPT: a small cardboard box in the rain

КАДЪР 2 · TENSION
PROMPT: a stray dog curls around the box

КАДЪР 3 · PAYOFF
PROMPT: close-up, dog and kitten nuzzle"""

STEP10_INLINE = """Тема: дюна
▸ VEO ПРОМПТ: a smooth sand dune under flat harsh midday light
▸ VEO ПРОМПТ: the same dune, wind carving ridges
▸ VEO ПРОМПТ: the dune at dusk, ridges sharp"""

STEP10_NEXTLINE = """Тема: дюна
▸ VEO ПРОМПТ: (един, за целия клип)
At first a smooth undisturbed sand dune under flat harsh midday light.
"""


class VeoShotsTests(unittest.TestCase):
    def test_old_beat_format_unchanged(self):
        self.assertEqual(len(srv._veo_shots(OLD_BEATS)), 3)

    def test_current_step10_same_line(self):
        self.assertEqual(len(srv._veo_shots(STEP10_INLINE)), 3)
        shots = srv._veo_shots(STEP10_INLINE)
        self.assertTrue(shots[0].startswith("a smooth sand dune"))

    def test_current_step10_next_line_with_parenthetical(self):
        shots = srv._veo_shots(STEP10_NEXTLINE)
        self.assertEqual(len(shots), 1)
        self.assertTrue(shots[0].startswith("At first a smooth"))

    def test_decorated_label(self):
        text = "🎞️ **VEO ПРОМПТ:** a chocolate labrador yawns\n\n▶️ **VEO ПРОМПТ:** it looks at the door"
        self.assertEqual(len(srv._veo_shots(text)), 2)

    def test_veo_3_latin_label(self):
        text = "VEO 3 PROMPT: a labrador eats\nVEO 3 PROMPT: it drinks"
        self.assertEqual(len(srv._veo_shots(text)), 2)

    def test_no_prompt_no_shots(self):
        self.assertEqual(srv._veo_shots("празен текст без скрипт"), [])
        self.assertEqual(srv._veo_shots(""), [])

VIDEO_LABEL = """КАДЪР 1 · HOOK
**VIDEO PROMPT (Veo 3):** a wet alley at night, neon reflections

КАДЪР 2 · TENSION
**VIDEO PROMPT:** the same alley, a shadow crosses

КАДЪР 3 · PAYOFF
**VIDEO PROMPT (Veo 3):** the alley empty, one neon flickers"""

H3_BLOCK = """Тема: котенца
▸ MASTER PROMPT (MiniMax H3):

integrated_multimodal_description: A vertical 9:16 shot of a cardboard box
in the rain, a kitten inside, shallow depth of field.
"""


class SecondLabelPassTests(unittest.TestCase):
    """2026-09-22 (b): VIDEO PROMPT + MiniMax H3 families, both were 0 shots."""

    def test_video_prompt_label_read(self):
        shots = srv._veo_shots(VIDEO_LABEL)
        self.assertEqual(len(shots), 3)
        self.assertTrue(shots[0].startswith("a wet alley at night"))
        self.assertNotIn("Veo 3", shots[0])

    def test_h3_master_prompt_block_read(self):
        shots = srv._veo_shots(H3_BLOCK)
        self.assertEqual(len(shots), 1)
        self.assertIn("cardboard box", shots[0])

    def test_json_prompt_text_read(self):
        raw = '{"prompt_text": "a chrome ball falls into a black bowl"}'
        self.assertEqual(srv._veo_shots(raw), ["a chrome ball falls into a black bowl"])

    def test_none_and_junk_stay_empty(self):
        self.assertEqual(srv._veo_shots(None), [])
        self.assertEqual(srv._veo_shots("PROMPT-less prose about dogs"), [])


if __name__ == "__main__":
    unittest.main()