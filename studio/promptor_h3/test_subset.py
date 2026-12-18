"""Offline checks: python -B studio/promptor_h3/test_subset.py."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from studio.promptor_h3 import PromptBuilder, PostProcessor, TaskDetector, refine_messages
from studio.promptor_h3.py.utils import sanitize_llm_output

ROOT = Path(__file__).resolve().parent


class SubsetTests(unittest.TestCase):
    def test_pure_imports_and_manifest(self):
        self.assertFalse(any(name == 'numpy' or name.startswith(('comfy', 'folder_paths'))
                             or '.provider_' in name or '.config_manager' in name
                             for name in sys.modules))
        manifest = json.loads((ROOT / 'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))
        for entry in manifest['files']:
            self.assertEqual(hashlib.sha256((ROOT / entry['path']).read_bytes()).hexdigest(), entry['sha256'])
            if entry['mode'] == 'verbatim':
                self.assertEqual(entry['sha256'], entry['source_sha256'])
            if entry.get('source'):
                source = Path(manifest['source_root']) / entry['source']
                if source.exists():
                    self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), entry['source_sha256'])
                    if 'source_lines' in entry:
                        start, end = entry['source_lines']
                        fragment = ''.join(source.read_text(encoding='utf-8').splitlines(keepends=True)[start - 1:end])
                        self.assertIn(fragment, (ROOT / entry['path']).read_text(encoding='utf-8'))
                        self.assertEqual(hashlib.sha256(fragment.encode('utf-8')).hexdigest(), entry['extracted_sha256'])

    def test_templates_and_builder(self):
        builder = PromptBuilder()
        self.assertEqual(len(list(builder.templates_dir.glob('*.txt'))), 10)
        for mode in ('T2V', 'I2V', 'I2VA', 'FL2VA', 'L2VA', 'Ref2VA', 'V2V', 'V2VA', 'A2V'):
            prompt = builder.build_system_prompt(mode, duration=5.0)
            self.assertIn((ROOT / 'templates' / (mode.lower() + '.txt')).read_text(encoding='utf-8').strip(), prompt)
            self.assertIn('Video Duration: 5.0 seconds.', prompt)
        blueprint = builder.build_blueprint_user_message('A leaf floats on a pond.', 5.0, 'T2V')
        storyboard = builder.build_storyboard_user_message(blueprint, 'A leaf floats on a pond.', 5.0, 'T2V')
        self.assertIn('A leaf floats on a pond.', storyboard)
        self.assertIn('5.000s', storyboard)
        self.assertIn('Simplified Chinese', builder.build_blueprint_system_prompt('Chinese'))
        self.assertIn('<Picture 2>', builder.generate_alignment_instruction('FL2VA', 5.0, 2))

    def test_detector(self):
        cases = [(0, False, False, 'T2V'), (1, False, False, 'I2V'),
                 (1, False, True, 'I2VA'), (2, False, False, 'FL2VA'),
                 (3, False, False, 'Ref2VA'), (1, True, False, 'Ref2VA'),
                 (0, True, False, 'V2V'), (0, True, True, 'V2VA'), (0, False, True, 'A2V')]
        for images, video, audio, expected in cases:
            self.assertEqual(TaskDetector.detect(images, video, audio), expected)
        self.assertEqual(TaskDetector.detect(user_override='L2VA'), 'L2VA')

    def test_clean_neutral_storyboard(self):
        raw = '<think>planning</think>\n```text\n[Shot 1] At 00:00.000 a leaf floats on a pond.\n\nAudio: Soft water ripples.\nMusic: N/A\n```'
        expected = ('integrated_multimodal_description:\n[Shot 1] At 00:00.000 a leaf floats on a pond.'
                    '\n\noverall_soundscape:\nSoft water ripples.\n\nnon_diegetic_music:\nN/A')
        self.assertEqual(PostProcessor.clean(raw), expected)
        self.assertEqual(sanitize_llm_output('<think>unfinished'), '')
        self.assertEqual(sanitize_llm_output('{"prompt": "a\\nb"}'), 'a\nb')
        self.assertEqual(PostProcessor.clean(''), '')

    def test_composer(self):
        composer = json.loads((ROOT / 'composer.json').read_text(encoding='utf-8'))
        self.assertEqual(len(composer['TEMPLATES']), 8)
        self.assertEqual(len(composer['TAG_SUGGESTIONS']), 19)
        self.assertIn('Custom / Blank', composer['TEMPLATES'])
        self.assertEqual(composer['TAG_SUGGESTIONS'][4]['insert'], '[Shot 1] ')

    def test_composer_extraction_rejects_code(self):
        from scripts.extract_promptor_sources import extract_composer
        safe = 'const TEMPLATES = {\n"test": `quiet pond`\n};\nconst TAG_SUGGESTIONS = [\n{label: "x", insert: "x"}\n];'
        self.assertEqual(extract_composer(safe)[0]['TEMPLATES'], {'test': 'quiet pond'})
        for payload in ('`${process.exit()}`', 'process.exit()', '(()=>{return "x"})()', 'globalThis'):
            with self.assertRaises(ValueError):
                extract_composer(safe.replace('`quiet pond`', payload))

    def test_refine(self):
        branches = {'<Subject 1>': ('Concept Stylist', 2048), '[Shot 1]': ('Film Visual Director', 2048),
                    'summary': ('Narrative Editor', 2048), 'retention_analysis': ('Tracking Specialist', 2048),
                    'detailed_description': ('Multi-Shot Director', 4096),
                    'overall_soundscape': ('Sound Designer', 2048), 'non_diegetic_music': ('Music Supervisor', 2048),
                    'entire prompt': ('Master Prompt Architect', 4096)}
        content = 'At 00:00.000 <Picture 1> sits beside <Video 1>. (S1) <d>[EN]Hello</d>'
        for section, (role, limit) in branches.items():
            messages = refine_messages(section, content, 'Keep the quiet mood.')
            self.assertIn(role, messages['system_prompt'])
            self.assertIn(content, messages['user_message'])
            self.assertIn('User Revision Goal: Keep the quiet mood.', messages['user_message'])
            self.assertIn('[MANDATORY REFERENCE TAGS & TIMESTAMPS]', messages['user_message'])
            self.assertEqual(messages['max_tokens'], limit)
            self.assertEqual(messages['temperature'], 0.7)
        self.assertEqual(refine_messages('summary', '')['status'], 'error')
        self.assertIn('Creative Variation:', refine_messages('summary', 'A pond.', is_retry=True)['user_message'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
