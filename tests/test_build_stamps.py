# -*- coding: utf-8 -*-
"""Build-stamp pins (MOD-006 CP-003).

The dashboard shows one build string and the fleet compares it: server.py
carries HMC_BUILD, index.html carries UI_BUILD. Nothing pinned (a) that both
literals exist, (b) that they are well-formed stamps and (c) that they agree -
so a server rebuilt without the UI (or the reverse) shipped silently.

Read-only: parses two files' text. No server, no ports, no DBs.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.[A-Za-z0-9._-]+$")
HMC_RE = re.compile(r'^HMC_BUILD\s*=\s*"([^"]+)"', re.M)
UI_RE = re.compile(r"UI_BUILD\s*=\s*['\"]([^'\"]+)['\"]")


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8", errors="replace")


def _hmc():
    m = HMC_RE.search(_read("server.py"))
    return m.group(1) if m else None


def _ui():
    m = UI_RE.search(_read("index.html"))
    return m.group(1) if m else None


class BuildStampTests(unittest.TestCase):
    def test_server_hmc_build_wellformed(self):
        val = _hmc()
        self.assertIsNotNone(val, "HMC_BUILD literal not found in server.py")
        self.assertRegex(val, STAMP_RE)

    def test_ui_build_wellformed(self):
        val = _ui()
        self.assertIsNotNone(val, "UI_BUILD literal not found in index.html")
        self.assertRegex(val, STAMP_RE)

    def test_build_parity(self):
        a, b = _hmc(), _ui()
        self.assertIsNotNone(a, "HMC_BUILD not found in server.py")
        self.assertIsNotNone(b, "UI_BUILD not found in index.html")
        self.assertEqual(a, b, "HMC_BUILD != UI_BUILD - one side is stale")


if __name__ == "__main__":
    unittest.main()
