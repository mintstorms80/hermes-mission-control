#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Studio housekeeping: DB purge/archive + execution-log rotation.

Automated maintenance so `studio/runs.db` (and the growing panel of board.db)
stay small and fast without manual intervention. Two jobs:

  1. PURGE — archive + delete terminal runs that are dead weight:
       - status `abandoned` or `failed`
       - older than --days (default 14) by `created_at`
     Both are terminal: the loop already closed and no renderable output exists,
     so keeping them only bloats the live DB. Rows are MOVED, not dropped:
     each run + its iterations are copied verbatim into
     `studio/archive/runs_archive.db` (a single never-freed archive DB), then
     deleted from the live DB, then VACUUM'd so the file physically shrinks.

     It deliberately does NOT touch `passed`, `error`, `TIMEOUT`, and
     especially `running` — a row mid-run must never be moved under loop.py.

  1b. PRUNE board.db — removes `completed`/`failed` `studio_queue` older than
     --days. That is the one part of board.db that grows from runs; tasks /
     prompts / trends / chat are never deleted.

  2. ROTATE — execution logs (`studio/job_*.log`, stdout+stderr merged) that
     exceed --max-log-bytes (default 50 MiB). Oversized logs are renamed `.1`,
     the back-chain shifts one slot, oldest beyond --keep-backups is dropped.

Safe to run while the server is up (own connection, busy_timeout, idempotent),
safe to run repeatedly (already-archived runs are gone from the live DB, so
nothing matches twice). Stdlib only. Writes only to files next to this script.

Usage:
    python studio/housekeeping.py                         # purge 14d + rotate >50MB
    python studio/housekeeping.py --days 30 --max-log-bytes 104857600
    python studio/housekeeping.py --purge-only --dry-run
    python studio/housekeeping.py --rotate-only --dry-run
    python studio/housekeeping.py --with-artifacts           # + sync stray profile artifacts (opt-in)
"""

import argparse
import datetime as dt
import importlib.util
import json
import pathlib
import sqlite3

HERE = pathlib.Path(__file__).resolve().parent
PROJECT = HERE.parent
RUNS_DB = HERE / "runs.db"
BOARD_DB = PROJECT / "board.db"
ARCHIVE_DIR = HERE / "archive"

_PURGE_STATUSES = ("abandoned", "failed")   # terminal, no renderable output
_DEFAULT_DAYS = 14
_MAX_LOG_BYTES = 50 * 1024 * 1024           # 50 MiB
_MAX_BACKUPS = 5

_RUN_COLS = ["id", "topic", "domain", "writer_model", "critic_model", "threshold",
             "max_rounds", "status", "final_score", "rounds_used", "created_at",
             "finished_at", "artifact_path", "total_input_tokens", "total_output_tokens"]
_ITER_COLS = ["id", "run_id", "round", "score_total", "passed", "scores_json",
              "blocking_json", "critique_json", "draft_chars", "usage_json", "created_at"]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _iso(days: int) -> str:
    """ISO-8601 instant `days` ago. created_at is comparable ISO text (both
    offset-naive, seconds precision), so string comparison is safe."""
    return (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")


def _connect(db: pathlib.Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db), timeout=10.0)
    con.execute("PRAGMA busy_timeout=10000")
    return con


def _ensure_archive_schema(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS archived_runs (
        archived_at TEXT NOT NULL,
        id TEXT PRIMARY KEY, topic TEXT NOT NULL, domain TEXT NOT NULL,
        writer_model TEXT, critic_model TEXT, threshold REAL, max_rounds INTEGER,
        status TEXT, final_score REAL, rounds_used INTEGER,
        created_at TEXT NOT NULL, finished_at TEXT, artifact_path TEXT,
        total_input_tokens INTEGER DEFAULT 0, total_output_tokens INTEGER DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS archived_iterations (
        run_id TEXT NOT NULL, id INTEGER, round INTEGER NOT NULL, score_total REAL,
        passed INTEGER, scores_json TEXT, blocking_json TEXT, critique_json TEXT,
        draft_chars INTEGER, usage_json TEXT, created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, id))""")


# --------------------------------------------------------------------------
# Job 1 - purge abandoned / failed runs
# --------------------------------------------------------------------------

