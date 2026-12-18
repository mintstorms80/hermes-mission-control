"""Subagent's unaddressed edge cases, asserted against the CURRENT code.
Hermetic pure functions. Failing cases name the next concrete defect.
"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.h3_fantastic import _extract_bodies, import_from_fantastic, validate_payload

VISUAL = "[Shot 1] A lantern glows on a wooden table.\n[Shot 2] At 00:01.800, the camera drifts closer."
SOUND = "overall_soundscape:\nA low wind and a quiet creak.\nnon_diegetic_music: N/A"
POST = '▸ ПОСТ-ПРОДУКЦИЯ / ТЕКСТОВЕ (български):\n▸ [0.0–3.0s] · HOOK ТЕКСТ: "Светлина"\n📝 CAPTION: Надпис'
DUAL = ("СКРИПТ #1 · dual · цел: H3 · генератор: MiniMax H3\n"
        "🎥 MASTER VIDEO PROMPT:\nPROMPT:\n" + VISUAL + "\n"
        "🔊 MASTER AUDIO PROMPT:\nPROMPT:\nA low wind and a quiet creak.\n" + POST)


class SubagentEdgeCases(unittest.TestCase):
    def test_dual_headings_kept_and_post_excluded(self):
        for newline in ('\n', '\r\n'):
            bodies = _extract_bodies(DUAL.replace('\n', newline))
            joined = '\n'.join(bodies)
            self.assertIn('[Shot 2]', joined, newline)
            self.assertIn('MASTER AUDIO', joined.upper(), newline)
            self.assertNotIn('HOOK ТЕКСТ', joined, newline)

    def test_dual_export_roundtrip_preserves_audio(self):
        exp = __import__('studio.h3_fantastic', fromlist=['export_to_fantastic']).export_to_fantastic(DUAL)
        self.assertIn('A low wind', exp['prompt_text'])
        self.assertNotIn('HOOK ТЕКСТ', exp['prompt_text'])
        back = import_from_fantastic(exp['prompt_text'], exp['builder_state'])
        self.assertIn('MASTER AUDIO', back.upper())

    def test_import_state_dict_guard(self):
        # Valid JSON [] must not crash import; imported wrapper is nonempty.
        draft = import_from_fantastic('[Shot 1] A lamp glows.', '[]')
        self.assertIn('[Shot 1] A lamp glows.', draft)

    def test_validate_covers_unsupported_sections(self):
        header_only = "СКРИПТ #1 · тема · генератор: MiniMax H3\n\n▸ ПОСТ-ПРОДУКЦИЯ:\n📝 CAPTION: Надпис"
        result = validate_payload(header_only, '')
        self.assertFalse(result['clean'], 'header-only draft must not report clean')


if __name__ == '__main__':
    unittest.main(verbosity=2)
