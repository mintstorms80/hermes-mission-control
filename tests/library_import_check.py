"""Real JSON file -> real import HTTP route -> persisted library assertions.
No models or production database writes. Uses the existing isolated Handler.
"""
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
try:
    app = ReleaseTests.app
    app.board_init()
    fixture = Path(ReleaseTests.temp.name) / 'library.json'

    def post_file(payload):
        fixture.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        request = Request(ReleaseTests.base + '/api/import/prompts',
                          data=fixture.read_bytes(),
                          headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=10) as response:
            assert response.status == 200
            return json.load(response)

    def stored():
        with urlopen(ReleaseTests.base + '/api/prompts', timeout=10) as response:
            return json.load(response)

    original = {'name': 'existing', 'shots': [{'text': 'original sound and music'}]}
    result = post_file({'mode': 'merge', 'sets': [original]})
    assert result['ok'] and result['added'] == 1, result
    before = stored()
    invalid = {'name': 'oversized', 'shots': [{'text': 'x' * (app.MAX_SHOT_CHARS + 1)}]}
    for mode in ('merge', 'replace'):
        result = post_file({'mode': mode, 'sets': [
            {'name': 'must-not-be-partially-saved', 'shots': [{'text': 'valid first item'}]},
            invalid,
        ]})
        assert result['ok'] is False and 'limit' in result['error'], result
        assert stored() == before, 'Rejected import changed persisted data: ' + mode
        print(mode + ': oversized JSON rejected; existing data unchanged; no partial insert PASS')

    boundary = 'x' * app.MAX_SHOT_CHARS
    result = post_file({'mode': 'merge', 'sets': [{'name': 'boundary', 'shots': [{'text': boundary}]}]})
    assert result['ok'] and result['added'] == 1, result
    assert next(row for row in stored() if row['name'] == 'boundary')['shots'][0]['text'] == boundary
    print('merge: exact-limit JSON accepted and read back without truncation PASS')
finally:
    ReleaseTests.tearDownClass()