def purge_runs(days: int, dry_run: bool = False) -> dict:
    if not RUNS_DB.exists():
        return {"ok": True, "skipped": "no runs.db", "purged": 0, "archived": 0,
                "iterations": 0, "data_mb_freed": 0.0}
    cutoff = _iso(days)
    before = RUNS_DB.stat().st_size

    # Read candidates + their iterations.
    con = _connect(RUNS_DB)
    try:
        ph = ",".join("?" * len(_PURGE_STATUSES))
        candidates = con.execute(
            f"SELECT * FROM runs WHERE status IN ({ph}) AND created_at < ?",
            (*_PURGE_STATUSES, cutoff)).fetchall()
        iters_by_run = {}
        if candidates:
            ids = [r[0] for r in candidates]
            qm = ",".join("?" * len(ids))
            for row in con.execute(
                    f"SELECT * FROM iterations WHERE run_id IN ({qm}) ORDER BY run_id, round",
                    ids):
                iters_by_run.setdefault(row[1], []).append(row)
    finally:
        con.close()

    if not candidates:
        return {"ok": True, "dry_run": dry_run, "purged": 0, "archived": 0,
                "iterations": 0, "data_mb_freed": 0.0, "cutoff": cutoff}

    n_iter = sum(len(v) for v in iters_by_run.values())
    if dry_run:
        return {"ok": True, "dry_run": True, "purged": len(candidates),
                "archived": len(candidates), "iterations": n_iter,
                "data_mb_freed": round(before / 1048576, 2), "cutoff": cutoff}

    # 2) Move into archive DB (indexed by archived_at).
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    archive_path = ARCHIVE_DIR / "runs_archive.db"
    now = dt.datetime.now().isoformat(timespec="seconds")
    arch = _connect(archive_path)
    try:
        _ensure_archive_schema(arch)
        arch.executemany(
            f"INSERT OR REPLACE INTO archived_runs (archived_at,{','.join(_RUN_COLS)}) "
            f"VALUES (?,{','.join('?' * len(_RUN_COLS))})",
            [(now, *tuple(r)) for r in candidates])
        arch.executemany(
            f"INSERT OR REPLACE INTO archived_iterations ({','.join(_ITER_COLS)}) "
            f"VALUES ({','.join('?' * len(_ITER_COLS))})",
            [tuple(it) for its in iters_by_run.values() for it in its])
        arch.commit()
    finally:
        arch.close()

    # 3) Delete from live DB + VACUUM to reclaim space.
    live = _connect(RUNS_DB)
    try:
        ids = [r[0] for r in candidates]
        qm = ",".join("?" * len(ids))
        live.execute(f"DELETE FROM iterations WHERE run_id IN ({qm})", ids)
        live.execute(f"DELETE FROM runs WHERE id IN ({qm})", ids)
        live.commit()               # close the delete transaction first
        live.execute("VACUUM")      # VACUUM cannot run inside a transaction
    finally:
        live.close()

    after = RUNS_DB.stat().st_size
    return {"ok": True, "dry_run": False, "purged": len(candidates),
            "archived": len(candidates), "iterations": n_iter,
            "data_mb_freed": round((before - after) / 1048576, 2),
            "cutoff": cutoff, "archive": str(archive_path)}


# --------------------------------------------------------------------------
# Job 1b - prune terminal studio_queue rows (the growing part of board.db)
# --------------------------------------------------------------------------

def prune_board(days: int, dry_run: bool = False) -> dict:
    if not BOARD_DB.exists():
        return {"ok": True, "skipped": "no board.db", "pruned": 0, "data_mb_freed": 0.0}
    cutoff = _iso(days)
    before = BOARD_DB.stat().st_size
    con = sqlite3.connect(str(BOARD_DB), timeout=10.0)
    con.execute("PRAGMA busy_timeout=10000")
    try:
        found = con.execute(
            "SELECT COUNT(*) FROM studio_queue WHERE status IN ('completed','failed') "
            "AND created_at < ?", (cutoff,)).fetchone()[0]
        if dry_run or found == 0:
            freed = 0.0
        else:
            con.execute(
                "DELETE FROM studio_queue WHERE status IN ('completed','failed') "
                "AND created_at < ?", (cutoff,))
            con.commit()               # close the delete transaction first
            con.execute("VACUUM")      # cannot run inside a transaction
            freed = round((before - BOARD_DB.stat().st_size) / 1048576, 2)
        return {"ok": True, "dry_run": dry_run, "pruned": found,
                "data_mb_freed": freed, "cutoff": cutoff}
    finally:
        con.close()


# --------------------------------------------------------------------------
# Job 1c - archive + purge system_audit rows (board.db)
# --------------------------------------------------------------------------

