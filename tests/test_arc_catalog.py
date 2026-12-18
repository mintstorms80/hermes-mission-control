"""Arc catalog structural tests. Tests A1-A14 parity against fixture.
No model calls on this step."""
import json, os, re, unittest, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE = os.path.join('tests','fixtures','arcs.json')

class ArcCatalogTests(unittest.TestCase):
    def test_fixture_loads(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        self.assertIsInstance(arcs, dict)

    def test_arcs_a1_to_a14(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        for i in range(1, 15):
            self.assertIn(f'A{i}', arcs, f'Missing A{i}')

    def test_arc_fields_complete(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        for aid, a in arcs.items():
            self.assertIn('desc', a, f'{aid} missing desc')
            self.assertIn('goals', a, f'{aid} missing goals')
            self.assertIn('body', a, f'{aid} missing body')
            self.assertIsInstance(a['goals'], list)

    def test_goals_are_ints(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        for aid, a in arcs.items():
            for g in a['goals']:
                self.assertIsInstance(g, int, f'{aid} goal {g} not int')

    def test_no_duplicate_goals(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        for aid, a in arcs.items():
            self.assertEqual(len(a['goals']), len(set(a['goals'])), f'{aid} duplicate goals')

    def test_ids_sorted(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        ids = list(arcs.keys())
        # Check numeric order A1..A14
        expected = [f'A{i}' for i in range(1,15)]
        self.assertEqual(ids, expected)

    def test_body_is_emoji(self):
        with open(FIXTURE, encoding='utf-8') as f:
            arcs = json.load(f)
        for aid, a in arcs.items():
            self.assertIn(a['body'], ['🟢','🔴','🟡'], f'{aid} bad body: {a["body"]}')

    def test_fixture_matches_index_trn_arc_table(self):
        """index.html TRN_ARC_TABLE is the single source of truth for arcs.

        Guards against silent drift between the shipped table and the test
        fixture: the fixture must carry the exact desc/goals/body that ships.
        """
        with open('index.html', encoding='utf-8') as f:
            src = f.read()
        marker = 'const TRN_ARC_TABLE = '
        self.assertIn(marker, src, 'index.html lost TRN_ARC_TABLE')
        start = src.index(marker) + len(marker)
        end = src.index('};', start) + 1
        block = src[start:end]
        block = re.sub(r'([{,])' + chr(92) + 's*([A-Za-z_][A-Za-z_0-9]*)' + chr(92) + 's*:',
                       r'\1"\2":', block)
        # JS allows a trailing comma before }; JSON does not.
        block = re.sub(r',' + chr(92) + 's*}$', '}', block)
        table = json.loads(block)
        with open(FIXTURE, encoding='utf-8') as f:
            fixture = json.load(f)
        self.assertEqual(set(table), set(fixture), 'arc id sets differ')
        for key, entry in fixture.items():
            for field in ('desc', 'goals', 'body'):
                self.assertEqual(
                    table[key][field], entry[field],
                    f'{key}.{field} drifted from index.html TRN_ARC_TABLE',
                )

if __name__ == '__main__':
    unittest.main()
