# -*- coding: utf-8 -*-
"""studio/artifact_sync.py pins (MOD-006 CP-003).

artifact_sync copies stray per-profile artifacts into the canonical corpus.
Its promises: dry-run is the default and writes nothing, --apply only ever
ADDS, the canonical file always wins a name collision, and a second --apply
right after a successful one converges (copied=0). Exit codes: 0 ok, 2 copy
errors, 3 profiles root missing.

Hermetic: sync()/main() are called with explicit temp canon_root/profiles_root
(defaults would be the real corpus), and every assertion reads the temp tree.
"""
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio import artifact_sync  # noqa: E402

BODY = "line one\nline two\n"


class ArtifactSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_sync_"))
        self.canon = self.tmp / "content"
        self.profiles = self.tmp / "profiles"
        self.canon.mkdir()
        self.profiles.mkdir()
        src_dir = self.profiles / "agent-a" / "content" / "writer"
        src_dir.mkdir(parents=True)
        self.src = src_dir / "one.md"
        self.src.write_text(BODY, encoding="utf-8")
        self.dst = self.canon / "writer" / "one.md"

    def _sync(self, apply=False):
        return artifact_sync.sync(apply=apply, canon_root=self.canon,
                                  profiles_root=self.profiles)

    def test_dry_run_reports_without_writing(self):
        r = self._sync(apply=False)
        self.assertEqual(r["mode"], "dry-run")
        self.assertEqual((r["scanned"], r["candidates"], r["copied"]), (1, 1, 0))
        self.assertEqual(r["items"][0]["action"], "COPY")
        self.assertFalse(self.dst.exists(), "dry-run must not write")

    def test_apply_copies_and_leaves_the_source(self):
        r = self._sync(apply=True)
        self.assertEqual((r["copied"], r["errors"]), (1, 0))
        self.assertEqual(r["items"][0]["action"], "COPIED")
        self.assertTrue(self.dst.exists())
        self.assertEqual(self.dst.read_text(encoding="utf-8"), BODY)
        self.assertTrue(self.src.exists(), "sync must copy, never move")

    def test_second_apply_converges(self):
        self._sync(apply=True)
        r2 = self._sync(apply=True)
        self.assertEqual((r2["copied"], r2["candidates"]), (0, 0))
        self.assertEqual(r2["skipped_exists"], 1)
        self.assertTrue(r2["ok"])

    def test_existing_canonical_name_wins(self):
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("OLD canonical\n", encoding="utf-8")
        r = self._sync(apply=False)
        self.assertEqual(r["items"][0]["action"], "SKIP-EXISTS")
        r = self._sync(apply=True)
        self.assertEqual(r["copied"], 0)
        self.assertEqual(self.dst.read_text(encoding="utf-8"), "OLD canonical\n")

    def test_main_missing_profiles_root_exits_3(self):
        rc = artifact_sync.main(["--dry-run",
                                 "--canon-root", str(self.canon),
                                 "--profiles-root", str(self.tmp / "nope")])
        self.assertEqual(rc, 3)

    def test_main_apply_writes_report_and_exits_0(self):
        report = self.tmp / "report.json"
        rc = artifact_sync.main(["--apply",
                                 "--canon-root", str(self.canon),
                                 "--profiles-root", str(self.profiles),
                                 "--report", str(report)])
        self.assertEqual(rc, 0)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((data["mode"], data["copied"]), ("apply", 1))
        self.assertTrue(self.dst.exists())


if __name__ == "__main__":
    unittest.main()
