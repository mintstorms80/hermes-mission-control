"""Име на артефакта: заглавие от експорта + кирилски slug без „untitled“.

2026-09-29 (реален случай): прогон с тема „malko kotence biva spasqvano ot
maika mu“ записа `content/writer/2026-09-29_untitled.md`, защото драфтът нямаше
ред „# Заглавие“ - старият `^#\\s+` не хващаше „## “/болднато, title оставаше
„Untitled“ и ВСЕКИ файл от деня излизаше неразличим „untitled“. Тестът държи
и двете половини на договора: разпознаване на заглавието (H1..H4, болднато,
падане към темата) и slug-а/колизиите във файловата система.

Hermetic: HERMES_HOME сочи в temp, никакви мрежови/DB извиквания.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import studio.loop as L


class TitleExtraction(unittest.TestCase):
    def test_h1_wins(self):
        self.assertEqual(L.artifact_title('# СКРИПТ #1589\n\nPROMPT: ...', 'тема'), 'СКРИПТ #1589')

    def test_h2_is_accepted(self):
        # регресията: старият ^#\s+ не хващаше „## “ → „Untitled“
        self.assertEqual(L.artifact_title('## Котенцето и майка му\n\ntext', 'тема'),
                         'Котенцето и майка му')

    def test_h4_and_leading_space(self):
        self.assertEqual(L.artifact_title('   #### Заглавие\n\ntext', 'тема'), 'Заглавие')

    def test_bold_heading(self):
        self.assertEqual(L.artifact_title('**Спасеното котенце**\n\ntext', 'тема'),
                         'Спасеното котенце')

    def test_falls_back_to_topic_first_line(self):
        # темата носи служебния суфикс на нов ред - в името влиза само първият ред
        self.assertEqual(L.artifact_title('няма заглавие тук', 'malko kotence\nГенератор: MiniMax H3'),
                         'malko kotence')

    def test_last_resort_is_untitled(self):
        self.assertEqual(L.artifact_title('', ''), 'Untitled')
        self.assertEqual(L.artifact_title(None, None), 'Untitled')

    def test_heading_of_only_hashes_is_ignored(self):
        self.assertEqual(L.artifact_title('#\n\n**Второ**', 'тема'), 'Второ')


class SlugAndCollision(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get('HERMES_HOME')
        os.environ['HERMES_HOME'] = self.tmp.name

    def tearDown(self):
        if self._old is None:
            os.environ.pop('HERMES_HOME', None)
        else:
            os.environ['HERMES_HOME'] = self._old
        self.tmp.cleanup()

    def test_cyrillic_kept_in_slug(self):
        p = L.save_artifact('Котенцето и майка му', 'x')
        self.assertEqual(p.name.split('_', 1)[1], 'котенцето-и-майка-му.md')

    def test_same_day_second_run_does_not_overwrite(self):
        a = L.save_artifact('Котенцето и майка му', 'първи')
        b = L.save_artifact('Котенцето и майка му', 'втори')
        self.assertNotEqual(a, b, 'вторият прогон не бива да презаписва първия')
        self.assertRegex(b.name, r'-v2\.md$')
        self.assertEqual(a.read_text(encoding='utf-8'), 'първи')
        self.assertEqual(b.read_text(encoding='utf-8'), 'втори')

    def test_empty_title_still_gets_untitled(self):
        p = L.save_artifact('', 'x')
        self.assertRegex(p.name, r'^\d{4}-\d{2}-\d{2}_untitled\.md$')


if __name__ == '__main__':
    unittest.main()
