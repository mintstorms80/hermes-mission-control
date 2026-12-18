# -*- coding: utf-8 -*-
"""Route-registry pins for the payload-v2 endpoints (MOD-006 CP-003).

Three endpoints landed with payload-v2: POST /api/board/due, GET
/api/studio/shots-diff, GET /api/search. The failure this pins: a handler
exists but nothing dispatches to it, or the route string drifted - the
endpoint is then a silent 404 in the UI while its unit tests stay green.

Pure source inspection: no server booted, no port bound, no DB touched.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = (ROOT / "server.py").read_text(encoding="utf-8", errors="replace")

GET_AT = SRC.index("    def do_GET(self):")
POST_AT = SRC.index("    def do_POST(self):")
assert GET_AT < POST_AT, "do_GET/do_POST dispatch order changed"


def _region(method):
    return SRC[GET_AT:POST_AT] if method == "GET" else SRC[POST_AT:]


def _dispatch_block(method, route):
    """The exact route line + the next 3 non-empty lines (the call), or None
    when the route line is not present exactly once in that region."""
    line = 'if u.path == "%s":' % route
    seg = _region(method)
    if seg.count(line) != 1:
        return None
    i = seg.index(line)
    tail = [ln for ln in seg[i:].splitlines()[1:] if ln.strip()][:3]
    return "\n".join(tail)


class RouteRegistryTests(unittest.TestCase):
    def test_due_route_dispatches_to_handler(self):
        block = _dispatch_block("POST", "/api/board/due")
        self.assertIsNotNone(block, "/api/board/due not registered once in do_POST")
        self.assertIn("board_set_due(", block)

    def test_shots_diff_route_dispatches_to_handler(self):
        block = _dispatch_block("GET", "/api/studio/shots-diff")
        self.assertIsNotNone(block,
                             "/api/studio/shots-diff not registered once in do_GET")
        self.assertIn("studio_shots_diff(", block)

    def test_search_route_dispatches_to_handler(self):
        block = _dispatch_block("GET", "/api/search")
        self.assertIsNotNone(block, "/api/search not registered once in do_GET")
        self.assertIn("search_all(", block)

    def test_handlers_defined_and_routes_registered_once(self):
        for name in ("board_set_due", "studio_shots_diff", "search_all",
                     "runs_orphans"):
            self.assertIn("def %s(" % name, SRC, "def %s missing" % name)
        for route in ("/api/board/due", "/api/studio/shots-diff", "/api/search"):
            self.assertEqual(SRC.count('if u.path == "%s":' % route), 1,
                             "%s must be registered exactly once" % route)


if __name__ == "__main__":
    unittest.main()
