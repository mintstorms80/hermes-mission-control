"""Pin the bit-2/payoff rule + tolerant prompt reading in structure_scan().

2026-09-22: CLAUDE.md claimed "бит 2 ... живее в structure_scan()" but the
function had no such rule (4 rules only). This pins rule 5 (explicit payoff
markers in beat 2, >=3 prompts only) and the tolerant `▸ VEO ПРОМПТ` prompt
extraction (`_shot_prompt_lines`) so the verbatim-subject rule runs on the
current Step-10 format too.
"""
import importlib.util, os, unittest

_spec = importlib.util.spec_from_file_location(
    "loop", os.path.join(os.path.dirname(__file__), "..", "studio", "loop.py"))
loop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(loop)

S = "стар светъл лабрадор с кафяво яке"
CLEAN = "\n".join([
    "PROMPT: %s седи тихо в кухнята" % S,
    "PROMPT: %s поглежда празната купа" % S,
    "PROMPT: %s яде доволно" % S])
BIT2 = "\n".join([
    "PROMPT: %s седи тихо в кухнята" % S,
    "PROMPT: %s поглежда купа - кадърът разкрива payoff-а рано" % S,
    "PROMPT: %s яде доволно" % S])
CUR_CLEAN = "\n".join([
    "Тема: x",
    "▸ VEO ПРОМПТ: %s седи в кухнята" % S,
    "▸ VEO ПРОМПТ: %s гледа вратата" % S,
    "▸ VEO ПРОМПТ: %s ляга на килима" % S])


class StructureBit2Tests(unittest.TestCase):
    def test_bit2_veto_fires(self):
        hits = loop.structure_scan(BIT2)
        self.assertEqual([n for n, _ in hits], ["бит 2 разкрива payoff-а рано"])

    def test_no_false_positive_on_clean(self):
        self.assertEqual(loop.structure_scan(CLEAN), [])

    def test_needs_three_prompts(self):
        two = "\n".join(["PROMPT: aaa bbb ccc ddd eee",
                          "PROMPT: payoff twist reveal every word different here"])
        self.assertFalse(any("бит 2" in n for n, _ in loop.structure_scan(two)))

    def test_tolerant_prompt_reading(self):
        drifted = "\n".join(["Тема: x", "▸ VEO ПРОМПТ: %s седи в кухнята" % S,
                              "▸ VEO ПРОМПТ: млад мъж тича по улицата",
                              "▸ VEO ПРОМПТ: нещо друго съвсем"])
        self.assertTrue(any("субектът" in n for n, _ in loop.structure_scan(drifted)))

    def test_minimax_exempt_from_subject_rule(self):
        d = "генератор: MiniMax H3\n[integrated_multimodal_description] " + "дума " * 150
        self.assertFalse(any("субектът" in n for n, _ in loop.structure_scan(d)))


if __name__ == "__main__":
    unittest.main()
