"""Plan 4.2: lossless H3 export through the shared extractor.
Hermetic: pure functions, LF+CRLF fixtures, no models, no DB, no server.
"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.h3_fantastic import _extract_bodies, export_to_fantastic, fantastic_scan, validate_payload, import_from_fantastic

MASTER = """СКРИПТ #x · тест · цел: H3 · формат: 1 continuous shot / 15s / 16:9 · генератор: MiniMax H3 · arc: A5
🚦 ГЕЙТ 2.5: субект=[лампа] · обект=[—] · агент=[—] · ъгъл=[оригинален]

▸ MASTER PROMPT (MiniMax H3):
integrated_multimodal_description:
[Shot 1] A brass lamp glows on a wooden table.
[Shot 2] At 00:01.800, the camera drifts closer to the lamp.
overall_soundscape: distant wind, soft room tone
non_diegetic_music: N/A

▸ ПОСТ-ПРОДУКЦИЯ / ТЕКСТОВЕ (български):
▸ [0.0–3.0s] · HOOK ТЕКСТ: "старо"
"""

STANDALONE_IMMD = """integrated_multimodal_description:
[Shot 1] A lantern sways above the porch.
[Shot 2] At 00:02.000, a moth circles the glass.
overall_soundscape: crickets, far off thunder
non_diegetic_music: N/A
"""

DUAL_PROMPT = "PROMPT: first shot of the dog.\nPROMPT: second shot, the dog runs.\n"


class H3ExportTests(unittest.TestCase):
    def test_legacy_master_visual_once_sound_kept(self):
        for newline in ('\n', '\r\n'):
            draft = MASTER.replace('\n', newline)
            bodies = _extract_bodies(draft)
            joined = '\n'.join(bodies)
            self.assertEqual(joined.count('[Shot 1] A brass lamp glows'), 1, newline)
            self.assertEqual(joined.count('[Shot 2]'), 1, newline)
            self.assertIn('overall_soundscape: distant wind', joined, newline)
            self.assertIn('non_diegetic_music: N/A', joined, newline)
            self.assertNotIn('HOOK ТЕКСТ', joined, newline)

    def test_standalone_immd_keeps_sound_and_music(self):
        for newline in ('\n', '\r\n'):
            bodies = _extract_bodies(STANDALONE_IMMD.replace('\n', newline))
            joined = '\n'.join(bodies)
            self.assertEqual(joined.count('integrated_multimodal_description'), 1)
            self.assertIn('[Shot 2]', joined)
            self.assertIn('overall_soundscape: crickets', joined)
            self.assertIn('non_diegetic_music: N/A', joined)

    def test_dual_prompt_lines_all_kept(self):
        bodies = _extract_bodies(DUAL_PROMPT)
        self.assertEqual(len(bodies), 2)
        self.assertIn('first shot', bodies[0])
        self.assertIn('second shot', bodies[1])

    def test_export_roundtrip_no_duplicate(self):
        exp = export_to_fantastic(MASTER)
        self.assertEqual(exp['prompt_text'].count('[Shot 1] A brass lamp glows'), 1)
        self.assertIn('overall_soundscape', exp['prompt_text'])
        back = import_from_fantastic(exp['prompt_text'], exp['builder_state'])
        reexp = export_to_fantastic(back)
        self.assertEqual(reexp['prompt_text'].count('[Shot 1] A brass lamp glows'), 1)
        self.assertEqual(reexp['prompt_text'].count('overall_soundscape'), 1)

    def test_export_json_preserves_exact_body(self):
        import json
        expected = ("integrated_multimodal_description:\n"
                    "[Shot 1] A brass lamp glows.\n"
                    "overall_soundscape: distant wind\n"
                    "non_diegetic_music: quiet piano")
        draft = "▸ MASTER PROMPT (MiniMax H3):\n" + expected + "\n\n▸ POST\nexcluded"
        payload = export_to_fantastic(draft)
        restored = json.loads(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(restored['prompt_text'], expected)
        self.assertIn('overall_soundscape: distant wind', restored['prompt_text'])
        self.assertIn('non_diegetic_music: quiet piano', restored['prompt_text'])

    def test_empty_validate_not_clean(self):
        result = validate_payload('', '')
        self.assertFalse(result['clean'])

    def test_scan_still_flags_cyrillic(self):
        self.assertTrue(any('кирилица' in label
                            for label, _ in fantastic_scan(MASTER.replace('A brass', 'месингова'))))


if __name__ == '__main__':
    unittest.main()