def _audit_cutoff(days: int):
    """Two cutoffs, one per stored timestamp FORMAT.

    system_audit.timestamp is written by two producers: SQLite's
    `DEFAULT CURRENT_TIMESTAMP` -> "2026-09-07 19:52:27" (space separator) and
    Python `isoformat()` -> "2026-09-25T15:08:46.081844+00:00" (ISO "T"). A
    single ISO cutoff compared against the space form sorts ' ' (0x20) below
    'T' (0x54), so on the cutoff DAY it would silently sweep up to 24h of rows
    that are not actually older. Split the predicate on the format instead.
    """
    now = dt.datetime.now()
    return ((now - dt.timedelta(days=days)).isoformat(sep=" ", timespec="seconds"),
            (now - dt.timedelta(days=days)).isoformat(timespec="seconds"))


def _audit_older_than(cut_iso: str, cut_space: str) -> str:
    """WHERE fragment for the two timestamp formats (see _audit_cutoff)."""
    return ("((timestamp NOT LIKE '%T%' AND timestamp < ?) OR "
            "(timestamp LIKE '%T%' AND timestamp < ?))")


def archive_audit(days: int, dry_run: bool = False) -> dict:
    """Move `system_audit` rows older than `days` into `system_audit_archive`,
    then DELETE + VACUUM. Mirrors the runs.db archived_runs pattern - never
    invents data, only relocates it. The archive table is created from the
    live table's own shape (SELECT ... WHERE 0), so a schema change upstream
    cannot silently drop a column.

    Ordering matters: INSERT into the archive, DELETE from the live table,
    commit, and only THEN VACUUM - sqlite refuses to VACUUM inside a
    transaction, and a crash between the two commits must leave rows in
    BOTH tables rather than neither.
    """
    if not BOARD_DB.exists():
        return {"ok": True, "skipped": "no board.db", "archived": 0,
                "data_mb_freed": 0.0}
    cut_space, cut_iso = _audit_cutoff(days)
    where = _audit_older_than(cut_iso, cut_space)
    before = BOARD_DB.stat().st_size

    con = _connect(BOARD_DB)
    try:
        exists = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
            "AND name='system_audit'").fetchone()[0]
        if not exists:
            return {"ok": True, "skipped": "no system_audit table", "archived": 0,
                    "data_mb_freed": 0.0}
        cols = [r[1] for r in con.execute("PRAGMA table_info(system_audit)")]
        qm = ",".join("?" * len(cols))
        where = _audit_older_than(cut_iso, cut_space)
        rows = con.execute("SELECT %s FROM system_audit WHERE %s"
                           % (",".join(cols), where),
                           (cut_space, cut_iso)).fetchall()
        if dry_run:
            # BEFORE any DDL. A dry run must leave the file byte-identical, and
            # DDL inside sqlite is transactional but CREATE TABLE is easy to
            # place before the dry_run check by accident - keep the read first.
            return {"ok": True, "dry_run": True, "archived": len(rows),
                    "data_mb_freed": 0.0, "cutoff": cut_iso}
        if not rows:
            return {"ok": True, "dry_run": False, "archived": 0,
                    "data_mb_freed": 0.0, "cutoff": cut_iso}

        # Same shape as the live table, no rows. CREATE TABLE ... AS SELECT
        # copies column names/types only, so the id PK must be re-established
        # as a unique index for INSERT OR REPLACE to be idempotent.
        con.execute("CREATE TABLE IF NOT EXISTS system_audit_archive AS "
                    "SELECT * FROM system_audit WHERE 0")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_audit_archive_id "
                    "ON system_audit_archive(id)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_audit_archive_ts "
                    "ON system_audit_archive(timestamp)")

        con.executemany("INSERT OR REPLACE INTO system_audit_archive (%s) "
                        "VALUES (%s)" % (",".join(cols), qm), rows)
        con.execute("DELETE FROM system_audit WHERE " + where,
                    (cut_space, cut_iso))
        con.commit()                  # close the move transaction first
        con.execute("VACUUM")         # VACUUM cannot run inside a transaction
        freed = round((before - BOARD_DB.stat().st_size) / 1048576, 2)
        return {"ok": True, "dry_run": False, "archived": len(rows),
                "data_mb_freed": freed, "cutoff": cut_iso}
    finally:
        con.close()


# --------------------------------------------------------------------------
# Job 2 - rotate oversized execution logs
# --------------------------------------------------------------------------

def rotate_logs(log_dir: pathlib.Path = None, max_bytes: int = _MAX_LOG_BYTES,
                keep_backups: int = _MAX_BACKUPS, dry_run: bool = False) -> dict:
    log_dir = log_dir or HERE
    rotated = []
    for p in sorted(log_dir.glob("job_*.log")):
        size = p.stat().st_size
        if size <= max_bytes:
            continue
        for n in range(keep_backups - 1, 0, -1):
            src = log_dir / ("%s.%d" % (p.name, n))
            dst = log_dir / ("%s.%d" % (p.name, n + 1))
            if src.exists():
                if not dry_run:
                    src.replace(dst)
        target = log_dir / (p.name + ".1")
        if not dry_run:
            p.replace(target)
        rotated.append({"log": p.name, "size_mb": round(size / 1048576, 1),
                        "rotated_to": target.name})
    return {"ok": True, "dry_run": dry_run, "max_bytes": max_bytes,
            "rotated": rotated}


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def run_maintenance(days: int = _DEFAULT_DAYS, max_log_bytes: int = _MAX_LOG_BYTES,
                    dry_run: bool = False, do_logs: bool = True,
                    do_board: bool = True, do_artifacts: bool = False) -> dict:
    report = {"runs": purge_runs(days, dry_run)}
    if do_board:
        report["board"] = prune_board(days, dry_run)
        # 2026-09-27: system_audit grew to 5002 rows with no retention of any
        # kind - the runs purge deliberately never touched it. Same
        # HMC_HOUSEKEEPING_DAYS cutoff, same dry-run discipline.
        report["audit"] = archive_audit(days, dry_run)
    if do_logs:
        report["logs"] = rotate_logs(HERE, max_log_bytes, _MAX_BACKUPS, dry_run)
    if do_artifacts:
        # 2026-09-29 (MOD-002 CP-003): opt-in bridge to studio/artifact_sync.py.
        # Default OFF - server.py's call site keeps the pre-existing jobs
        # byte-for-byte; only `housekeeping.py --with-artifacts` (or an explicit
        # do_artifacts=True) runs the additive corpus sync.
        report["artifacts"] = _sync_artifacts(dry_run)
    report["summary"] = {
        "purged_runs": report["runs"].get("purged", 0),
        "archived_runs": report["runs"].get("archived", 0),
        "board_pruned": (report.get("board") or {}).get("pruned", 0),
        "audit_archived": (report.get("audit") or {}).get("archived", 0),
        "logs_rotated": len((report.get("logs") or {}).get("rotated", [])),
        "artifacts_copied": (report.get("artifacts") or {}).get("copied", 0),
    }
    return report


def _sync_artifacts(dry_run: bool = False) -> dict:
    """Opt-in job: additive sync of stray profile artifacts into the canonical
    corpus (studio/artifact_sync.py, MOD-002 CP-003). Never overwrites, never
    deletes; a dry-run caller gets a report-only pass too.
    """
    spec = importlib.util.spec_from_file_location(
        "artifact_sync", str(HERE / "artifact_sync.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.sync(apply=not dry_run)


def _parse_args(argv=None):
    ap = argparse.ArgumentParser(
        usage="%(prog)s [options]",
        description="Studio housekeeping: purge terminal runs + rotate execution logs.")
    ap.add_argument("--days", type=int, default=_DEFAULT_DAYS,
                    help="purge/rotate terminal rows older than N days (default %d)" % _DEFAULT_DAYS)
    ap.add_argument("--max-log-bytes", type=int, default=_MAX_LOG_BYTES,
                    help="rotate any job_*.log above this many bytes (default 50 MiB)")
    ap.add_argument("--keep-backups", type=int, default=_MAX_BACKUPS,
                    help="how many rotated backups to keep per log")
    ap.add_argument("--purge-only", action="store_true", help="skip log rotation")
    ap.add_argument("--rotate-only", action="store_true",
                    help="only rotate logs, skip DB purge")
    ap.add_argument("--no-board", action="store_true",
                    help="do not prune board.db studio_queue")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change without writing")
    ap.add_argument("--with-artifacts", action="store_true",
                    help="also sync stray profile artifacts into the canonical corpus (opt-in; default off)")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    do_logs = not args.purge_only
    do_board = not args.no_board
    do_artifacts = bool(args.with_artifacts)
    if args.rotate_only:
        do_logs, do_board = True, False
    report = run_maintenance(args.days, args.max_log_bytes, args.dry_run,
                             do_logs=do_logs, do_board=do_board,
                             do_artifacts=do_artifacts)
    import json
    print(json.dumps(report, ensure_ascii=False, indent=2))
    checks = [report["runs"], report.get("board") or {}, report.get("logs") or {}]
    if report.get("artifacts") is not None:
        checks.append(report["artifacts"])
    ok = all(r.get("ok", True) for r in checks if not r.get("skipped"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())