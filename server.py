#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hermes Mission Control - read-only backend for a LOCAL Hermes desktop install.

Design rules (non-negotiable):
  * Python standard library only. No pip, no npm.
  * Every Hermes database/file is opened READ-ONLY. This process never writes
    into HERMES_HOME. The only writable store is board.db, which lives next to
    this script.
  * Every data function is individually wrapped: one failing source degrades to
    {"error": ...} instead of taking the server down.
  * Binds to 127.0.0.1 only.
  * .env is never read.

Run:  python server.py
Then: http://127.0.0.1:51763
"""

import base64
import collections
import concurrent.futures
import csv
import errno
import io
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import pathlib
import datetime as dt
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

HOST = "127.0.0.1"
# index.html is re-read from disk on every request; server.py is loaded once at
# startup. So after an edit the browser shows new buttons that call routes the
# running process does not have, and the only symptom is a bare "not found".
# The UI compares this against its own constant and says so plainly instead.
# Bump it whenever a route is added or removed.
HMC_BUILD = "2026-09-29.studio-script-click"

# System/application version reported in the audit trail and the /api/system/audit
# payload. Each row in system_audit records the version that wrote it, so a rollback
# is distinguishable in the log from a forward upgrade.
SYSTEM_VERSION = "v2.3.0-detail-ui"

# 2026-09-21: вендорнатият ComfyUI пакет внася numpy, а OpenBLAS резервира буфер
# за всяка нишка. При заета памет това убива процеса БЕЗ traceback и без банер -
# вижда се само "OpenBLAS error: Memory allocation still failed after 10 retries"
# (проверено на живо). Сървърът само чете картинки, една нишка му стига, а
# стартът става детерминиран.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

# 2026-09-08: Fantastic H3 bridge — soft import, stdlib-only server stays intact
try:
    import importlib.util as _f_ilu, pathlib as _f_pl
    _f_spec = _f_ilu.spec_from_file_location("h3_fantastic_srv", str(_f_pl.Path(__file__).resolve().parent / "studio" / "h3_fantastic.py"))
    _f_mod = _f_ilu.module_from_spec(_f_spec)
    _f_spec.loader.exec_module(_f_mod)  # type: ignore
    _h3_export = _f_mod.export_to_fantastic
    _h3_import = _f_mod.import_from_fantastic
    _h3_scan = _f_mod.fantastic_scan
    _h3_validate = _f_mod.validate_payload
    _H3_MODES = tuple(getattr(_f_mod, "MODE_LIMITS", {}) or ())
    _H3_FANTASTIC_OK = True
except Exception as _f_e:
    _h3_export = _h3_import = _h3_scan = _h3_validate = None  # type: ignore
    _H3_MODES = ("T2VA", "I2VA", "FL2VA", "L2VA", "REF")
    _H3_FANTASTIC_OK = False
if not _H3_MODES:  # вендорът върна празен речник -> не оставяй маршрута без валидни режими
    _H3_MODES = ("T2VA", "I2VA", "FL2VA", "L2VA", "REF")

# Кога този процес е стартирал. Три от дефектите на 11.08 имаха един корен:
# състояние, което изглежда прясно, но не е - стар процес, стар server.pid,
# стар брояч. Машината винаги можеше да каже истината; никой не питаше.
# Сега таблото я показва, без да се пита.
START_TS = time.time()

PORT = int(os.environ.get("HMC_PORT", "8765"))  # 8765, не 51763: 51763 е в Windows reserved dynamic range (WinError 10013); start.bat задава HMC_PORT=8765 от 03.09
HERE = pathlib.Path(__file__).resolve().parent
BOARD_DB = HERE / "board.db"
STUDIO_DB = HERE / "studio" / "runs.db"
SSE_INTERVAL = 5.0

# Floor for a handoff that may be published/sent outward: docs/protocol/INTER_AGENT_COMMUNICATION.md:57
PUBLISH_GATE = 4.2


def _publish_gate_ok(score_raw):
    """True only when `score_raw` is a real number >= PUBLISH_GATE (the floor
    is defined once, above). Missing/NULL/non-numeric counts as a DRAFT, not
    approved content: it is never published and never leaves the gateway."""
    try:
        return float(score_raw) >= PUBLISH_GATE
    except (TypeError, ValueError):
        return False



# --------------------------------------------------------------------------
# MOD-004 CP-002 (2026-10-20): single source of truth for the UI thresholds.
# The score gate lives in studio/rubrics.json (domains.video.threshold); the
# publish floor is a DIFFERENT gate (server.py PUBLISH_GATE). They used to be
# one hardcoded 4.2 in index.html, which made the publish line look like the
# score gate. Now both are served from here, each labelled with its source.
# --------------------------------------------------------------------------
def studio_config_read():
    """Threshold + provenance for the dashboard. Never raises: a missing or
    malformed rubrics.json degrades to the built-in fallback and says so."""
    out = {
        "ok": True,
        "score_threshold": None,
        "publish_threshold": PUBLISH_GATE,
        "sources": {},
        "errors": [],
    }
    rubrics = HERE / "studio" / "rubrics.json"
    try:
        data = json.loads(rubrics.read_text(encoding="utf-8"))
        thr = ((data.get("domains") or {}).get("video") or {}).get("threshold")
        if isinstance(thr, (int, float)) and not isinstance(thr, bool):
            out["score_threshold"] = float(thr)
            out["sources"]["score_threshold"] = "studio/rubrics.json:domains.video.threshold"
        else:
            out["errors"].append("rubrics.json: domains.video.threshold is not a number")
    except (OSError, ValueError) as exc:
        out["errors"].append("rubrics.json unreadable: %s" % (exc,))
    if out["score_threshold"] is None:
        # Fallback keeps the UI usable, but the payload says where it came
        # from so the UI can show that the canonical file was not readable.
        out["score_threshold"] = 2.8
        out["sources"]["score_threshold"] = "fallback (rubrics.json unreadable)"
    out["sources"]["publish_threshold"] = "server.py:PUBLISH_GATE"
    return out
# --------------------------------------------------------------------------
# Housekeeping (automated DB purge/archive + execution-log rotation).
# A dedicated daemon thread runs the pure-stdlib studio/housekeeping.py module
# once at startup and then on an interval. Default: purge abandoned/failed runs
# older than 14 days, prune terminal studio_queue rows, rotate job_*.log above
# 50 MiB. Kill-switch via HMC_HOUSEKEEPING=0. All env-tunable integers.
HOUSEKEEP_INTERVAL_S = int(os.environ.get("HMC_HOUSEKEEPING_INTERVAL", "86400"))
HOUSEKEEP_DAYS = int(os.environ.get("HMC_HOUSEKEEPING_DAYS", "14"))
HOUSEKEEP_MAX_LOG = int(os.environ.get("HMC_HOUSEKEEPING_MAX_LOG",
                                        str(50 * 1024 * 1024)))
_HK_SPEC = None  # importlib cache
_HK_MOD = None   # loaded module cache

# Hermes agents write long-form output here (created on demand by the prompt-pack)
CONTENT_DIRNAME = "content"

# Roles reflect the actual pipeline: Director briefs, Writer drafts, Critic scores
# from a different model family, Renderer produces the video.
AGENT_ORDER = ["director", "writer", "critic", "renderer"]


def detect_hermes_home() -> pathlib.Path:
    """Resolve HERMES_HOME across Windows / macOS / Linux installs."""
    env = os.environ.get("HERMES_HOME")
    candidates = []
    if env:
        candidates.append(pathlib.Path(env))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(pathlib.Path(local) / "hermes")
    candidates.append(pathlib.Path.home() / ".hermes")
    candidates.append(pathlib.Path.home() / "AppData" / "Local" / "hermes")
    for c in candidates:
        try:
            if (c / "state.db").exists() or (c / "gateway_state.json").exists():
                return c.resolve()
        except OSError:
            continue
    return candidates[0].resolve() if candidates else pathlib.Path(".").resolve()


HERMES_HOME = detect_hermes_home()


def _load_local_env():
    """Load HERMES_HOME/.env into the process env so router/provider API keys
    (OPENROUTER_API_KEY and friends) are available to this read-only server even
    when it was launched without a shell that sources the file (run-hidden.vbs /
    start.bat don't). stdlib-only: simple lenient parser, no python-dotenv.

    Real environment variables win (never overwrite one the launcher set). Keys
    already present in os.environ are left untouched; values are parsed with
    optional `export ` prefix, surrounding quotes, and CRLF tolerated.
    """
    env_file = HERMES_HOME / ".env"
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key in os.environ:  # real environment wins
            continue
        os.environ[key] = val


_load_local_env()


def hpath(*parts) -> pathlib.Path:
    return HERMES_HOME.joinpath(*parts)


# --------------------------------------------------------------------------
# Safe read-only SQLite access
# --------------------------------------------------------------------------
#
# Hermes runs its databases in WAL mode. A pure mode=ro connection can fail if
# SQLite needs to recover a hot WAL. Strategy: try mode=ro first (zero copy,
# zero risk); on failure, fall back to an mtime-cached snapshot copy in temp.
# Either way the live file is never opened for writing.

_snap_dir = pathlib.Path(tempfile.gettempdir()) / "hermes_mc_snapshots"
_snap_meta = {}
_snap_lock = threading.Lock()


def _snapshot(src: pathlib.Path) -> pathlib.Path:
    """Copy db (+ -wal/-shm) to temp, refreshed only when mtime changes."""
    _snap_dir.mkdir(parents=True, exist_ok=True)
    key = str(src)
    mtime = src.stat().st_mtime
    with _snap_lock:
        prev = _snap_meta.get(key)
        dst = _snap_dir / (re.sub(r"[^A-Za-z0-9_.-]", "_", src.name) + ".snap")
        if prev and prev[0] == mtime and dst.exists():
            return dst
        for suffix in ("", "-wal", "-shm"):
            s = pathlib.Path(str(src) + suffix)
            d = pathlib.Path(str(dst) + suffix)
            if s.exists():
                try:
                    shutil.copy2(s, d)
                except OSError:
                    pass
            elif d.exists():
                try:
                    d.unlink()
                except OSError:
                    pass
        _snap_meta[key] = (mtime, dst)
        return dst


def ro_query(db_path, sql, params=()):
    """Execute a read-only query. Returns list[sqlite3.Row]."""
    src = pathlib.Path(db_path)
    if not src.exists():
        raise FileNotFoundError(str(src))

    # Attempt 1: direct read-only URI connection.
    try:
        uri = src.as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA query_only=1")
            return list(con.execute(sql, params))
        finally:
            con.close()
    except sqlite3.Error:
        pass

    # Attempt 2: snapshot copy (live file still untouched).
    snap = _snapshot(src)
    con = sqlite3.connect(str(snap), timeout=5.0)
    try:
        con.row_factory = sqlite3.Row
        return list(con.execute(sql, params))
    finally:
        con.close()


def rows_to_dicts(rows):
    return [dict(r) for r in rows]


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return json.load(fh)
    except Exception:
        return default


def safe(fn, *a, **kw):
    """Run a data function; never let it kill the snapshot."""
    try:
        return fn(*a, **kw)
    except Exception as exc:  # noqa: BLE001 - deliberate catch-all
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


# --------------------------------------------------------------------------
# Data sources
# --------------------------------------------------------------------------

def overview_detail_data():
    now = time.time()
    uptime_s = int(now - START_TS)
    try:
        tasks_pending = ro_query(BOARD_DB, "SELECT COUNT(*) FROM tasks WHERE status='pending'")[0][0]
        tasks_done = ro_query(BOARD_DB, "SELECT COUNT(*) FROM tasks WHERE status='done'")[0][0]
        queue_pending = ro_query(BOARD_DB, "SELECT COUNT(*) FROM studio_queue WHERE status='pending'")[0][0]
        queue_running = ro_query(BOARD_DB, "SELECT COUNT(*) FROM studio_queue WHERE status='running'")[0][0]
    except Exception:
        tasks_pending = tasks_done = queue_pending = queue_running = None
    try:
        runs_24 = ro_query(STUDIO_DB, "SELECT COUNT(*), AVG(final_score), AVG(total_input_tokens) FROM runs WHERE created_at >= datetime('now','-1 day')")[0]
        runs_today, avg_score_24, avg_tokens_24 = runs_24
    except Exception:
        runs_today = avg_score_24 = avg_tokens_24 = None
    return {
        "build": HMC_BUILD, "system_version": SYSTEM_VERSION,
        "uptime_s": uptime_s, "hermes_home": str(HERMES_HOME),
        "tasks": {"pending": tasks_pending, "done": tasks_done},
        "queue": {"pending": queue_pending, "running": queue_running},
        "runs_24h": {"count": runs_today, "avg_score": avg_score_24, "avg_tokens": avg_tokens_24},
    }

def gateway_data():
    """Gateway liveness. Reconciles gateway_state.json against the heartbeat,
    because gateway_state.json goes stale after an ungraceful stop."""
    state = read_json(hpath("gateway_state.json"), {}) or {}
    life = read_json(hpath("state", "gateway.lifecycle.json"), {}) or {}
    beat = read_json(hpath("state", "gateway.heartbeat"), {}) or {}
    lock = read_json(hpath("gateway.lock"), {}) or {}

    now = time.time()
    start_time = beat.get("start_time")
    beat_age = None
    if beat.get("updated_at"):
        try:
            t = dt.datetime.fromisoformat(str(beat["updated_at"]).replace("Z", "+00:00"))
            beat_age = now - t.timestamp()
        except ValueError:
            beat_age = None

    phase = life.get("phase")
    # A heartbeat younger than 90s is the strongest evidence of a live gateway.
    if beat_age is not None and beat_age < 90:
        live = "running"
    elif phase in ("exited", "stopped"):
        live = "stopped"
    elif state.get("gateway_state") == "running":
        # Nothing fresh corroborates "running" - heartbeat is old/missing and
        # lifecycle never recorded an exit either. Reporting the disk-cached
        # value here is exactly the fake green light renderOverview()'s own
        # comment says this function exists to avoid (2026-08-22 audit).
        # 2026-09-04: renamed `stale` -> `down`. The previous label confused
        # operators: "stale" sounded like a transient state the gateway would
        # recover from, but the heartbeat-evidence test has already failed by
        # the time we get here, so the gateway is for all practical purposes
        # unreachable. index.html surfaces this as
        # "OpenRouter active (OmniRoute down)" so the operator knows the
        # dashboard is still serving live data via the OpenRouter path.
        live = "down"
    else:
        live = state.get("gateway_state") or "unknown"

    uptime = None
    if live == "running" and start_time:
        uptime = max(0.0, now - float(start_time))
    elif start_time and life.get("exited_at"):
        try:
            ex = dt.datetime.fromisoformat(str(life["exited_at"]).replace("Z", "+00:00"))
            uptime = max(0.0, ex.timestamp() - float(start_time))
        except ValueError:
            uptime = None

    starts = []
    try:
        with open(hpath("gateway-starts.log"), "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        starts.append(float(line))
                    except ValueError:
                        pass
    except OSError:
        pass

    def _num(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return float(fh.read().strip())
        except (OSError, ValueError):
            return None

    platforms = state.get("platforms") or {}
    directory = read_json(hpath("channel_directory.json"), {}) or {}

    return {
        "state": live,
        "reported_state": state.get("gateway_state"),
        "phase": phase,
        "exit_reason": life.get("exit_reason") or state.get("exit_reason"),
        "pid": lock.get("pid") or state.get("pid"),
        "hermes_home": str(HERMES_HOME),
        "active_agents": state.get("active_agents", 0),
        "platforms": platforms,
        "platform_count": len(platforms),
        "channel_platforms": directory.get("platforms") or {},
        "start_time": start_time,
        "uptime_seconds": uptime,
        "heartbeat_age_seconds": beat_age,
        "updated_at": state.get("updated_at"),
        "restarts": len(starts),
        "starts": starts[-10:],
        "ticker_heartbeat": _num(hpath("cron", "ticker_heartbeat")),
        "ticker_last_success": _num(hpath("cron", "ticker_last_success")),
    }


def host_health():
    """CPU / RAM / disk via stdlib only (ctypes on Windows, /proc on Linux)."""
    out = {
        "cpu_pct": None, "mem_pct": None, "mem_used_mb": None, "mem_total_mb": None,
        "disk_pct": None, "disk_used_gb": None, "disk_total_gb": None,
        "platform": sys.platform, "cpu_count": os.cpu_count(),
    }

    if sys.platform.startswith("win"):
        import ctypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", ctypes.c_uint32),
                        ("dwHighDateTime", ctypes.c_uint32)]

        def _ft(f):
            return (f.dwHighDateTime << 32) | f.dwLowDateTime

        def _sample():
            idle, kern, user = FILETIME(), FILETIME(), FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
            if not ok:
                return None
            return _ft(idle), _ft(kern), _ft(user)

        a = _sample()
        if a:
            time.sleep(0.12)
            b = _sample()
            if b:
                idle_d = b[0] - a[0]
                # kernel time already includes idle time
                total_d = (b[1] - a[1]) + (b[2] - a[2])
                if total_d > 0:
                    out["cpu_pct"] = round(max(0.0, min(100.0, (1 - idle_d / total_d) * 100)), 1)

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                        ("ullAvailExtendedVirtual", ctypes.c_uint64)]

        ms = MEMORYSTATUSEX()
        ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            total = ms.ullTotalPhys
            avail = ms.ullAvailPhys
            out["mem_total_mb"] = round(total / 1048576)
            out["mem_used_mb"] = round((total - avail) / 1048576)
            out["mem_pct"] = round((total - avail) / total * 100, 1) if total else None
    else:
        try:
            def _cpu():
                with open("/proc/stat", "r") as fh:
                    parts = [float(x) for x in fh.readline().split()[1:]]
                return sum(parts), parts[3]
            t1, i1 = _cpu()
            time.sleep(0.12)
            t2, i2 = _cpu()
            if t2 > t1:
                out["cpu_pct"] = round(max(0.0, min(100.0, (1 - (i2 - i1) / (t2 - t1)) * 100)), 1)
        except (OSError, IndexError):
            pass
        try:
            info = {}
            with open("/proc/meminfo", "r") as fh:
                for line in fh:
                    k, _, v = line.partition(":")
                    info[k.strip()] = float(v.split()[0]) * 1024
            total = info.get("MemTotal", 0)
            avail = info.get("MemAvailable", 0)
            if total:
                out["mem_total_mb"] = round(total / 1048576)
                out["mem_used_mb"] = round((total - avail) / 1048576)
                out["mem_pct"] = round((total - avail) / total * 100, 1)
        except (OSError, IndexError, ValueError):
            pass

    try:
        du = shutil.disk_usage(str(HERMES_HOME.anchor or HERMES_HOME))
        out["disk_total_gb"] = round(du.total / 1073741824, 1)
        out["disk_used_gb"] = round(du.used / 1073741824, 1)
        out["disk_pct"] = round(du.used / du.total * 100, 1) if du.total else None
    except OSError:
        pass

    dbs = []
    total_bytes = 0
    for name in ("state.db", "kanban.db", "projects.db", "verification_evidence.db",
                 os.path.join("cron", "executions.db")):
        p = hpath(name)
        if p.exists():
            size = p.stat().st_size
            total_bytes += size
            dbs.append({"name": os.path.basename(name), "size_mb": round(size / 1048576, 2)})
    out["db_size_mb"] = round(total_bytes / 1048576, 2)
    out["dbs"] = sorted(dbs, key=lambda d: -d["size_mb"])
    return out


def sessions_data():
    """Sessions, tokens and cost straight from state.db. Timestamps are Unix floats."""
    db = hpath("state.db")
    totals = rows_to_dicts(ro_query(db, """
        SELECT COUNT(*) AS count,
               COALESCE(SUM(message_count),0)      AS messages,
               COALESCE(SUM(tool_call_count),0)    AS tool_calls,
               COALESCE(SUM(input_tokens),0)       AS input_tokens,
               COALESCE(SUM(output_tokens),0)      AS output_tokens,
               COALESCE(SUM(cache_read_tokens),0)  AS cache_read_tokens,
               COALESCE(SUM(cache_write_tokens),0) AS cache_write_tokens,
               COALESCE(SUM(estimated_cost_usd),0) AS cost_usd,
               COALESCE(SUM(api_call_count),0)     AS api_calls
        FROM sessions"""))[0]

    by_source = rows_to_dicts(ro_query(db, """
        SELECT source,
               COUNT(*) AS sessions,
               COALESCE(SUM(message_count),0) AS messages,
               COALESCE(SUM(input_tokens),0)  AS input_tokens,
               COALESCE(SUM(output_tokens),0) AS output_tokens
        FROM sessions GROUP BY source ORDER BY sessions DESC"""))

    recent = rows_to_dicts(ro_query(db, """
        SELECT id, source, title, display_name, model, cwd, git_branch,
               started_at, last_activity_at, ended_at, end_reason,
               message_count, tool_call_count,
               input_tokens, output_tokens, cache_read_tokens,
               estimated_cost_usd, archived, pinned
        FROM sessions ORDER BY last_activity_at DESC, started_at DESC LIMIT 25"""))

    now = time.time()
    active = sum(1 for r in recent
                 if r.get("last_activity_at") and now - r["last_activity_at"] < 600)

    return {
        "count": totals["count"],
        "active_recent": active,
        "totals": totals,
        "by_source": by_source,
        "recent": recent,
    }


def models_data():
    """Per-model usage - the honest replacement for the tutorial's agent table."""
    rows = rows_to_dicts(ro_query(hpath("state.db"), """
        SELECT model,
               COUNT(*)                            AS entries,
               COALESCE(SUM(api_call_count),0)     AS api_calls,
               COALESCE(SUM(input_tokens),0)       AS input_tokens,
               COALESCE(SUM(output_tokens),0)      AS output_tokens,
               COALESCE(SUM(cache_read_tokens),0)  AS cache_read_tokens,
               COALESCE(SUM(estimated_cost_usd),0) AS cost_usd,
               MAX(last_seen)                      AS last_seen,
               MIN(first_seen)                     AS first_seen,
               MAX(billing_provider)               AS provider
        FROM session_model_usage
        GROUP BY model ORDER BY input_tokens DESC"""))
    total_in = sum(r["input_tokens"] for r in rows) or 1
    for r in rows:
        r["share_pct"] = round(r["input_tokens"] / total_in * 100, 1)
    return rows


def activity_data():
    """Recent tool/assistant activity - the event stream Hermes already records."""
    rows = rows_to_dicts(ro_query(hpath("state.db"), """
        SELECT m.id, m.session_id, m.role, m.tool_name, m.timestamp,
               m.finish_reason, m.token_count,
               s.source, s.model, s.cwd,
               substr(replace(replace(COALESCE(m.content,''), char(10), ' '),
                              char(13), ' '), 1, 180) AS preview
        FROM messages m LEFT JOIN sessions s ON s.id = m.session_id
        WHERE m.role IN ('assistant','tool','user')
        ORDER BY m.timestamp DESC, m.id DESC LIMIT 60"""))
    for r in rows:
        fr = (r.get("finish_reason") or "").lower()
        r["status"] = "failed" if fr in ("error", "failed") else "completed"
    return rows


def tools_data():
    return rows_to_dicts(ro_query(hpath("state.db"), """
        SELECT tool_name AS name, COUNT(*) AS count
        FROM messages WHERE tool_name IS NOT NULL AND tool_name <> ''
        GROUP BY tool_name ORDER BY count DESC LIMIT 20"""))


def event_counts():
    """Ground truth from the messages table.

    Note: sessions.message_count is Hermes' own counter and excludes tool
    messages, so it is always lower than COUNT(*) on messages. Both are
    surfaced separately rather than silently reconciled.
    """
    rows = rows_to_dicts(ro_query(hpath("state.db"),
        "SELECT role, COUNT(*) AS n FROM messages GROUP BY role"))
    by_role = {r["role"]: r["n"] for r in rows}
    return {
        "total": sum(by_role.values()),
        "by_role": by_role,
        "assistant": by_role.get("assistant", 0),
        "tool": by_role.get("tool", 0),
        "user": by_role.get("user", 0),
    }


def activity_by_day():
    """Last 7 days of message volume, zero-filled so the sparkline never gaps."""
    rows = rows_to_dicts(ro_query(hpath("state.db"), """
        SELECT date(timestamp,'unixepoch','localtime') AS day,
               COUNT(*) AS total,
               SUM(CASE WHEN tool_name IS NOT NULL THEN 1 ELSE 0 END) AS tools,
               SUM(CASE WHEN role='user' THEN 1 ELSE 0 END) AS prompts
        FROM messages
        WHERE timestamp >= strftime('%s','now','-7 days')
        GROUP BY day ORDER BY day"""))
    index = {r["day"]: r for r in rows}
    today = dt.date.today()
    out = []
    for i in range(6, -1, -1):
        d = (today - dt.timedelta(days=i)).isoformat()
        r = index.get(d) or {}
        out.append({"day": d,
                    "total": r.get("total") or 0,
                    "tools": r.get("tools") or 0,
                    "prompts": r.get("prompts") or 0})
    return out


def activity_heatmap(days=30):
    """Ден×час матрица на съобщенията (zero-filled) за последните N дни.
    Всяка клетка е брой съобщения в този час на този ден."""
    rows = rows_to_dicts(ro_query(hpath("state.db"), """
        SELECT date(timestamp,'unixepoch','localtime') AS day,
               strftime('%H',timestamp,'unixepoch','localtime') AS hour,
               COUNT(*) AS n
        FROM messages
        WHERE timestamp >= strftime('%s','now',?)
        GROUP BY day, hour""", ("-%d days" % int(days),)))
    index = {(r["day"], r["hour"]): r["n"] for r in rows}
    today = dt.date.today()
    out = []
    for i in range(days - 1, -1, -1):
        d = (today - dt.timedelta(days=i)).isoformat()
        day_row = {"day": d, "total": 0, "hours": []}
        for h in range(24):
            n = int(index.get((d, "%02d" % h)) or 0)
            day_row["hours"].append(n)
            day_row["total"] += n
        out.append(day_row)
    return out


def kanban_data():
    """Hermes' own task board - READ ONLY. Personal tasks live in board.db."""
    db = hpath("kanban.db")
    if not db.exists():
        return {"available": False, "total": 0, "by_status": {}, "tasks": []}
    tasks = rows_to_dicts(ro_query(db, """
        SELECT id, title, assignee, status, priority, created_at, completed_at,
               project_id, session_id, consecutive_failures
        FROM tasks ORDER BY created_at DESC LIMIT 50"""))
    counts = rows_to_dicts(ro_query(db,
        "SELECT status, COUNT(*) AS n FROM tasks GROUP BY status"))
    return {
        "available": True,
        "total": sum(c["n"] for c in counts),
        "by_status": {c["status"]: c["n"] for c in counts},
        "tasks": tasks,
    }


AGENT_NAMES = ["orchestrator", "scout", "scribe", "reach", "dev"]


def agents_data():
    """Per-agent health от HERMES kanban.db + content/<agent>/*.md.

    Класификация (честна — 'dormant' е default за агент без сигнал):
      active  = задача in_progress ИЛИ активност < 1 ден
      idle    = активност 1–7 дни
      dormant = активност > 7 дни или никаква
    """
    now = time.time()
    kb = hpath("kanban.db")
    kan = {}
    if kb.exists():
        for r in rows_to_dicts(ro_query(kb, """
                SELECT assignee, status, consecutive_failures, created_at, completed_at
                FROM tasks WHERE assignee IS NOT NULL AND assignee != ''""")):
            a = r["assignee"]
            d = kan.setdefault(a, {"total": 0, "done": 0, "in_progress": 0,
                                   "todo": 0, "failures": 0, "last_iso": None})
            d["total"] += 1
            st = r.get("status") or "todo"
            d["done"] += 1 if st == "done" else 0
            d["in_progress"] += 1 if st == "in_progress" else 0
            d["todo"] += 1 if st not in ("done", "in_progress") else 0
            d["failures"] += int(r.get("consecutive_failures") or 0)
            for iso in (r.get("completed_at"), r.get("created_at")):
                if iso and (d["last_iso"] is None or iso > d["last_iso"]):
                    d["last_iso"] = iso

    def _ts(iso):
        try:
            return dt.datetime.fromisoformat(iso).timestamp()
        except (ValueError, TypeError):
            return 0

    out = []
    for name in AGENT_NAMES:
        k = kan.get(name, {})
        docs, last_doc_ts = 0, 0
        cdir = hpath("content", name)
        if cdir.is_dir():
            mds = list(cdir.glob("*.md"))
            docs = len(mds)
            if mds:
                last_doc_ts = max(p.stat().st_mtime for p in mds)
        last_ts = max(_ts(k.get("last_iso")), last_doc_ts)
        age = (now - last_ts) if last_ts else None
        if k.get("in_progress") or (age is not None and age < 86400):
            state = "active"
        elif age is not None and age < 7 * 86400:
            state = "idle"
        else:
            state = "dormant"
        out.append({"name": name, "state": state,
                    "total_tasks": k.get("total", 0),
                    "done": k.get("done", 0),
                    "in_progress": k.get("in_progress", 0),
                    "todo": k.get("todo", 0),
                    "consecutive_failures": k.get("failures", 0),
                    "docs": docs,
                    "last_active_at": k.get("last_iso")})
    return out


def projects_data():
    db = hpath("projects.db")
    if not db.exists():
        return {"projects": [], "repos": []}
    return {
        "projects": rows_to_dicts(ro_query(db, """
            SELECT id, slug, name, description, icon, color, primary_path,
                   created_at, archived
            FROM projects ORDER BY created_at DESC""")),
        "repos": rows_to_dicts(ro_query(db,
            "SELECT root, label, last_seen FROM discovered_repos ORDER BY last_seen DESC")),
    }


def _local_naive(iso):
    """'2026-09-27T14:55:39.308467+03:00' -> '2026-09-27 14:55:39' (local
    wall clock, naive). Returns None when the scheduler supplied no parseable
    value - the UI must say "не е изчислимо", never invent a time."""
    if not iso or not isinstance(iso, str):
        return None
    try:
        dt_obj = dt.datetime.fromisoformat(iso)
    except ValueError:
        return None
    if dt_obj.tzinfo is not None:
        dt_obj = dt_obj.astimezone().replace(tzinfo=None)
    return dt_obj.strftime("%Y-%m-%d %H:%M:%S")


def crons_data():
    """Hermes' native scheduler. Windows has no /etc/crontab - this is the real source."""
    jobs = []
    for name in ("jobs.json", "cron.json", "schedule.json"):
        data = read_json(hpath("cron", name))
        if isinstance(data, list):
            jobs = data
            break
        if isinstance(data, dict) and isinstance(data.get("jobs"), list):
            jobs = data["jobs"]
            break

    normalized = []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        normalized.append({
            "id": j.get("id") or j.get("name"),
            "name": j.get("name") or j.get("id") or "job",
            "schedule": j.get("schedule") or j.get("cron") or j.get("expression") or "",
            "detail": j.get("description") or j.get("detail") or "",
            "command": j.get("command") or j.get("prompt") or "",
            "enabled": j.get("enabled", True),
            "category": "hermes",
            # C4: next_run comes from the scheduler's own next_run_at (ISO
            # with offset). Converted to the local naive format the rest of
            # the payload uses. Never guessed: absent/unparseable => null.
            "next_run": _local_naive(j.get("next_run_at")),
        })

    executions = []
    exdb = hpath("cron", "executions.db")
    if exdb.exists():
        try:
            executions = rows_to_dicts(ro_query(exdb, """
                SELECT id, job_id, source, status, claimed_at, started_at,
                       finished_at, error
                FROM executions
                ORDER BY COALESCE(started_at, claimed_at) DESC LIMIT 30"""))
        except Exception:
            executions = []

    return {"jobs": normalized, "count": len(normalized), "executions": executions}


def cron_toggle(job_id, enabled):
    """Flip `enabled` on one Hermes cron job, in the SAME file crons_data()
    read. The real Hermes scheduler reads this file, so: backup before the
    first write, parse -> mutate one field -> atomic replace, and refuse
    (never write) when the file is missing, invalid JSON, or the id is
    unknown. No job is ever added, removed or reordered."""
    job_id = str(job_id or "").strip()
    if not job_id:
        return {"ok": False, "error": "missing id"}
    enabled = bool(enabled)
    for name in ("jobs.json", "cron.json", "schedule.json"):
        path = hpath("cron", name)
        if not path.exists():
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {"ok": False, "error": "cron file unreadable: %s" % name}
        jobs = data.get("jobs") if isinstance(data, dict) else data
        if not isinstance(jobs, list):
            continue
        for j in jobs:
            if not isinstance(j, dict):
                continue
            if j.get("id") == job_id or j.get("name") == job_id:
                j["enabled"] = enabled
                if isinstance(data, dict):
                    data["updated_at"] = dt.datetime.now().astimezone().isoformat()
                bak = path.with_name("%s.bak-%d" % (path.name, int(time.time())))
                if not bak.exists():
                    bak.write_bytes(path.read_bytes())
                tmp = path.with_name("%s.tmp-%d" % (path.name, int(time.time())))
                with open(tmp, "w", encoding="utf-8", newline="") as fh:
                    json.dump(data, fh, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
                return {"ok": True, "enabled": enabled}
        return {"ok": False, "error": "job not found: %s" % job_id}
    return {"ok": False, "error": "no cron file found"}


def skills_data():
    d = hpath("skills")
    names = []
    try:
        names = sorted(p.name for p in d.iterdir() if not p.name.startswith("."))
    except OSError:
        pass
    return {"count": len(names), "names": names}


def memories_data():
    """USER.md is a section-separated (U+00A7) memory file."""
    p = hpath("memories", "USER.md")
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"count": 0, "items": []}
    items = [s.strip() for s in text.split("§") if s.strip()]
    return {"count": len(items), "items": items[:40]}


def content_data():
    """Long-form agent documents on disk (see prompt-pack storage protocol)."""
    root = hpath(CONTENT_DIRNAME)
    docs = []
    if root.is_dir():
        for agent_dir in sorted(root.iterdir()):
            if not agent_dir.is_dir():
                continue
            for f in agent_dir.glob("*.md"):
                try:
                    with open(f, "r", encoding="utf-8", errors="replace") as fh:
                        first = fh.readline().strip().lstrip("#").strip()
                    st = f.stat()
                    docs.append({
                        "agent": agent_dir.name,
                        "filename": f.name,
                        "title": first or f.stem,
                        "modified_at": dt.datetime.fromtimestamp(
                            st.st_mtime).isoformat(timespec="seconds"),
                        "size": st.st_size,
                    })
                except OSError:
                    continue
    docs.sort(key=lambda d: d["modified_at"], reverse=True)
    return {"root": str(root), "exists": root.is_dir(), "docs": docs}


def studio_data():
    """Generator-evaluator runs produced by studio/loop.py. Read-only."""
    if not STUDIO_DB.exists():
        return {"available": False, "runs": [], "totals": {}}

    runs = rows_to_dicts(ro_query(STUDIO_DB, """
        SELECT id, topic, domain, writer_model, critic_model, threshold, max_rounds,
               status, final_score, rounds_used, created_at, finished_at,
               artifact_path, total_input_tokens, total_output_tokens
        FROM runs ORDER BY created_at DESC LIMIT 40"""))

    iters = rows_to_dicts(ro_query(STUDIO_DB, """
        SELECT run_id, round, score_total, passed, scores_json, blocking_json, draft_chars,
               usage_json, created_at
        FROM iterations ORDER BY run_id, round"""))

    by_run = {}
    for it in iters:
        it["_usage"] = _usage_of(it.pop("usage_json", None))
        try:
            it["scores"] = json.loads(it.pop("scores_json") or "{}")
        except ValueError:
            it["scores"] = {}
        try:
            it["blocking"] = json.loads(it.pop("blocking_json") or "[]")
        except ValueError:
            it["blocking"] = []
        it["usage"] = it.pop("_usage")
        by_run.setdefault(it["run_id"], []).append(it)

    passed = sum(1 for r in runs if r["status"] == "passed")
    # 2026-08-17: loop.py writes final_score=-1.0 (not NULL) for a run that
    # never reached a real evaluation - draft rejected before the critic saw
    # it, or a ROUTER_ERROR/TIMEOUT closed the run with no completed round.
    # `is not None` let every one of those sentinel -1.0 rows into the
    # average, dragging avg_score toward zero on nothing more than network
    # flakiness. A network failure is not a "Score 0" evaluation.
    scored = [r["final_score"] for r in runs
              if r.get("final_score") is not None and r["final_score"] >= 0]
    first_pass = 0
    for r in runs:
        if r["status"] == "passed" and (r.get("rounds_used") or 0) <= 1:
            first_pass += 1

    for r in runs:
        r["iterations"] = by_run.get(r["id"], [])

    return {
        "available": True,
        "runs": runs,
        "totals": {
            "runs": len(runs),
            "passed": passed,
            "failed": len(runs) - passed,
            "pass_rate": round(passed / len(runs) * 100, 1) if runs else 0.0,
            "first_round_passes": first_pass,
            "avg_score": round(sum(scored) / len(scored), 2) if scored else 0.0,
            "avg_rounds": round(
                sum(r.get("rounds_used") or 0 for r in runs) / len(runs), 2) if runs else 0.0,
            "input_tokens": sum(r.get("total_input_tokens") or 0 for r in runs),
            "output_tokens": sum(r.get("total_output_tokens") or 0 for r in runs),
        },
    }


# --------------------------------------------------------------------------
# Studio jobs - launch studio/loop.py from the browser
# --------------------------------------------------------------------------
#
# The loop is a separate process on purpose: a model call can take minutes, and
# nothing about it should be able to wedge the dashboard's request thread.

STUDIO_DIR = HERE / "studio"

# 2026-10-10 (l1-post-audit): deterministic Layer-1 checker
# (studio/hermes_l1_checker.py). Validates the v4/v5 artifact
# format: SUBJECT_ID_EXACT byte-persistence across the 3
# PROMPTs, Vertex safety lexicon, SFX anchors. Imported via
# sys.path so studio_jobs() can audit finished artifacts
# without touching loop.py (protected).
sys.path.insert(0, str(STUDIO_DIR))
from hermes_l1_checker import evaluate_layer_1
_jobs = {}
_jobs_lock = threading.Lock()
MAX_JOBS_KEPT = 20

# --------------------------------------------------------------------------
# Model selection (Mission Control -> studio/loop.py --writer/--critic)
# --------------------------------------------------------------------------
#
# studio/loop.py's own default (see _default_models() there) reads this same
# file, so a choice saved here from the dashboard also becomes the default
# for a manual `run.ps1` / CLI invocation - one source of truth, not two.
# ROUTER_BASE matches loop.py's DEFAULT_BASE so /api/models lists exactly
# what a run would actually see.
MODEL_CONFIG_PATH = STUDIO_DIR / "model-config.json"
ROUTER_BASE = os.environ.get("HMC_ROUTER_URL", "http://127.0.0.1:20128/v1")
MODEL_CONFIG_DEFAULTS = {"writer": "cw/claude-sonnet-5", "critic": "gemini/gemini-3.5-flash",
                         "provider": "auto"}

# 2026-08-30: provider choices mirrored from loop.py's PROVIDER_CHOICES so the
# dashboard and the CLI stay in lockstep. If you add a value here, add it
# there too - model_config_write() validates against this tuple.
# 2026-09-04: added `openrouter-omniroute` (alias of `auto`, OpenRouter first)
# and `omniroute-openrouter` (legacy order, OmniRoute first) so the operator
# can pick the fallback order explicitly instead of relying on `auto`.
PROVIDER_CHOICES = ("auto", "openrouter-omniroute", "omniroute-openrouter",
                    "omniroute", "openrouter")

# 2026-08-16: direct/OpenRouter fallback. When OmniRoute (ROUTER_BASE, normally
# localhost:20128) is not running, urlopen raises WinError 10061 on Windows
# ("No connection could be made because the target machine actively refused
# it") / ECONNREFUSED on POSIX. Before this fix that exception propagated
# straight out of _router_call and aborted the whole vision/loop round at 0
# (see board.db.system_audit rows "err=router down or process crash").
# FALLBACK_BASE/FALLBACK_KEY_ENV let the same call go straight to OpenRouter
# (or any other OpenAI-compatible endpoint) instead of dying.
FALLBACK_BASE = os.environ.get("HMC_FALLBACK_ROUTER_URL", "https://openrouter.ai/api/v1")
FALLBACK_KEY_ENV = "OPENROUTER_API_KEY"

# 2026-09-21: провайдър регистър. Един източник на истина:
# провайдър -> base URL -> env ключ -> /models адрес. Ползва се от
# models_list(), settings_read(), model_config_write(), agents_cfg_write().
# ВАЖНО: `provider` (loop-level транспорт) остава валидиран срещу
# PROVIDER_CHOICES по-горе; ролите (writer/critic/агент) избират оттук.
PROVIDERS = {
    "openrouter": {
        "label": "OpenRouter",
        "base": FALLBACK_BASE,
        "key_env": FALLBACK_KEY_ENV,
        "models_url": "https://openrouter.ai/api/v1/models",
    },
    "opencode-go": {
        "label": "OpenCode Go",
        "base": os.environ.get("HMC_OPENCODE_GO_URL", "https://opencode.ai/zen/go/v1"),
        "key_env": "OPENCODE_GO_API_KEY",
        "models_url": os.environ.get("HMC_OPENCODE_GO_URL",
                                     "https://opencode.ai/zen/go/v1").rstrip("/") + "/models",
    },
    "omniroute": {
        "label": "OmniRoute (локален)",
        "base": ROUTER_BASE,
        "key_env": "OMNIROUTE_API_KEY",
        "models_url": ROUTER_BASE.rstrip("/") + "/models",
    },
}
PROVIDER_ORDER = ("openrouter", "opencode-go", "omniroute")

# 2026-09-21: Cloudflare пред opencode.ai връща 403 Forbidden на default-ния
# `Python-urllib/3.x` User-Agent - при напълно валиден ключ източникът
# изглежда "down". curl и браузър минават. Затова probe-овете към zen/go
# пращат този низ. (Проверено: без UA -> 403, с UA -> 200 за същия ключ.)
UA_HEADER = "Hermes-Mission-Control/1.0"
# /chat/completions на zen/go без този header -> 400 MissingSessionID
# (проверено на живо 21.09). Стойността е произволен низ.
OPENCODE_GO_SESSION = os.environ.get("HMC_OPENCODE_GO_SESSION", "hermes-mission-control")


def provider_key_present(pid):
    """Има ли ключ за този провайдър в процесния env. НЕ връща стойността."""
    spec = PROVIDERS.get(pid)
    if not spec:
        return False
    if pid == "omniroute":
        return bool(os.environ.get("OMNIROUTE_API_KEY") or os.environ.get("OMNI_API_KEY"))
    return bool(os.environ.get(spec["key_env"], "").strip())


def _bases_for_provider(pid, existing=None):
    """Подреден списък бази: базата на провайдъра първа, после вече записаните
    в конфигурацията като fallback (loop.py върви по [1:] при 404).
    Непознат/липсващ провайдър -> existing се връща непроменен (legacy)."""
    chain = []
    spec = PROVIDERS.get(pid or "")
    if spec and spec.get("base"):
        chain.append(spec["base"])
    if isinstance(existing, list):
        for b in existing:
            if isinstance(b, str) and b.strip() and b.strip() not in chain:
                chain.append(b.strip())
    if not chain:
        return existing if isinstance(existing, list) else None
    return chain


def _is_router_unreachable(exc):
    """True only for "nothing is listening on that port" (WinError 10061 /
    ECONNREFUSED) - NOT for a reachable router answering with an HTTP error,
    a timeout, or a bad response. Only the former should fall back; the
    latter are real failures the fallback can't fix either."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ConnectionRefusedError):
        return True
    if isinstance(reason, OSError):
        if getattr(reason, "winerror", None) == 10061:
            return True
        if getattr(reason, "errno", None) == errno.ECONNREFUSED:
            return True
    text = str(reason).lower()
    return "10061" in text or "actively refused" in text or "connection refused" in text


def model_config_read():
    cfg = dict(MODEL_CONFIG_DEFAULTS)
    try:
        data = json.loads(MODEL_CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k in ("writer", "critic"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    cfg[k] = v.strip()
            # 2026-08-30: provider is optional in the file (older configs have
            # none). Fall back to "auto" so the dashboard and loop.py behave
            # the same as before this field existed.
            p = data.get("provider")
            if isinstance(p, str) and p.strip() in PROVIDER_CHOICES:
                cfg["provider"] = p.strip()
            # 2026-09-04: split bases. Optional - older configs without
            # these keys keep the legacy single-base behaviour. When the
            # keys are present, list values are passed through unchanged.
            for k in ("writer_bases", "critic_bases"):
                v = data.get(k)
                if isinstance(v, list):
                    cfg[k] = v
            # 2026-09-21: role-level провайдъри. `provider` остава loop-level
            # транспорт; writer_provider/critic_provider решават от кой
            # endpoint идва всяка роля. Базите се извеждат на четене, за да
            # няма два източника на истина.
            for k in ("writer_provider", "critic_provider"):
                v = data.get(k)
                if isinstance(v, str) and v.strip() in PROVIDERS:
                    cfg[k] = v.strip()
    except (OSError, ValueError):
        pass
    # ВАЖНО: ако редактираш model-config.json на ръка, writer_bases[0] НЕ е
    # primary - първият елемент се определя от *_provider тук, а записаните
    # бази остават като fallback верига зад него (loop.py върви по [1:]).
    #
    # Стъпка 7.3 / т. 9 от плана
    # .hermes/plans/2026-09-21_223136-settings-opencode-go-all-modules.md:
    # studio/model-config.json НЕ пази изведените бази. Записваните
    # writer_bases/critic_bases са само fallback верига; първият елемент се
    # определя от writer_provider/critic_provider при четене тук, не от
    # bases[0]. Следствие: ръчна промяна на writer_bases[0] в JSON НЕ
    # прави този модел primary - тя само добавя/мести fallback. Който
    # очаква bases[0] да е primary, се изненадва. (Derived, not persisted.)
    for role in ("writer", "critic"):
        pid = cfg.get(role + "_provider")
        if pid:
            cfg[role + "_bases"] = _bases_for_provider(pid, cfg.get(role + "_bases"))
    return cfg


def model_config_write(payload):
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid payload"}
    writer = (payload.get("writer") or "").strip()
    critic = (payload.get("critic") or "").strip()
    if not writer or not critic:
        return {"ok": False, "error": "writer and critic are both required"}
    # 2026-08-30: optional provider. Reject unknown values rather than silently
    # store "foo" and have loop.py trip on its argparse choices later.
    provider = (payload.get("provider") or "auto").strip()
    if provider not in PROVIDER_CHOICES:
        return {"ok": False,
                "error": "provider must be one of %s, got %r" % (list(PROVIDER_CHOICES), provider)}
    # 2026-09-21: role провайдъри. Празен низ = изрично изчистване (ключът не
    # се записва); липсващ ключ = запази текущата стойност от файла.
    role_prov = {}
    for k in ("writer_provider", "critic_provider"):
        if k not in payload:
            continue
        v = payload[k]
        v = v.strip() if isinstance(v, str) else v
        if v and v not in PROVIDERS:
            return {"ok": False,
                    "error": "%s must be one of %s, got %r"
                             % (k, list(PROVIDER_ORDER), v)}
        role_prov[k] = v
    # 2026-09-04: preserve writer_bases / critic_bases if the caller didn't
    # include them. Pre-09.04 the writer trampled these lists on every save,
    # which silently disabled the split-base routing (loop.py:studio_start
    # reads from these keys, missing keys => falls back to --provider only).
    # We now merge: payload wins for writer/critic/provider, and the existing
    # file's writer_bases / critic_bases ride along unchanged unless the
    # caller explicitly sends new values.
    out = {"writer": writer, "critic": critic, "provider": provider}
    existing = model_config_read()
    for opt in ("writer_bases", "critic_bases"):
        if opt in payload:
            v = payload[opt]
            if isinstance(v, list):
                out[opt] = v
        elif isinstance(existing.get(opt), list):
            out[opt] = existing[opt]
    # 2026-09-21: липсващ role провайдър в payload = запази стойността от
    # файла (иначе стар клиент, който праща само writer/critic, би изтрил
    # избора на оператора мълчаливо).
    for k in ("writer_provider", "critic_provider"):
        if k not in role_prov:
            v = existing.get(k)
            if isinstance(v, str) and v.strip() in PROVIDERS:
                role_prov[k] = v.strip()
    for k, v in role_prov.items():
        if v:
            out[k] = v
        else:
            out.pop(k, None)
    MODEL_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_CONFIG_PATH.write_text(
        json.dumps(out, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return {"ok": True, **out}


def _omniroute_models_list():
    """Probe OmniRoute's /models. Returns [] on any failure (router down, 401,
    bad JSON). Never raises - the unified models_list() depends on both probes
    returning safe empty lists so a dead source doesn't blank the UI."""
    url = ROUTER_BASE.rstrip("/") + "/models"
    key = os.environ.get("OMNIROUTE_API_KEY", os.environ.get("OMNI_API_KEY", ""))
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
        data = json.loads(raw)
        return sorted({m.get("id") for m in (data.get("data") or []) if m.get("id")})
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return []


def _openrouter_models_list():
    """Probe OpenRouter's /models. Returns [] on any failure (no key, rate
    limit, network). Same robustness contract as _omniroute_models_list():
    never raises, never blocks the unified list because one source is down.

    Tags free models (id ends with ":free") so the UI can group them. OpenRouter
    also exposes a "pricing.prompt" of "0" for truly-free ids, but the ":free"
    suffix is the canonical marker and is what their docs and SDKs use."""
    url = "https://openrouter.ai/api/v1/models"
    key = os.environ.get(FALLBACK_KEY_ENV, "")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
        data = json.loads(raw)
        ids = []
        for m in (data.get("data") or []):
            mid = m.get("id")
            if not mid:
                continue
            ids.append(mid)
        return sorted(set(ids))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return []


def _opencode_go_models_list():
    """Probe OpenCode Go /models (OpenAI-съвместим). Връща [] при всякакъв
    провал — същият договор като _openrouter_models_list(): един мъртъв
    източник не бива да изпразва обединения списък."""
    spec = PROVIDERS["opencode-go"]
    key = os.environ.get(spec["key_env"], "").strip()
    if not key:
        return []
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key,
               "User-Agent": UA_HEADER}
    req = urllib.request.Request(spec["models_url"], headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        ids = []
        for m in (data.get("data") or []):
            mid = m.get("id") if isinstance(m, dict) else None
            if mid:
                ids.append(mid)
        return sorted(set(ids))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return []


def models_list():
    """Unified model list. Probes both OmniRoute and OpenRouter in parallel-
    shaped calls, tags each id with its source, and merges into one sorted
    array. Each source probe is best-effort: a dead router / no API key
    yields an empty slice, never an error that breaks the UI.

    Response shape (new):
        {"ok": True,
         "models": [{"id": "...", "source": "omniroute"},
                    {"id": "minimax/minimax-m2.5:free", "source": "openrouter",
                     "free": True}, ...],
         "sources": {"omniroute": "ok"|"down", "openrouter": "ok"|"down"},
         "errors":  {"omniroute": "...", "openrouter": "..."}  # only when down}

    The flat list of ids that the old response had is gone: the UI groups by
    source via <optgroup>, and flat strings can't carry the source tag.
    A single dead source still returns ok:true with the surviving one, so
    the dashboard keeps working through a router outage."""
    out = []
    sources = {}
    errors = {}

    omni = _omniroute_models_list()
    if omni:
        sources["omniroute"] = "ok"
        for mid in omni:
            out.append({"id": mid, "source": "omniroute"})
    else:
        sources["omniroute"] = "down"
        errors["omniroute"] = "OmniRoute unreachable at %s" % ROUTER_BASE

    orr = _openrouter_models_list()
    if orr:
        sources["openrouter"] = "ok"
        for mid in orr:
            entry = {"id": mid, "source": "openrouter"}
            if mid.endswith(":free"):
                entry["free"] = True
            out.append(entry)
    else:
        sources["openrouter"] = "down"
        errors["openrouter"] = "OpenRouter unreachable or %s missing" % FALLBACK_KEY_ENV

    # 2026-09-21: трети източник - OpenCode Go (zen/go). Отделен акаунт и
    # отделен ключ; не се смесва с OpenRouter.
    ocg = _opencode_go_models_list()
    if ocg:
        sources["opencode-go"] = "ok"
        for mid in ocg:
            out.append({"id": mid, "source": "opencode-go"})
    else:
        sources["opencode-go"] = "down"
        errors["opencode-go"] = ("OpenCode Go unreachable or %s missing"
                                 % PROVIDERS["opencode-go"]["key_env"])

    # Sort by source then id so the UI's <optgroup> blocks are stable and
    # the order inside each group is alphabetical.
    out.sort(key=lambda e: (e["source"], e["id"]))

    keys = {pid: provider_key_present(pid) for pid in PROVIDER_ORDER}

    # Both sources dead is the only state where the UI should visibly degrade -
    # otherwise we still return ok:true with whatever came back.
    if not out:
        return {"ok": False, "error": "no models reachable",
                "sources": sources, "errors": errors, "keys": keys}
    return {"ok": True, "models": out,
            "sources": sources, "errors": errors, "keys": keys}


# 2026-10-10 (tiktok-hook-protocol): default writer suffix, measured
# 2026-10-10 (LOCAL-DELTAS ДОПЪЛНЕНИЕ 8): 3 hook variants A/B/C with
# the chosen type stated in the publishing kit, banned AI cliches, and
# a loop anchor (final TEKST echoes the first). Applied ONLY when the
# caller sent no prompt_suffix of its own - a caller-provided suffix
# (e.g. the SEO keyword from nightly cron) always wins.
TIKTOK_HOOK_PROTOCOL_SUFFIX = (
    "TIKTOK HOOK PROTOCOL (mandatory): "
    "1. HOOK VARIANTS: before writing, draft 3 hook options for CADAR 1"
    " - A: negative frame (fear of loss/mistake), B: counter-intuitive"
    " fact, C: direct question with cognitive dissonance - then use the"
    " STRONGEST one and state the chosen type (A/B/C) in the publishing"
    " kit. "
    "2. BANNED AI cliches - never use: \"В днешния свят\", \"Открийте\","
    " \"Революционен\", \"Нека да започваме\", \"В това видео\","
    " \"In a world where\", \"Unleash\", \"Unlock\", \"Discover the"
    " secret\", \"Let's dive in\". "
    "3. LOOP ANCHOR: the final TEKST line (CADAR 3) must grammatically"
    " echo back to the first TEKST line (CADAR 1) so the video loops"
    " seamlessly."
)


def studio_start(topic, domain, writer=None, critic=None, timeout=300, draft=None,
                 prompt_suffix=None, keyword_cluster=None, provider=None,
                 queue_id=None, target=None, requested_arc=None,
                 rubric_sha256=None, writer_provider=None,
                 critic_provider=None):
    topic = (topic or "").strip()
    draft = (draft or "").strip()
    if not topic and draft:
        topic = draft.splitlines()[0].lstrip("#").strip()[:120] or "untitled draft"
    if not topic:
        return {"ok": False, "error": "topic is empty"}
    script = STUDIO_DIR / "loop.py"
    # 2026-09-04: split bases. The saved `writer_bases` / `critic_bases` lists
    # in model-config.json can override the single `provider` choice. Take the
    # FIRST entry of each list and pass it to loop.py as --writer-base /
    # --critic-base. If the lists are absent or empty, leave loop.py to fall
    # back to --provider / --base. This is additive: older model-config.json
    # files without these keys keep working exactly as before.
    saved_cfg = model_config_read()
    writer_bases = saved_cfg.get("writer_bases") or []
    critic_bases = saved_cfg.get("critic_bases") or []
    # 2026-09-29 (studio-role-providers): per-run role providers. The Studio
    # dropdown derives them from the picked model's SOURCE, so a run follows
    # the VISIBLE choice instead of the last SAVED default. Without this a
    # bare OpenCode Go id (no "/" in it) rode to the OpenRouter base and died
    # as a 404/401 - a routing rule that is not visible in the output.
    # Unknown/absent value == keep the saved role provider (legacy).
    for _role, _pid in (("writer", writer_provider), ("critic", critic_provider)):
        if isinstance(_pid, str) and _pid.strip() in PROVIDERS:
            _chain = _bases_for_provider(_pid.strip(),
                                         saved_cfg.get(_role + "_bases") or [])
            if _role == "writer":
                writer_bases = _chain or []
            else:
                critic_bases = _chain or []
    writer_base = (writer_bases[0] if isinstance(writer_bases, list)
                                and writer_bases else None)
    critic_base = (critic_bases[0] if isinstance(critic_bases, list)
                                and critic_bases else None)
    # 2026-09-05: 404 fallback chain. After split-bases, a custom critic_base
    # (e.g. OmniRoute at http://127.0.0.1:20128/v1) can return HTTP 404 for
    # models it doesn't proxy (e.g. `liquid/*`). loop.py's _request() now
    # walks a fallback chain on 404 - pass every additional base from
    # writer_bases[1:] / critic_bases[1:] as a comma-separated list via
    # HMC_404_FALLBACK_URLS. The first element of each list stays as
    # --writer-base / --critic-base (the primary); the rest are 404-time
    # fallbacks. With the current config that means: critic gets
    # writer_bases[1:] (OpenRouter) + critic_bases[1:] (currently empty).
    # writer gets writer_bases[1:] (currently empty). This is additive -
    # empty lists mean "no extra fallbacks", same as before.
    extra_chain = []
    if isinstance(writer_bases, list) and len(writer_bases) > 1:
        extra_chain.extend(writer_bases[1:])
    if isinstance(critic_bases, list) and len(critic_bases) > 1:
        extra_chain.extend(critic_bases[1:])
    if not script.exists():
        return {"ok": False, "error": "studio/loop.py not found next to server.py"}

    with _jobs_lock:
        running = [j for j in _jobs.values() if j["proc"].poll() is None]
    if running:
        return {"ok": False, "error": "a run is already in progress"}

    jid = uuid.uuid4().hex[:8]
    log_path = STUDIO_DIR / ("job_%s.log" % jid)
    # 2026-09-01: structured phase log next to the human-readable job_<id>.log.
    # loop.py writes it atomically (tmp + rename) on every phase transition;
    # studio_jobs() reads it instead of grepping the log, which is the class of
    # brittle parsing LOCAL-DELTAS warns against. None of the existing code
    # paths (cron, batch queue, /api/studio/run) rely on this being absent,
    # so adding it is additive.
    meta_path = STUDIO_DIR / ("job_%s.meta.json" % jid)
    cmd = [sys.executable, str(script), "--topic", topic,
           "--domain", domain or "video", "--timeout", str(int(timeout)),
           "--job-meta", str(meta_path)]
    if queue_id:
        cmd += ["--queue-id", queue_id]
    if target:
        cmd += ["--target", target]
    if requested_arc:
        cmd += ["--requested-arc", requested_arc]
    if rubric_sha256:
        cmd += ["--rubric-sha256", rubric_sha256]
    if writer:
        cmd += ["--writer", writer]
    if critic:
        cmd += ["--critic", critic]
    # 2026-09-04: pass split bases. loop.py falls back to --provider / --base
    # when these are absent, so omitting them keeps the legacy single-base
    # behaviour for any older model-config.json.
    if writer_base:
        cmd += ["--writer-base", writer_base]
    if critic_base:
        cmd += ["--critic-base", critic_base]
    if draft:
        # Via a file, not argv: Windows caps a command line near 8191 characters
        # and a full script blows straight past that.
        draft_path = STUDIO_DIR / ("draft_%s.txt" % jid)
        draft_path.write_text(draft, encoding="utf-8")
        cmd += ["--draft-file", str(draft_path)]
    # 2026-08-30: provider -> --provider. Validate against the same tuple
    # loop.py uses so a bad value trips here with a clean error instead of
    # bubbling up as an argparse SystemExit later in the subprocess.
    if provider:
        if provider not in PROVIDER_CHOICES:
            return {"ok": False,
                    "error": "provider must be one of %s, got %r"
                              % (list(PROVIDER_CHOICES), provider)}
        cmd += ["--provider", provider]

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"      # the scripts are Bulgarian-heavy
    env["PYTHONUNBUFFERED"] = "1"          # so the log tail is live, not batched
    env.setdefault("HERMES_HOME", str(HERMES_HOME))
    if prompt_suffix:
        # Cron-originated runs carry a per-item prompt suffix (e.g. the SEO
        # anchor) that studio/loop.py appends to the Writer system prompt via
        # writer_system() whenever HMC_WRITER_SUFFIX is set.
        env["HMC_WRITER_SUFFIX"] = prompt_suffix or TIKTOK_HOOK_PROTOCOL_SUFFIX
    if keyword_cluster:
        # LSI auto-suggest cluster (Trends tab -> queue). Same rail as
        # HMC_WRITER_SUFFIX above: env -> studio/loop.py::writer_system() appends
        # verbatim to the Writer system prompt as the TIKTOK LSI SEO MANDATE rule.
        env["HMC_KEYWORD_CLUSTER"] = str(keyword_cluster)[:2000]
        env["HMC_PRIMARY_KEYWORD"] = topic
    if extra_chain:
        # 2026-09-05: pass the 404-time fallback chain to loop.py. Each base
        # in writer_bases[1:] / critic_bases[1:] becomes a candidate to retry
        # against when the primary returns 404. Comma-separated, stripped,
        # order preserved. loop.py reads this in _404_fallback_urls() once
        # per process.
        env["HMC_404_FALLBACK_URLS"] = ",".join(b.rstrip("/") for b in extra_chain if b)

    fh = open(str(log_path), "wb")
    try:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                                cwd=str(STUDIO_DIR), env=env)
    except OSError as exc:
        fh.close()
        return {"ok": False, "error": "could not start: %s" % exc}

    with _jobs_lock:
        _jobs[jid] = {"proc": proc, "fh": fh, "log": log_path, "meta": meta_path,
                      "topic": topic, "domain": domain or "video",
                      "started_at": time.time()}
        if len(_jobs) > MAX_JOBS_KEPT:
            for old in sorted(_jobs, key=lambda k: _jobs[k]["started_at"])[:-MAX_JOBS_KEPT]:
                if _jobs[old]["proc"].poll() is not None:
                    try:
                        _jobs[old]["fh"].close()
                    except OSError:
                        pass
                    _jobs.pop(old, None)
    return {"ok": True, "job_id": jid}


def studio_jobs(tail_bytes=6000):
    out = []
    with _jobs_lock:
        items = sorted(_jobs.items(), key=lambda kv: -kv[1]["started_at"])[:6]
    for jid, j in items:
        rc = j["proc"].poll()
        if rc is not None:
            try:
                j["fh"].close()
            except OSError:
                pass
        text = ""
        try:
            with open(str(j["log"]), "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - tail_bytes))
                text = fh.read().decode("utf-8", "replace")
        except OSError:
            pass
        # 2026-09-01: structured phase metadata. loop.py owns this file, so
        # missing or malformed = producer hasn't written yet (or died) and we
        # return None rather than guess. log is still authoritative for raw
        # debugging; meta is authoritative for the UI.
        meta = None
        try:
            with open(str(j["meta"]), "rb") as fh:
                meta = json.loads(fh.read().decode("utf-8", "replace"))
        except (OSError, ValueError):
            pass
        # 2026-10-10 (l1-post-audit): deterministic Layer-1 audit
        # of the FINISHED artifact, once per job. Advisory only:
        # today's production format predates the v4/v5
        # SUBJECT_ID_EXACT format, so a FAIL is format
        # information for the operator - never a reason to
        # suppress the artifact or its score. Idempotent via the
        # .l1.json sidecar written next to the artifact.
        l1 = None
        if rc is not None and isinstance(meta, dict):
            art = meta.get("artifact")
            if isinstance(art, str) and art:
                sidecar = pathlib.Path(art + ".l1.json")
                try:
                    if sidecar.is_file():
                        l1 = json.loads(
                            sidecar.read_text(encoding="utf-8"))
                    elif os.path.isfile(art):
                        with open(str(art), "rb") as fh:
                            l1 = evaluate_layer_1(
                                fh.read().decode("utf-8", "replace")
                            )["layer_1_verdict"]
                        sidecar.write_text(
                            json.dumps(l1, ensure_ascii=False),
                            encoding="utf-8")
                except (OSError, ValueError):
                    l1 = None
        out.append({
            "job_id": jid, "topic": j["topic"], "domain": j["domain"],
            "started_at": j["started_at"],
            "elapsed_s": round(time.time() - j["started_at"], 1),
            "running": rc is None, "exit_code": rc, "log": text,
            "meta": meta, "l1": l1,
        })
    # 2026-09-18: active_count counts ALL running jobs, not just the 6 shown —
    # an older active job beyond the [:6] slice must still reach the status bar.
    total_active = sum(1 for j in _jobs.values() if j["proc"].poll() is None)
    return {"jobs": out, "any_running": any(x["running"] for x in out),
            "active_count": total_active}


# --------------------------------------------------------------------------
# board.db - the ONLY writable store (personal operator tasks)
# --------------------------------------------------------------------------

_board_lock = threading.RLock()  # 2026-08-16 deadlock fix: audit_log() re-enters
# this lock from callers (e.g. veo_task_from_topic) that already hold it. Lock()
# is non-reentrant and self-deadlocks on the same thread; RLock() allows it.

SEED_TASKS = [
    ("Connect a platform (Discord or Telegram) to Hermes", "pending", "high"),
    ("Create the 5 persistent agents", "pending", "high"),
    ("Define per-agent SOUL.md / IDENTITY.md", "pending", "medium"),
    ("Set up the first Hermes cron job", "pending", "medium"),
    ("Review the installed skills, prune unused", "in_progress", "low"),
    ("Pin the important sessions in Hermes", "in_progress", "low"),
    ("Mission Control dashboard running locally", "done", "high"),
    ("Map HERMES_HOME and verify DB schemas", "done", "medium"),
]


def _ensure_column(con, table, col, add_sql):
    """Idempotent SQLite migration: add `col` to `table` only if it is missing
    (SQLite has no 'ADD COLUMN IF NOT EXISTS'). Safe both on a fresh board.db
    and on one created by a previous build."""
    cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % table)]
    if col not in cols:
        con.execute(add_sql)


def board_init():
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, title TEXT NOT NULL,
                status TEXT DEFAULT 'pending', priority TEXT DEFAULT 'medium',
                notes TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT)""")
            # Optional score column (exact run final_score for 'ready_for_veo'
            # cards). Added via ALTER when missing so existing DBs migrate
            # safely; new DBs get it straight away.
            _ensure_column(con, "tasks", "score",
                           "ALTER TABLE tasks ADD COLUMN score REAL")
            # Trends feedback-loop columns (on the SAME tasks table because the
            # [Veo Ready] cards ARE the generated prompts the user manually
            # publishes to Veo). is_published/published_at track the handoff;
            # potential_score is the trend-derived opportunity metric carried
            # onto the card from its source term.
            _ensure_column(con, "tasks", "is_published",
                           "ALTER TABLE tasks ADD COLUMN is_published INTEGER DEFAULT 0")
            _ensure_column(con, "tasks", "published_at",
                           "ALTER TABLE tasks ADD COLUMN published_at DATETIME")
            _ensure_column(con, "tasks", "potential_score",
                           "ALTER TABLE tasks ADD COLUMN potential_score REAL DEFAULT 0")
            # C3: due date for the Tasks countdown. Nothing writes it yet, so
            # every existing row stays NULL - the UI shows "no due date"
            # instead of an invented one.
            _ensure_column(con, "tasks", "due_at",
                           "ALTER TABLE tasks ADD COLUMN due_at DATETIME")
            # Prompt library. On disk rather than localStorage so the sets survive
            # a cleared browser profile and stay readable by anything that can
            # open board.db.
            con.execute("""CREATE TABLE IF NOT EXISTS prompt_sets (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, shots_json TEXT NOT NULL,
                created_at TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS trends (
                id TEXT PRIMARY KEY, captured_at TEXT NOT NULL,
                source TEXT NOT NULL, terms_json TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS chat (
                id TEXT PRIMARY KEY,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                model TEXT,
                created_at TEXT NOT NULL)""")
            # Studio batch queue - the one place the dashboard keeps volatile
            # operator state, survived restarts. Backed by the DB so a pending
            # batch outlives a server restart and a router outage can revert an
            # item to 'pending' instead of dropping it. Statuses:
            #   pending / processing / completed / failed
            con.execute("""CREATE TABLE IF NOT EXISTS studio_queue (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                domain TEXT DEFAULT 'video',
                writer TEXT, critic TEXT,
                timeout INTEGER DEFAULT 120,
                max_retries INTEGER DEFAULT 1,
                attempt INTEGER DEFAULT 0,
                exit_code INTEGER,
                last_error TEXT,
                next_attempt_at REAL,
                created_at TEXT NOT NULL,
                started_at TEXT, finished_at TEXT)""")
            con.execute("CREATE INDEX IF NOT EXISTS ix_sq_status ON studio_queue(status)")
            con.execute("CREATE INDEX IF NOT EXISTS ix_sq_created ON studio_queue(created_at)")
            # 2026-09-18: idempotent enqueue — topic has a UNIQUE
            # constraint so concurrent submits reuse the existing
            # queue_id instead of creating duplicates. The dedup set
            # in queue_start() is the fast path; this is the safety
            # net for race conditions. See plan 3.2 microtask 5.
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_sq_topic ON studio_queue(topic)")
            # Per-item system-prompt suffix (nightly cron feeds a "
            # mandatory SEO anchor to manual runs' plain prompt). Migrated so
            # existing board.db files upgrade safely.
            _ensure_column(con, "studio_queue", "prompt_suffix",
                           "ALTER TABLE studio_queue ADD COLUMN prompt_suffix TEXT")
            # 2026-08-16 Auto-suggest LSI cluster (Trends tab): the UI input
            # feeds comma-separated auto-suggest terms the Writer weaves into
            # Shot 1 text / description / hashtags. Migrated quietly so existing
            # board.db files upgrade cleanly.
            _ensure_column(con, "studio_queue", "keyword_cluster",
                           "ALTER TABLE studio_queue ADD COLUMN keyword_cluster TEXT")
            _ensure_column(con, "studio_queue", "target",
                           "ALTER TABLE studio_queue ADD COLUMN target TEXT")
            _ensure_column(con, "studio_queue", "requested_arc",
                           "ALTER TABLE studio_queue ADD COLUMN requested_arc TEXT")
            _ensure_column(con, "studio_queue", "rubric_sha256",
                           "ALTER TABLE studio_queue ADD COLUMN rubric_sha256 TEXT")
            # 2026-09-29 studio-role-providers: the provider each role's model
            # came from, per queued item (bare OpenCode Go ids are
            # indistinguishable from OmniRoute ones). NULL = use the saved
            # role provider, so pre-migration rows behave exactly as before.
            _ensure_column(con, "studio_queue", "writer_provider",
                           "ALTER TABLE studio_queue ADD COLUMN writer_provider TEXT")
            _ensure_column(con, "studio_queue", "critic_provider",
                           "ALTER TABLE studio_queue ADD COLUMN critic_provider TEXT")
            # System audit log: one row per significant backend action (writer
            # runs, housekeeping, nightly cron, veo carding). Append-only; the
            # dashboard never edits it. system_version = SYSTEM_VERSION at write
            # time so a rollback is identifiable in the trail.
            con.execute("""CREATE TABLE IF NOT EXISTS system_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT,
                status TEXT DEFAULT 'SUCCESS',
                system_version TEXT NOT NULL)""")
            # 2026-09-27 audit-retention + dashboard-slowness: the system tab's
            # "last FAILs" read and the archive cutoff both order/filter this
            # append-only table, which had NO index (a full SCAN + a TEMP
            # B-TREE for the ORDER BY). Idempotent, same style as _ensure_column.
            con.execute("CREATE INDEX IF NOT EXISTS ix_audit_ts ON system_audit(timestamp)")
            con.execute("CREATE INDEX IF NOT EXISTS ix_audit_status ON system_audit(status)")
            con.execute("""CREATE TABLE IF NOT EXISTS render_reviews (
                id TEXT PRIMARY KEY,
                artifact_hash TEXT NOT NULL,
                run_id TEXT NOT NULL,
                selected_round INTEGER,
                target TEXT,
                render_version TEXT DEFAULT 'unknown',
                reviewed_at TEXT NOT NULL,
                reviewer TEXT DEFAULT 'unknown',
                output_reference TEXT,
                result TEXT DEFAULT 'not-tested',
                criteria_subject TEXT,
                criteria_action TEXT,
                criteria_temporal TEXT,
                criteria_camera TEXT,
                criteria_audio TEXT,
                criteria_typography TEXT,
                notes TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            n = con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            if n == 0:
                now = dt.datetime.now().isoformat(timespec="seconds")
                con.executemany(
                    "INSERT INTO tasks (id,title,status,priority,notes,created_at) "
                    "VALUES (?,?,?,?,'',?)",
                    [(uuid.uuid4().hex, t, s, p, now) for (t, s, p) in SEED_TASKS])
            con.commit()
        finally:
            con.close()


def audit_log(actor, action, details=None, status="SUCCESS"):
    """Append one row to board.db.system_audit. Best-effort: a failure to record
    an audit entry must never take the server or its worker down, so the write
    is wrapped and swallowed (a printed note is the only trace). actor is who
    (e.g. 'queue', 'housekeeping', 'nightly-cron', 'veo'); action is WHAT
    happened; details is free-form JSON-ish context; status is SUCCESS/FAIL."""
    try:
        with _board_lock:
            con = sqlite3.connect(str(BOARD_DB), timeout=20)
            try:
                con.execute(
                    "INSERT INTO system_audit "
                    "(actor, action, details, status, system_version) "
                    "VALUES (?,?,?,?,?)",
                    (actor, action, details, status, SYSTEM_VERSION))
                # 2026-09-20: retention — system_audit is append-only and was
                # 17k+ rows (99% of board.db); keep latest 5000 so
                # queue_status MAX-scan and snapshot builds stay flat.
                try:
                    con.execute(
                        "DELETE FROM system_audit WHERE id NOT IN "
                        "(SELECT id FROM system_audit ORDER BY id DESC LIMIT 5000)")
                except Exception:
                    pass
                con.commit()
            finally:
                con.close()
    except Exception as exc:  # noqa: BLE001 - audit must never crash a worker
        print("[audit] failed (%r): %s" % (action, exc))


def system_audit_list(limit=50, actor=None, action=None, status=None,
                      offset=0):
    """Latest audit rows, newest first, capped at `limit` (clamped to [1, 500]).

    2026-09-30 (payload-v2): optional exact-match filters `actor` / `action` /
    `status` and a paging `offset` (clamped >= 0). All new params default to
    None/0, so the old call `system_audit_list(lim)` keeps its exact
    behaviour; "*" means "no filter". Still read-only (mode=ro SELECT).
    """
    try:
        lim = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        lim = 50
    try:
        off = max(0, int(offset))
    except (TypeError, ValueError):
        off = 0
    if not BOARD_DB.exists():
        return {"ok": False, "error": "no board.db"}
    where, params = [], []
    for col, val in (("actor", actor), ("action", action), ("status", status)):
        if val not in (None, "", "*"):
            where.append(col + " = ?")
            params.append(str(val))
    sql = ("SELECT id, timestamp, actor, action, details, status, "
           "system_version FROM system_audit")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params.extend((lim, off))
    rows = rows_to_dicts(ro_query(BOARD_DB, sql, tuple(params)))
    return {"ok": True, "system_version": SYSTEM_VERSION, "limit": lim,
            "offset": off,
            "filters": {"actor": actor, "action": action, "status": status},
            "entries": rows}

# --- request-latency baseline (2026-09-27) --------------------------------
# A bounded in-process ring of the last N request latencies, surfaced by
# health_data() -> /api/health as {"n", "p50", "p95"} (nearest-rank). Pure
# instrumentation: it adds no route, writes nothing, and cannot raise into a
# request (every failure path in _record_latency is swallowed).
_LATENCY_MAXLEN = 500
_LATENCY_RING = collections.deque(maxlen=_LATENCY_MAXLEN)


def _record_latency(path, method, ms):
    """Append one timing sample. Best-effort: telemetry must never fail a
    request, so a malformed path or a full disk is swallowed, not raised."""
    try:
        _LATENCY_RING.append({"path": str(path), "method": str(method),
                              "ms": float(ms), "ts": time.time()})
    except Exception:
        pass


def _latency_summary():
    """n / p50 / p95 over the ring. p95 is NEAREST-RANK
    (ceil(0.95*n)-1 on the sorted list), p50 the lower median, both rounded
    floats. An empty ring reports n=0 with None percentiles, so the UI can
    show 'not measured yet' rather than a fake 0 ms request."""
    ms = sorted(r["ms"] for r in _LATENCY_RING)
    if not ms:
        return {"n": 0, "p50": None, "p95": None}
    n = len(ms)
    p95_idx = 0 if n <= 1 else (95 * n + 99) // 100 - 1   # ceil(0.95*n) - 1
    return {"n": n, "p50": round(ms[n // 2], 3), "p95": round(ms[p95_idx], 3)}


def _timed_dispatch(method):
    """Wrap a Handler dispatch method so EVERY exit path - normal return, 404,
    or an unhandled exception - records path, method and elapsed ms.

    Applied as a decorator on do_GET/do_POST rather than by re-indenting the
    ~440 lines of route bodies under a try/finally: the semantics are identical
    (the finally also runs on the raise path) but the diff stays a handful of
    lines in a file other agents are editing concurrently. The route logic
    itself is untouched and HMC_BUILD is deliberately not bumped - this is
    instrumentation, not a route or snapshot-shape change."""
    def wrapper(self, *args, **kwargs):
        _t0 = time.perf_counter()
        try:
            return method(self, *args, **kwargs)
        finally:
            try:
                _path = urlparse(getattr(self, "path", "") or "").path
            except Exception:
                _path = getattr(self, "path", "")
            _record_latency(_path, getattr(self, "command", ""),
                            (time.perf_counter() - _t0) * 1000.0)
    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


def health_data():
    """Local-only health snapshot for the System tab. No network probes:
    router/gateway liveness already rides /api/snapshot. Everything here is
    a file stat or a small guarded DB read, so the route stays fast and
    cannot hang the UI when a provider is down."""
    disk = shutil.disk_usage(str(HERE))
    dbs = {}
    for name, path in (("board", BOARD_DB), ("runs", STUDIO_DB)):
        try:
            dbs[name] = {"exists": path.exists(),
                         "size_bytes": path.stat().st_size if path.exists() else 0}
        except OSError:
            dbs[name] = {"exists": False, "size_bytes": 0}
    queue = {"pending": 0, "processing": 0, "running": bool(_queue.get("running"))}
    try:
        rows = _q_query(
            "SELECT status, COUNT(*) AS n FROM studio_queue "
            "WHERE status IN ('pending','processing') GROUP BY status")
        for r in rows:
            if r.get("status") in ("pending", "processing"):
                queue[r["status"]] = int(r.get("n") or 0)
    except Exception:
        pass
    fails = []
    try:
        fails = rows_to_dicts(ro_query(BOARD_DB,
            "SELECT timestamp, actor, action, details FROM system_audit "
            "WHERE status='FAIL' ORDER BY id DESC LIMIT 5"))
    except Exception:
        pass
    d = {"ok": True,
            "build": HMC_BUILD,
            "uptime_s": int(time.time() - START_TS),
            "started_at": dt.datetime.fromtimestamp(START_TS).isoformat(timespec="seconds"),
            "disk_free_bytes": int(disk.free),
            "disk_total_bytes": int(disk.total),
            "dbs": dbs,
            "queue": queue,
            "backups": safe(backups_data),
            "last_fails": fails}
    # 2026-09-27: request-latency baseline, measured by the real dispatch
    # (do_GET/do_POST -> _record_latency). n=0 before any request is served.
    d["latency"] = _latency_summary()
    d["orphans"] = safe(runs_orphans)
    return d


def runs_orphans():
    """running rows in runs.db by age: {gt_1h, gt_1d, gt_7d, total}.

    2026-09-30 (payload-v2): a crash in loop.py leaves a run 'running'
    forever (1931 such rows when this was written); the dashboard needs the
    number to offer a cleanup. Read-only SELECT; created_at is written as a
    local wall clock (loop.py uses datetime.now().isoformat()), and the
    snapshot cross-check caught the UTC-based julianday('now') reading those
    local stamps as UTC (7d bucket 41 vs true 312), so ages are measured
    with julianday('now','localtime'). Both timestamp spellings parse; a
    NULL/odd created_at still
    counts in total but in no age bucket. Missing runs.db -> zeros, never an
    exception (health must stay 200).
    """
    empty = {"gt_1h": 0, "gt_1d": 0, "gt_7d": 0, "total": 0}
    if not STUDIO_DB.exists():
        return empty
    try:
        row = rows_to_dicts(ro_query(STUDIO_DB,
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(CASE WHEN julianday('now','localtime') - julianday(created_at)"
            " >= 1.0/24 THEN 1 ELSE 0 END), 0) AS gt_1h,"
            " COALESCE(SUM(CASE WHEN julianday('now','localtime') - julianday(created_at)"
            " >= 1.0 THEN 1 ELSE 0 END), 0) AS gt_1d,"
            " COALESCE(SUM(CASE WHEN julianday('now','localtime') - julianday(created_at)"
            " >= 7.0 THEN 1 ELSE 0 END), 0) AS gt_7d"
            " FROM runs WHERE status='running'"))[0]
    except Exception:
        return empty
    return {"gt_1h": int(row["gt_1h"] or 0), "gt_1d": int(row["gt_1d"] or 0),
            "gt_7d": int(row["gt_7d"] or 0), "total": int(row["total"] or 0)}


# --- search (2026-09-30, payload-v2) ---------------------------------------
# GET /api/search?q=&limit= -> grouped LIKE hits for the command palette
# (tasks, trends, prompt_sets, runs, content filenames), at most 5 per group.
# Read-only: SELECTs on board.db / runs.db plus a filename scan under
# HERMES_HOME/content. The LIKE escape char is chr(92), so a literal % or _
# in the query cannot act as a wildcard; queries shorter than 2 chars are
# rejected without touching any store, and a store error skips its group
# instead of failing the request.
_BS = chr(92)
_SEARCH_GROUPS = ("tasks", "runs", "trends", "prompt_sets", "content")


def _like_escape(s):
    return (str(s).replace(_BS, _BS + _BS)
            .replace("%", _BS + "%").replace("_", _BS + "_"))


def search_content_names(qstr, per=5):
    """Filename hits under HERMES_HOME/content/<agent>/ (read-only)."""
    hits = []
    try:
        agents = sorted(x for x in hpath(CONTENT_DIRNAME).iterdir()
                        if x.is_dir())
    except OSError:
        return hits
    needle = str(qstr).lower()
    for adir in agents:
        if adir.name.startswith("."):
            continue
        try:
            names = sorted(os.listdir(adir))
        except OSError:
            continue
        for name in names:
            if needle in name.lower():
                hits.append({"kind": "content", "id": str(adir / name),
                             "title": name,
                             "subtitle": "content / " + adir.name})
                if len(hits) >= per:
                    return hits
    return hits


def search_all(qstr, limit=20):
    """Grouped LIKE search across board.db, runs.db and content filenames."""
    q = (qstr or "").strip()
    try:
        lim = max(1, min(int(limit), 50))
    except (TypeError, ValueError):
        lim = 20
    if len(q) < 2:
        return {"ok": False, "error": "q must be at least 2 characters",
                "q": q, "count": 0, "items": [],
                "groups": {k: [] for k in _SEARCH_GROUPS}}
    per = 5
    esc = " ESCAPE '" + _BS + "'"
    pat = "%" + _like_escape(q) + "%"
    groups = {k: [] for k in _SEARCH_GROUPS}
    if BOARD_DB.exists():
        try:
            for r in rows_to_dicts(ro_query(BOARD_DB,
                    "SELECT id, title, status FROM tasks"
                    " WHERE (title LIKE ?" + esc + " OR notes LIKE ?" + esc
                    + ") ORDER BY rowid DESC LIMIT ?", (pat, pat, per))):
                groups["tasks"].append({
                    "kind": "task", "id": r["id"], "title": r["title"] or "",
                    "subtitle": "task / " + (r["status"] or "")})
            for r in rows_to_dicts(ro_query(BOARD_DB,
                    "SELECT id, terms_json FROM trends"
                    " WHERE terms_json LIKE ?" + esc +
                    " ORDER BY rowid DESC LIMIT ?", (pat, per))):
                terms = []
                try:
                    v = json.loads(r["terms_json"] or "[]")
                    if isinstance(v, list):
                        terms = [str(x.get("term") or x)
                                 if isinstance(x, dict) else str(x)
                                 for x in v]
                except Exception:
                    terms = []
                groups["trends"].append({
                    "kind": "trend", "id": r["id"],
                    "title": ", ".join(terms[:3]) or "trend row",
                    "subtitle": "trend terms"})
            for r in rows_to_dicts(ro_query(BOARD_DB,
                    "SELECT id, name FROM prompt_sets WHERE name LIKE ?" + esc
                    + " ORDER BY rowid DESC LIMIT ?", (pat, per))):
                groups["prompt_sets"].append({
                    "kind": "prompt_set", "id": r["id"],
                    "title": r["name"] or "", "subtitle": "prompt set"})
        except Exception:
            pass
    if STUDIO_DB.exists():
        try:
            for r in rows_to_dicts(ro_query(STUDIO_DB,
                    "SELECT id, topic, status FROM runs WHERE topic LIKE ?"
                    + esc + " ORDER BY rowid DESC LIMIT ?", (pat, per))):
                groups["runs"].append({
                    "kind": "run", "id": r["id"], "title": r["topic"] or "",
                    "subtitle": "run / " + (r["status"] or "")})
        except Exception:
            pass
    groups["content"] = search_content_names(q, per)
    items = []
    for k in _SEARCH_GROUPS:
        items.extend(groups[k])
    items = items[:lim]
    return {"ok": True, "q": q, "limit": lim, "count": len(items),
            "items": items, "groups": groups}



# --- agents bus (orchestrated free-model agents) ---
_AGENTS_JSON = HERE / "studio" / "agents.json"
_AGENTS_LAST = {}  # ponytail: global dict for rate limit, one entry per agent
def _agents_cfg():
    try:
        return json.loads(_AGENTS_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}


def settings_read():
    """Един агрегиран отговор за таб Настройки: провайдъри + здраве + ключове,
    role избори, loop транспорт, агент дефиниции, extras. Само четене."""
    ml = safe(models_list) or {"ok": False, "models": [], "sources": {}, "errors": {}}
    if not isinstance(ml, dict):
        ml = {"ok": False, "models": [], "sources": {}, "errors": {}}
    per_source = {}
    for e in (ml.get("models") or []):
        src = e.get("source")
        per_source[src] = per_source.get(src, 0) + 1
    providers = []
    for pid in PROVIDER_ORDER:
        spec = PROVIDERS[pid]
        providers.append({
            "id": pid,
            "label": spec["label"],
            "base": spec["base"],
            "key_env": spec["key_env"],
            "key_present": provider_key_present(pid),
            "models_count": per_source.get(pid, 0),
            "state": (ml.get("sources") or {}).get(pid, "unknown"),
            "error": (ml.get("errors") or {}).get(pid),
        })
    cfg = model_config_read()
    agents = _agents_cfg()
    return {
        "ok": True,
        "build": HMC_BUILD,
        "providers": providers,
        "roles": {
            "writer": {"model": cfg.get("writer"), "provider": cfg.get("writer_provider")},
            "critic": {"model": cfg.get("critic"), "provider": cfg.get("critic_provider")},
        },
        "loop_provider": cfg.get("provider"),
        "provider_choices": list(PROVIDER_CHOICES),
        "role_providers": list(PROVIDER_ORDER),
        "agents": {k: v for k, v in (agents or {}).items() if not k.startswith("_")},
        "extras": {"vision_model": TRENDS_VISION_MODEL,
                   "vision_env": "HMC_TRENDS_VISION_MODEL"},
        "files": {"model_config": str(MODEL_CONFIG_PATH),
                  "agents_json": str(_AGENTS_JSON)},
    }


def agents_cfg_write(payload):
    """Частична промяна на studio/agents.json от таб Настройки.

    payload: {"agents": {name: {"model"?, "fallback"?, "provider"?}}}
    - само съществуващи имена (ключове с "_" са забранени)
    - provider ∈ PROVIDERS; model/fallback — непразни низове
    - backup studio/agents.json.pre-settings-<TS> преди запис
    - атомарен запис (tmp + os.replace); при грешка файлът не се пипа
    """
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid payload"}
    patch = payload.get("agents")
    if not isinstance(patch, dict):
        return {"ok": False, "error": "agents must be an object"}
    cfg = _agents_cfg()
    if not cfg:
        return {"ok": False, "error": "studio/agents.json is missing or invalid"}
    for name, spec in patch.items():
        if name.startswith("_") or name not in cfg:
            return {"ok": False, "error": "unknown agent %r. known: %s"
                    % (name, ", ".join(k for k in cfg if not k.startswith("_")))}
        if not isinstance(spec, dict):
            return {"ok": False, "error": "agent %r: expected an object" % name}
        prov = spec.get("provider")
        if prov is not None and prov not in PROVIDERS:
            return {"ok": False, "error": "agent %r: provider must be one of %s"
                    % (name, list(PROVIDER_ORDER))}
        for k in ("model", "fallback"):
            if k in spec and not (isinstance(spec[k], str) and spec[k].strip()):
                return {"ok": False,
                        "error": "agent %r: %s must be a non-empty string" % (name, k)}
    out = json.loads(json.dumps(cfg))
    for name, spec in patch.items():
        for k in ("model", "fallback", "provider"):
            if k in spec:
                out[name][k] = spec[k].strip()
    try:
        _AGENTS_JSON.parent.mkdir(parents=True, exist_ok=True)
        if _AGENTS_JSON.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = _AGENTS_JSON.with_name(_AGENTS_JSON.name + ".pre-settings-" + stamp)
            backup.write_bytes(_AGENTS_JSON.read_bytes())
        tmp = _AGENTS_JSON.with_name(_AGENTS_JSON.name + ".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(str(tmp), str(_AGENTS_JSON))
    except OSError as e:
        return {"ok": False, "error": "cannot write agents.json: %s" % e}
    return {"ok": True, "agents": {k: v for k, v in out.items() if not k.startswith("_")}}


def _handle_agents_status(handler, q):
    cfg = _agents_cfg()
    try:
        lim = max(1, min(int((q.get("limit") or ["20"])[0]), 100))
    except: lim = 20
    audits = safe(lambda: system_audit_list(lim)) or {"ok": False, "entries": []}
    try:
        qb = rows_to_dicts(ro_query(BOARD_DB, "SELECT status, COUNT(*) c FROM studio_queue GROUP BY status"))
    except: qb = []
    handler._json({"ok": True, "agents": cfg, "recent_audit": audits, "queue_by_status": qb, "build": HMC_BUILD})

def _handle_agents_run(handler, body):
    try:
        data = json.loads(body.decode("utf-8")) if isinstance(body, bytes) else (json.loads(body) if body else {})
    except Exception:
        try: data = json.loads(body) if isinstance(body, str) else {}
        except: return handler._json({"ok": False, "error": "invalid json"}, 400)
    # body may be bytes already parsed as payload dict
    name = (data.get("agent") or "").strip() if isinstance(data, dict) else ""
    payload = data.get("payload") if isinstance(data, dict) else {}
    if payload is None: payload = {}
    cfg = _agents_cfg()
    if name not in cfg:
        return handler._json({"ok": False, "error": f"unknown agent '{name}'. known: {', '.join(k for k in cfg if not k.startswith('_'))}"}, 400)
    # rate limit: 1 call per 2s per agent
    now = time.time()
    last = _AGENTS_LAST.get(name, 0)
    if now - last < 2.0:
        return handler._json({"ok": False, "error": "rate_limited: изчакай 2s"}, 429)
    _AGENTS_LAST[name] = now
    spec = importlib.util.spec_from_file_location("agent_runner", str(HERE / "studio" / "agent_runner.py"))
    try:
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    except Exception as e:
        return handler._json({"ok": False, "error": f"cannot load runner: {e}"}, 500)
    try:
        res = mod.run_agent(name, payload if isinstance(payload, dict) else {})
        try: audit_log(f"agent:{name}", "run", json.dumps({"model": res.get("model"), "payload_keys": list(payload.keys())[:6] if isinstance(payload, dict) else []}, ensure_ascii=False))
        except: pass
        handler._json({"ok": True, **res})
    except Exception as e:
        try: audit_log(f"agent:{name}", "run_failed", str(e)[:500], status="FAIL")
        except: pass
        handler._json({"ok": False, "error": str(e)[:800]}, 500)
def _gateway_channel(channel):
    """Lazily import a gateway module (pure stdlib, no circular import of
    server.py). Returns the module or None for an unknown channel."""
    fname = {"telegram": "telegram_bot.py",
             "discord": "discord_notifier.py"}.get(channel)
    if not fname:
        return None
    spec = importlib.util.spec_from_file_location(
        "gw_" + channel, str(HERE / "gateway" / fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def gateway_notify(payload):
    """Route a gateway event to the REACH agent's social notifiers.
    payload: {channel: 'telegram'|'discord'|'all', message?: str,
              kit?: {term, caption, hashtags}}. Each channel is best-effort
    and never raises; a single audit row records the dispatch outcome."""
    payload = payload or {}
    channel = (payload.get("channel") or "all").lower()
    kit = payload.get("kit") or {}
    # D.2: nothing is sent outward before the same floor board_publish() uses.
    # The kit arrives without a score (Handoff Schema B makes script_score a
    # separate field, docs/protocol/INTER_AGENT_COMMUNICATION.md:40-48), so an
    # absent score is a DRAFT and is refused rather than guessed.
    gate_raw = next((v for v in (payload.get("script_score"), payload.get("score"),
                                 kit.get("script_score"), kit.get("score"))
                     if v is not None), None)
    if not _publish_gate_ok(gate_raw):
        return {"ok": False, "error": "gate 4.2 not met"}
    results, audited = {}, False

    if channel in ("discord", "all"):
        m = _gateway_channel("discord")
        try:
            results["discord"] = m.send_kit(
                kit.get("term"), kit.get("caption"), kit.get("hashtags"))
            audited = True
        except Exception as exc:
            results["discord"] = {"ok": False,
                                  "error": "%s: %s" % (type(exc).__name__, exc)}
    if channel in ("telegram", "all"):
        m = _gateway_channel("telegram")
        try:
            if kit:
                results["telegram"] = m.send_kit(
                    kit.get("term"), kit.get("caption"), kit.get("hashtags"))
            else:
                results["telegram"] = m.send_message(payload.get("message") or "")
            audited = True
        except Exception as exc:
            results["telegram"] = {"ok": False,
                                   "error": "%s: %s" % (type(exc).__name__, exc)}

    if not results:
        return {"ok": False, "channel": channel,
                "error": "unknown channel: %r" % channel}
    ok = all(r.get("ok") for r in results.values())
    if audited:
        audit_log("gateway", "notify",
                  details=json.dumps({"channel": channel, "results": results},
                                     ensure_ascii=False),
                  status="SUCCESS" if ok else "FAIL")
    return {"ok": ok, "channel": channel, "results": results}



def trends_list():
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        con.row_factory = sqlite3.Row
        try:
            # perf: cap full-table scan (68 rows today). See board_list note.
            rows = rows_to_dicts(con.execute(
                "SELECT * FROM trends ORDER BY captured_at DESC LIMIT 500"))
        finally:
            con.close()
    out = []
    for r in rows:
        try:
            r["terms"] = json.loads(r.pop("terms_json") or "[]")
        except (ValueError, TypeError):
            r["terms"] = []
        out.append(r)
    # C1: one pass over the window (rows arrive DESC), then index in Python -
    # per-term volume series, chronological, at most the last 7 snapshots,
    # attached to every term dict. A term with no numeric history gets [].
    series = {}
    for snap in reversed(out):
        for t in snap["terms"]:
            if not isinstance(t, dict):
                continue
            key = str(t.get("term") or "").strip()
            if not key:
                continue
            try:
                v = float(t.get("volume"))
            except (TypeError, ValueError):
                continue
            series.setdefault(key, []).append(v)
    for snap in out:
        for t in snap["terms"]:
            if isinstance(t, dict):
                key = str(t.get("term") or "").strip()
                t["sparkline"] = list(series.get(key, []))[-7:]
    return out


def _router_call(payload, timeout=90):
    """Call OmniRoute /chat/completions. Mirrors loop.py's transport so the
    vision ingest speaks the same dialect the writer/critic already use.

    The router answers with an SSE stream even when stream is not requested,
    so a plain json.loads() on the body raises JSONDecodeError (verified
    13.08.2026). Token counts ride in `: x-omniroute-tokens-*` comment lines;
    the resolved model in `: x-omniroute-model=`.

    2026-08-16: if OmniRoute itself isn't listening (WinError 10061 /
    ECONNREFUSED), retries once directly against FALLBACK_BASE instead of
    letting the round abort at 0. A router that IS reachable but answers with

    2026-09-03: when the saved provider is `auto` (or unset), this function
    now tries FALLBACK_BASE (OpenRouter) FIRST, then OmniRoute. The reverse
    of the pre-09.03 order. Rationale: free `minimax/*` and similar models
    are OpenRouter-only (see loop.py:92), so starting on OpenRouter avoids a
    guaranteed 404 from OmniRoute. When the saved provider is `omniroute`,
    the order is preserved (OmniRoute first, OpenRouter fallback) - that is
    what the operator chose. When the saved provider is `openrouter`, the
    call goes straight to OpenRouter (the omni path is only used as a last
    resort if OpenRouter is unreachable).
    an HTTP error, a timeout, or garbage is a real failure and is raised as
    before - only "nothing is listening on that port" triggers the fallback.

    2026-09-03: an HTTP 404 from OmniRoute (model not found, e.g. `minimax/*`
    free models that OmniRoute doesn't proxy - per the comment at loop.py:92)
    is now also a fallback trigger. The fallback's caller distinguishes
    "router unreachable" from "router reachable but unknown model" only
    downstream; the audit log records the reason so it stays diagnosable.
    """
    primary, secondary = _router_pair()
    try:
        return _router_call_once(primary, payload, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        reason = "HTTP 404 model not found"
        return _router_fallback_to(primary, secondary, payload, timeout, reason)
    except urllib.error.URLError as exc:
        if not _is_router_unreachable(exc):
            raise
        reason = str(getattr(exc, "reason", exc))
        return _router_fallback_to(primary, secondary, payload, timeout, reason)


def _router_pair():
    """Return (primary, secondary) base URLs for the current saved provider.
    provider == "auto" (or unset):                OpenRouter first, OmniRoute second.
    provider == "openrouter-omniroute":          OpenRouter first, OmniRoute second.
    provider == "omniroute-openrouter":          OmniRoute first, OpenRouter second.
    provider == "omniroute":                     OmniRoute first, OpenRouter second.
    provider == "openrouter":                    OpenRouter first, OmniRoute second.

    Note: `omniroute` and `omniroute-openrouter` produce the same pair (OmniRoute
    first); the difference is operator intent - `omniroute` means "I want the
    local router", `omniroute-openrouter` means "try local first, but fall back
    to OpenRouter if it fails". The intent surfaces in the saved config and in
    the dashboard display, not in transport behaviour.
    """
    try:
        provider = (model_config_read().get("provider") or "auto").strip()
    except Exception:
        provider = "auto"
    if provider in ("omniroute", "omniroute-openrouter"):
        return ROUTER_BASE, FALLBACK_BASE
    # "auto", "openrouter", "openrouter-omniroute" all try OpenRouter first
    return FALLBACK_BASE, ROUTER_BASE


def _router_fallback_to(primary, secondary, payload, timeout, reason):
    """Try `secondary` once after `primary` failed. Returns the same shape as
    _router_call_once. Logs the reason in the audit log so an operator can
    tell "router unreachable" from "404 model not found" from "no key"."""
    fallback_key = (os.environ.get(FALLBACK_KEY_ENV)
                    or os.environ.get("OMNIROUTE_API_KEY", ""))
    if not fallback_key:
        audit_log(
            "router", "router_fallback_skipped_no_key",
            json.dumps({"from": primary, "to": secondary, "reason": reason},
                       ensure_ascii=False),
            status="WARN")
        raise
    audit_log(
        "router", "router_fallback_used",
        json.dumps({"from": primary, "to": secondary, "reason": reason},
                   ensure_ascii=False),
        status="FALLBACK")
    return _router_call_once(secondary, payload, timeout)


def _router_call_once(base, payload, timeout, key=None, extra_headers=None):
    """Single attempt against `base` - no fallback/retry logic here, that
    lives in _router_call. Kept separate so the SSE-vs-JSON response parsing
    (identical for OmniRoute and an OpenAI-compatible fallback base) isn't
    duplicated between the primary and fallback paths.

    `key`/`extra_headers` are passed only by callers that bind a provider
    explicitly (e.g. promptor's OpenCode Go): the default None keeps the
    historical base-to-credential mapping for every existing caller."""
    if key is None:
        if base == ROUTER_BASE:
            key = os.environ.get("OMNIROUTE_API_KEY", os.environ.get("OMNI_API_KEY", ""))
        else:
            key = os.environ.get(FALLBACK_KEY_ENV,
                                  os.environ.get("OMNIROUTE_API_KEY", ""))
    headers = {"Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    if key:
        headers["Authorization"] = "Bearer " + key
    url = base.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                  headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")

    # Reassemble from an SSE stream if the router streamed without being asked.
    if raw.lstrip().startswith("data:"):
        merged, usage, finish = [], {}, ""
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("data: "):
                d = line[6:]
                if d in ("[DONE]", ""):
                    continue
                try:
                    obj = json.loads(d)
                except ValueError:
                    continue
                for ch in obj.get("choices", []):
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        merged.append(piece)
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
                if obj.get("usage"):
                    usage.update(obj["usage"])
            elif line.startswith(": x-omniroute-tokens-"):
                k, v = line.split("=", 1)
                usage[k.split("-")[-1]] = v
        return {"choices": [{"message": {"content": "".join(merged)},
                             "finish_reason": finish}],
                "usage": usage}
    return json.loads(raw)


# Калибриран 13.08.2026 срещу реални TikTok скрийншоти. auto/vision резолвва в
# този рутер до openai/gpt-oss-120b — ТЕКСТОВ модел, който не вижда пиксели
# („I can't see the screenshot", tokens-in ~491). gemini/gemini-3.5-flash подава
# изображението (tokens-in ~1501) и чете числата коректно.
# Промптът Е ОРИГИНАЛНИЯТ: всяко „изостряне" срещу UI боклука регресира
# cap/creators/related (A/B на shot3, 13.08) — по-малкото е повече. UI боклукът
# се решава от прегледа преди запис, не от промпта.
TRENDS_VISION_MODEL = os.environ.get("HMC_TRENDS_VISION_MODEL", "gemini/gemini-3.5-flash")

# Входна порта: минималните input-токени, под които смятаме, че изображението не
# е стигнало до модела (рутерът го изпуска интермитентно). Geminото дава 1500-1580.
# Под този праг не пазим извличането — retry.
TRENDS_MIN_TOKENS = 1000
# Колко пъти да се повтори ingest при транзиентен таймаут / изпуснати пиксели.
TRENDS_MAX_RETRIES = 3

# 2026-08-16: Vision OCR isolation. A dedicated, bounded thread pool separate
# from the studio generator/evaluator loop (_queue_worker / studio_start) so a
# stuck or slow OCR call can never compete with, or be blocked by, script
# generation, and so multiple screenshots in one bulk upload process in
# PARALLEL instead of one at a time. OCR_IMAGE_TIMEOUT is a hard per-attempt
# cap on the router call for a single image; a timeout is NOT retried -- the
# image is skipped immediately so one bad screenshot can't hold up the batch.
OCR_IMAGE_TIMEOUT = 15
_OCR_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=3, thread_name_prefix="ocr-vision")

# Жив статус на последния ingest — за polling от UI (/api/trends/status).
# state: idle | pending | review | done (виж думче-коментара по-долу).
TRN_LIVE = {"state": "idle", "ok": None, "error": None, "id": None,
            "terms": [], "attempts": None, "input_tokens": None, "source": None}


def _trends_store(terms_out, source, captured_at=None):
    """Запис на trends snapshot. Ползва се и от директния път, и от confirm.
    (би заради и двамата, за да е единствен източник на истината.)"""
    ts = captured_at or dt.datetime.now().isoformat(timespec="seconds")
    tid = uuid.uuid4().hex
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute(
                "INSERT INTO trends (id, captured_at, source, terms_json) VALUES (?,?,?,?)",
                (tid, ts, (source or "suggested")[:40], json.dumps(terms_out, ensure_ascii=False)))
            con.commit()
        finally:
            con.close()
    return tid


def trends_status():
    """Кратък изход на последния vision-ingest за polling (не изтича голямо)."""
    out = dict(TRN_LIVE)
    # 2026-09-01: queue provenance, така Trends UI да покаже кой trend-термин е
    # стартирал последния Studio-прогон и какъв е статусът му - без ново табло,
    # само чете вече наличния queue_status().
    try:
        qs = queue_status()
    except Exception:
        qs = {}
    cur = qs.get("current") or {}
    out["queue"] = {
        "running": bool(qs.get("running")),
        "pending_count": qs.get("pending_count", 0),
        "current_topic": cur.get("topic"),
        "started_at": qs.get("started_at"),
    }
    return out


def trends_confirm():
    """Потвърди review-кандидата: запиши неговите terms в DB."""
    if TRN_LIVE.get("state") != "review" or not TRN_LIVE.get("terms"):
        return {"ok": False, "error": "no pending review"}
    terms_src = list(TRN_LIVE["terms"])
    src = TRN_LIVE.get("source") or "suggested"
    tid = _trends_store(terms_src, src)
    TRN_LIVE.update(state="done", ok=True, error=None, id=tid)
    return {"ok": True, "id": tid, "terms": terms_src, "source": src}


def trends_discard():
    """Изхвър review-кандата без запис."""
    TRN_LIVE.update(state="idle", ok=None, error=None, id=None, terms=[],
                    attempts=None, input_tokens=None, source=None)
    return {"ok": True}


def trends_use(term, keyword_cluster=None):
    """Добави избран trend-термин директно в Studio-опашката (/api/trends/use).

    Дубликат-проверка срещу чакащите теми (+ текущата в изпълнение). Връща
    {status: added|exists|error, term}. „Използвай" в Trends таба се обвързва
    с този endpoint вместо само да пълни полето на брифа.
    """
    term = (term or "").strip()
    if not term:
        return {"status": "error", "term": "", "error": "empty term"}
    # Чувствителността е case-insensitive — едни и същи думи, различен регистър,
    # не трябва да създават дубликати в опашката.
    folded = term.casefold()
    # 2026-08-16: the queue is DB-backed now (board.db.studio_queue), so the
    # dup-check reads pending+processing rows instead of the old in-memory
    # _queue["items"] - otherwise a pending item would silently survive a
    # restart without being de-duplicated against.
    with _queue_lock:
        existing = [str(r["topic"]) for r in _q_query(
            "SELECT topic FROM studio_queue WHERE status IN ('pending','processing')")]
        cur = (_queue.get("current") or {}) or {}
        if cur.get("topic"):
            existing.append(str(cur["topic"]))
        if folded in [str(t).casefold() for t in existing]:
            return {"status": "exists", "term": term}
    # 2026-08-22: derive the LSI cluster from the term's own ingested 'related'
    # terms when the caller (the Trends tab 'Use' button) doesn't pass one
    # explicitly - previously this was always None in practice, so the cluster
    # never reached the Writer for manually-copied trends either.
    cluster = keyword_cluster or _trend_related_for(term) or None
    r = queue_start({"topics": [term], "retries": 1,
                     "keyword_cluster": cluster})
    if not r.get("ok"):
        return {"status": "error", "term": term, "error": r.get("error")}
    return {"status": "added", "term": term,
            "queue_id": (r.get("queue_ids") or [None])[0]}


def _msg_text(r):
    try:
        c = (r.get("choices") or [{}])[0].get("message", {}).get("content", "")
        if isinstance(c, list):
            return "".join(p.get("text", "") for p in c if isinstance(p, dict))
        return c or ""
    except Exception:
        return ""


def chat_list(limit=100):
    """Latest `limit` chat rows in chronological order.

    2026-08-19: this used to be ORDER BY created_at ASC LIMIT ?, which returns
    the FIRST (oldest) N messages. As the chat table grows past the limit, the
    dashboard stopped showing new messages at all and chat_send() fed the model
    the oldest 20 turns as context instead of the newest. DESC LIMIT + reverse
    gives the newest N, still oldest-first for rendering."""
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        limit = 100
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            rows = [dict(zip(["id", "role", "text", "model", "created_at"], r))
                    for r in con.execute(
                        "SELECT id, role, text, model, created_at FROM chat "
                        "ORDER BY created_at DESC, id DESC LIMIT ?", (limit,))]
        finally:
            con.close()
    rows.reverse()
    return rows


def chat_send(payload):
    text = (payload.get("text") or "").strip() if isinstance(payload, dict) else ""
    if not text:
        return {"ok": False, "error": "text is empty"}
    text = text[:8000]  # same input cap as board notes / queue topics
    model = ((payload.get("model") or "").strip()
             or model_config_read().get("writer")
             or "deepseek/deepseek-v4-flash-0731")
    ts = dt.datetime.now().isoformat(timespec="seconds")
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("INSERT INTO chat (id, role, text, model, created_at) "
                        "VALUES (?,?,?,?,?)", (uuid.uuid4().hex, "user", text, model, ts))
            con.commit()
        finally:
            con.close()
    # историята (последните 20) като контекст; role 'agent' -> 'assistant'
    hist = chat_list(limit=20)
    msgs = [{"role": ("assistant" if m["role"] == "agent" else "user"),
             "content": m["text"]} for m in hist[-20:]]
    try:
        r = _router_call({"model": model, "messages": msgs}, timeout=90)
        reply = _msg_text(r).strip()
        err = None
    except Exception as exc:
        reply, err = "", str(exc)
    if not reply:
        return {"ok": False, "error": err or "empty reply", "reply": ""}
    # 2026-08-19: a fresh timestamp for the reply. Both sides used to share the
    # request's `ts`, so question and answer had identical created_at and the
    # ordering between them was undefined (chat_list now breaks ties by id, but
    # distinct times are the honest record).
    reply_ts = dt.datetime.now().isoformat(timespec="seconds")
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("INSERT INTO chat (id, role, text, model, created_at) "
                        "VALUES (?,?,?,?,?)", (uuid.uuid4().hex, "agent", reply, model, reply_ts))
            con.commit()
        finally:
            con.close()
    return {"ok": True, "reply": reply, "model": model}


# 2026-08-22: autosuggest-clause added after real ingests showed the model
# splitting a typeahead dropdown into N independent terms (each with an
# invented volume/growth) instead of 1 seed term + related[] - the whole
# point of that screen for the LSI cluster. Also tightened the null rule:
# real captures showed suspiciously uniform growth_pct across "related"-style
# suggestions (190-200% band), consistent with the model inventing plausible
# numbers for a screen that shows none rather than admitting null.
TRENDS_VISION_PROMPT = (
    "Ти разчиташ скрийншот от TikTok Creator Search Insights и връщаш САМО валиден "
    "JSON с ключ \"terms\" - масив от обекти с полета: term (string), "
    "volume (int, в бройки, не '47.6K'), growth_pct (number), growth_capped (bool, "
    "true когато пише '1000%+'), creators (int), related (масив от string). "
    "\n\n"
    "Специален случай - екран за търсене с падащо меню от предложения (написан "
    "текст в полето за търсене + списък предложения под него, БЕЗ отделни числа "
    "до всяко предложение): върни ТОЧНО един term обект - term е написаният "
    "текст, related е списъкът от предложения по реда им на екрана, "
    "volume/growth_pct/creators остават null. Не създавай отделен term ред за "
    "всяко предложение - те не са самостоятелни засечени термини, а "
    "auto-suggest на един seed термин.\n\n"
    "Втори специален случай - екран за детайли на тема (topic_detail: голямо "
    "заглавие на темата отгоре, евентуално ред 'X създатели също публикуват по "
    "тази тема', после 'популярност при търсене' с число и растеж, графика, "
    "после секция 'Свързани видеа' с миниатюри и брой лайкове, после секция "
    "'Разгледайте още теми'/'Прегледайте още теми' със списък от други имена "
    "на теми, всяко със собствени числа): върни ЕДИН term обект - term е "
    "голямото заглавие, volume/growth_pct са от 'популярност при търсене', "
    "creators е числото от 'X създатели' (null ако редът липсва), related е "
    "СПИСЪКЪТ ОТ ИМЕНА от 'Разгледайте още теми' (само имената, без техните "
    "собствени числа - тези не влизат в този term обект). Секцията 'Свързани "
    "видеа' НЕ участва в related - това са видеа с лайкове, не термини за "
    "търсене, не ги бъркай.\n\n"
    "Ако някоя цифра не се чете ИЛИ просто не е показана на екрана, остави "
    "null - никога не гадай правдоподобна стойност, за да запълниш полето. "
    "Не добавяй друг текст извън JSON-а."
)


TRN_UPLOAD_DIR = HERE / "uploads" / "trends"
# 2026-08-16: uploads persisted to disk SYNCHRONOUSLY in the API handler,
# before the vision worker touches them. A client drop mid-batch therefore
# never loses the file, and the model work happens purely in a background
# thread, so no API response ever blocks on the router.


def _persist_trend_uploads(images):
    """Decode + atomically write each base64 screenshot to disk immediately
    (runs in the request handler, not the worker thread). Returns a list of
    (orig_index, path) for every image that landed on disk."""
    try:
        TRN_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    out = []
    for idx, ent in enumerate(images or []):
        ent = ent or {}
        data = ent.get("data") or ent.get("image")
        if not data:
            continue
        fname = str(ent.get("filename") or "screenshot.png")
        base = fname.replace("\\", "/").rsplit("/", 1)[-1]
        safe = "".join(c for c in base if c.isalnum() or c in "._-")[:60] or "shot"
        try:
            raw = base64.b64decode(data)
        except Exception as exc:
            audit_log("trends_upload", "b64_decode_error",
                      details="%s: %s" % (fname, exc), status="FAILED")
            continue
        path = TRN_UPLOAD_DIR / ("%s_%s" % (dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f"), safe))
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, path)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            continue
        out.append((idx, path))
    return out


def _parse_vision_json(raw_text):
    """Robustly parse a Vision OCR response string into a {"terms": [...]} dict.

    Never raises on malformed input -- always returns a dict whose "terms" is a
    list (may be empty). The vision model freely wraps the term list in markdown
    fences, trailing prose, a bare array, or the {"terms": [...]} object, so we
    try the cleanest parse first and only fall back to raw regex term
    extraction as a last resort. This prevents a JSONDecodeError from killing
    the ingest worker mid-job.
    """
    def _terms_of(obj):
        if isinstance(obj, dict):
            t = obj.get("terms")
            return t if isinstance(t, list) else []
        if isinstance(obj, list):
            return obj
        return []

    if not isinstance(raw_text, str) or not raw_text.strip():
        return {"terms": []}

    # 1) Strip a markdown fenced block (```json ... ``` or ``` ... ```):
    #    prefer the text INSIDE the fences over the whole response body.
    t = raw_text.strip()
    fence = re.search(r"```(?:json)?[ \t]*\n?(.*?)```", t, re.DOTALL)
    if fence:
        t = fence.group(1).strip()

    # 2) Try the whole (fence-stripped) text as one JSON document.
    try:
        return {"terms": _terms_of(json.loads(t))}
    except (ValueError, TypeError):
        pass

    # 3) Extract the array payload directly (covers trailing prose, wrappers,
    #    and a bare "[...]" term list with no {"terms": ...} envelope).
    m = re.search(r"\[.*\]", t, re.DOTALL)
    if m:
        try:
            return {"terms": _terms_of(json.loads(m.group(0)))}
        except (ValueError, TypeError):
            pass

    # 4) Last resort: pull standalone {term: ...} objects out of the raw text.
    terms = []
    for objm in re.finditer(r"\{[^{}]*\}", t, re.DOTALL):
        try:
            obj = json.loads(objm.group(0))
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and obj.get("term"):
            terms.append(obj)
            if len(terms) >= 100:
                break
    return {"terms": terms}


def _sniff_image_mime(raw):
    """Detect the real image MIME from magic bytes so the vision data URI declares
    the format the bytes actually are.

    _persist_trend_uploads stores raw upload bytes as-is under a filename that
    almost always carries the frontend default `screenshot.png` -- regardless of
    whether the client actually sent a JPEG (all 48 real uploads on disk are
    image/jpeg). _ocr_process_one used to hardcode `data:image/png;base64,`, so
    every JPEG/WebP/HEIC screenshot went to the gemini router declared as PNG and
    came back HTTP 400 Bad Request (image media type mismatch). Fallback stays
    image/png so the proven all-PNG path is byte-for-byte unchanged.
    """
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:4] == b"GIF8":
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:2] == b"BM":
        return "image/bmp"
    if raw[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1"):
        return "image/heic"
    return "image/png"


def _ocr_process_one(path):
    """Run OCR for a SINGLE screenshot, entirely self-contained so it can be
    submitted to _OCR_EXECUTOR and run concurrently with other images.

    Non-timeout errors (malformed JSON, no usable terms, transport hiccups)
    still get up to TRENDS_MAX_RETRIES attempts, same as before 2026-08-16.
    A router-call TIMEOUT is different: OCR_IMAGE_TIMEOUT (15s) is a hard cap,
    and hitting it is NOT retried -- the image is skipped immediately so one
    slow/hung screenshot can never hold up the rest of a batch.

    Returns (terms_out, attempt_used_or_None, input_tokens, error_or_None)."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [], None, None, "%s: %s" % (path.name, exc)
    # Declare the REAL image MIME (sniffed from magic bytes) instead of a
    # hardcoded image/png -- JPEG/WebP/HEIC uploads were declared as PNG and
    # rejected by gemini with HTTP 400 Bad Request (image media type mismatch).
    data_url = "data:%s;base64,%s" % (_sniff_image_mime(raw),
                                      base64.b64encode(raw).decode("ascii"))
    last_err = "unknown"
    for attempt in range(1, TRENDS_MAX_RETRIES + 1):
        body = {
            "model": TRENDS_VISION_MODEL,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": TRENDS_VISION_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }],
            "temperature": 0.0,
            "max_tokens": 4000,
        }
        try:
            data = _router_call(body, timeout=OCR_IMAGE_TIMEOUT)
        except TimeoutError as exc:
            # Hard cap hit -- skip now, do not retry (2026-08-16 OCR isolation).
            return [], None, None, ("%s: timeout after %ss: %s"
                                    % (path.name, OCR_IMAGE_TIMEOUT, exc))
        except (ValueError, OSError) as exc:
            # ValueError catches json.JSONDecodeError from _router_call's
            # own json.loads(raw) on the router's response ENVELOPE (a
            # truncated/non-JSON/HTML body) -- distinct from the vision
            # model's own malformed JSON content, which _parse_vision_json
            # below already tolerates. Before this, an envelope-level
            # JSONDecodeError was uncaught here and escaped the retry loop,
            # aborting the whole batch job on one bad router response
            # instead of retrying like TimeoutError. OSError covers
            # urllib.error.URLError/HTTPError transport failures the same way.
            last_err = "%s: %s" % (type(exc).__name__, exc)
            time.sleep(min(1.5 * (2 ** (attempt - 1)), 30.0))
            continue
        content = ""
        for ch in (data.get("choices") or []):
            content += (ch.get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        raw_pin = usage.get("in") or usage.get("prompt_tokens")
        try:
            pin = int(raw_pin) if raw_pin not in (None, "") else None
        except (TypeError, ValueError):
            pin = None
        # OCR token gate removed: all image payloads pass straight to
        # Vision OCR processing regardless of reported tokens-in.
        parsed = _parse_vision_json(content)
        terms_out = parsed.get("terms") if isinstance(parsed, dict) else []
        if not isinstance(terms_out, list):
            terms_out = []
        terms_out = terms_out[:100]
        usable = [t for t in terms_out if (t or {}).get("term")]
        if not usable:
            last_err = ("unsupported screen or image unclear - no terms "
                        "extracted (tokens-in=%s)" % pin)
            continue
        has_number = any(
            u.get("volume") is not None or u.get("growth_pct") is not None
            or u.get("creators") is not None for u in usable)
        if not has_number:
            last_err = ("unsupported screen - all rows have null metrics "
                        "(tokens-in=%s)" % pin)
            continue
        return terms_out, attempt, pin, None
    return [], None, None, ("%s: all %d attempts failed: %s"
                            % (path.name, TRENDS_MAX_RETRIES, last_err))


def _trends_vision_job(paths, source, auto_store=False):
    """Process persisted screenshot files through the vision model.

    2026-08-16: dispatches every image to the dedicated _OCR_EXECUTOR pool
    (isolated from the studio generator/evaluator loop's threads/locks) and
    processes them in PARALLEL, bounded by the pool's worker count, instead
    of one at a time on a single background thread. Still runs on its own
    background thread relative to the API/UI thread (caller starts this via
    threading.Thread), same as before.

    auto_store=False (single /api/trends/ingest): the extracted terms go to
    the human-review slot (TRN_LIVE=review) and the job stops.
    auto_store=True (bulk /api/trends/upload): every successful image is
    stored directly and the job reports a small aggregate via TRN_LIVE."""
    stored_terms = []
    failures = []
    try:
        futures = {_OCR_EXECUTOR.submit(_ocr_process_one, p): p for p in paths}
        for fut in concurrent.futures.as_completed(futures):
            path = futures[fut]
            try:
                terms_out, attempt_used, input_tokens, err = fut.result()
            except Exception as exc:  # noqa: BLE001 - a worker must never sink the batch
                terms_out, attempt_used, input_tokens = [], None, None
                err = "%s: %s" % (type(exc).__name__, exc)
            if attempt_used is None:
                failures.append(err or ("%s: unknown failure" % path.name))
                continue
            if auto_store:
                _trends_store(terms_out, source)
                stored_terms.extend(terms_out)
            else:
                TRN_LIVE.update(state="review", ok=True, error=None, id=None,
                                terms=terms_out, attempts=attempt_used,
                                input_tokens=input_tokens, source=source)
                return
        if auto_store:
            if stored_terms:
                TRN_LIVE.update(state="done", ok=True, error=None,
                                terms=stored_terms, attempts=None,
                                input_tokens=None, source=source)
            else:
                TRN_LIVE.update(state="idle", ok=False,
                                error="no terms extracted across %d image(s)%s"
                                      % (len(paths), ("; " + failures[0]) if failures else ""))
        else:
            if failures:
                TRN_LIVE.update(state="idle", ok=False, error=failures[0])
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI, not silent
        TRN_LIVE.update(state="idle", ok=False,
                        error="%s: %s" % (type(exc).__name__, exc))


def trends_ingest(payload):
    """Single-image vision ingest (legacy /api/trends/ingest path).

    The base64 image is persisted to disk SYNCHRONOUSLY before the worker
    thread starts, so a client drop never loses the upload; the vision work
    then runs on a background thread and the API response returns now."""
    source = (payload.get("source") or "suggested")[:40]
    now = dt.datetime.now().isoformat(timespec="seconds")
    terms = payload.get("terms")
    if isinstance(terms, list) and not payload.get("image"):
        terms = terms[:100]
    if not payload.get("image"):
        if not terms:
            return {"ok": False, "error": "no image and no terms"}
        tid = _trends_store(terms, source, now)
        return {"ok": True, "id": tid, "terms": terms}
    img = str(payload["image"])[:20000000]
    paths = _persist_trend_uploads(
        [{"data": img, "filename": payload.get("filename")}])
    if not paths:
        return {"ok": False, "error": "image could not be persisted"}
    TRN_LIVE.update(state="pending", ok=False, error=None, id=None,
                    terms=[], attempts=None, input_tokens=None, source=source)
    threading.Thread(target=_trends_vision_job,
                     args=([p for _, p in paths], source, False),
                     daemon=True).start()
    return {"ok": True, "pending": True, "terms": [], "error": None}


def trends_upload(payload):
    """Bulk OCR/vision upload (/api/trends/upload). Every base64 image is
    persisted to disk synchronously before any model work, then dispatched to
    the dedicated _OCR_EXECUTOR pool, which processes them in PARALLEL
    (bounded by the pool's worker count) on a background thread. Returns
    immediately with {ok, pending, uploaded} so a batch POST never blocks the
    API response and a client drop is harmless."""
    source = (payload.get("source") or "suggested")[:40]
    if isinstance(payload.get("images"), list):
        images = payload["images"][:50]
    elif payload.get("image"):
        images = [{"data": payload.get("image"),
                   "filename": payload.get("filename")}]
    else:
        return {"ok": False, "error": "no images"}
    paths = _persist_trend_uploads(images)
    if not paths:
        return {"ok": False, "error": "no image could be persisted"}
    TRN_LIVE.update({"state": "pending", "ok": False, "error": None, "id": None,
                     "terms": [], "attempts": None, "input_tokens": None,
                     "source": source})
    threading.Thread(target=_trends_vision_job,
                     args=([p for _, p in paths], source, True),
                     daemon=True).start()
    return {"ok": True, "pending": True, "uploaded": len(paths),
            "terms": [], "error": None}
def board_list():
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        con.row_factory = sqlite3.Row
        try:
            # perf: cap full-table scan (54 rows today); payload + latency
            # stay flat as the board grows. 500 >> any real board, no behavior change.
            rows = rows_to_dicts(con.execute(
                "SELECT * FROM tasks ORDER BY "
                "CASE status WHEN 'pending' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, "
                "created_at DESC LIMIT 500"))
            # C3 contract: every task carries due_at (null until something
            # writes one), even if board_init() has not run yet.
            for r in rows:
                r.setdefault("due_at", None)
            return rows
        finally:
            con.close()


def board_create(payload):
    now = dt.datetime.now().isoformat(timespec="seconds")
    tid = uuid.uuid4().hex
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute(
                "INSERT INTO tasks (id,title,status,priority,notes,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (tid, (payload.get("title") or "Untitled").strip()[:300],
                 payload.get("status") or "pending",
                 payload.get("priority") or "medium",
                 (payload.get("notes") or "")[:2000], now))
            con.commit()
        finally:
            con.close()
    return {"ok": True, "id": tid}


# 2026-09-30 (payload-v2): due_at setter for the Tasks countdown (index.html
# dueCell has rendered due_at for a while, but nothing could write it).
# Contract with MOD-004: {"id":..., "due_at":"YYYY-MM-DD HH:MM:SS"} -> set;
# empty/absent due_at -> NULL (clears the countdown). Format is validated
# BEFORE the id lookup, so a malformed payload is rejected independently of
# row state; an unknown id is a 404. One audit row on success only - the
# failure paths mutate nothing, which keeps the scratch smoke write-free.
_DUE_FMT = "%Y-%m-%d %H:%M:%S"
_DUE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$")


def board_set_due(tid, due_at):
    tid = tid.strip() if isinstance(tid, str) else ""
    if not tid:
        return {"ok": False, "error": "no id"}, 400
    if due_at in (None, ""):
        val = None
    else:
        val = str(due_at).strip()
        if not _DUE_RE.match(val):
            return {"ok": False,
                    "error": "bad due_at (expected YYYY-MM-DD HH:MM:SS)"}, 400
        try:
            dt.datetime.strptime(val, _DUE_FMT)
        except ValueError:
            return {"ok": False, "error": "bad due_at (not a real date)"}, 400
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            found = con.execute("SELECT 1 FROM tasks WHERE id=?",
                                (tid,)).fetchone()
            if not found:
                return {"ok": False, "error": "not found"}, 404
            con.execute(
                "UPDATE tasks SET due_at=?, updated_at=? WHERE id=?",
                (val, dt.datetime.now().isoformat(timespec="seconds"), tid))
            con.commit()
        finally:
            con.close()
    audit_log("dashboard", "task_due_set",
              details="%s due_at=%s" % (tid, val), status="SUCCESS")
    return {"ok": True, "id": tid, "due_at": val}, 200



def board_update(tid, payload):
    fields, values = [], []
    if not isinstance(payload, dict):
        return {"ok": False, "error": "no fields"}
    for k in ("title", "status", "priority", "notes"):
        if k in payload:
            v = payload[k]
            # Same bounds as board_create()/board_bulk(): uncapped values
            # otherwise bloat the tasks table, and arbitrary status/priority
            # strings break the dashboard's ORDER BY CASE grouping.
            if k == "title":
                v = str(v or "")[:300]
            elif k == "notes":
                v = str(v or "")[:2000]
            elif k == "status":
                if v not in ("pending", "in_progress", "done"):
                    return {"ok": False, "error": "bad status"}
            elif k == "priority":
                if v not in ("high", "medium", "low"):
                    return {"ok": False, "error": "bad priority"}
            fields.append("%s=?" % k)
            values.append(v)
    if not fields:
        return {"ok": False, "error": "no fields"}
    fields.append("updated_at=?")
    values.append(dt.datetime.now().isoformat(timespec="seconds"))
    values.append(tid)
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("UPDATE tasks SET %s WHERE id=?" % ",".join(fields), values)
            con.commit()
        finally:
            con.close()
    return {"ok": True}


def board_delete(tid):
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("DELETE FROM tasks WHERE id=?", (tid,))
            con.commit()
        finally:
            con.close()
    return {"ok": True}


# 2026-08-22: median of the 14 real creators readings in board.db.trends at
# the time this was measured (sorted: 40, 50, 535, 535, 559, 1030, 1100,
# 7730x4, 9900, 17300x2). Stand-in for an unknown creators count so a missing
# OCR field doesn't blow the score off the primary formula's scale - see the
# bug note below. Small sample; recalibrate as more real ingests land.
_DEFAULT_CREATORS = 4415.0


def _potential_score(vol, creators, growth_pct):
    """Opportunity metric for a trend term: (search_volume / creators) *
    (1 + growth_pct / 100) - high search volume shared by few creators, with
    rising growth, signals an untouched, promising niche.

    When creators is missing (null / non-numeric / <=0 - an OCR/ingest gap,
    not a genuine zero), substitutes _DEFAULT_CREATORS so the term still
    ranks on the SAME scale as fully-known terms instead of the old
    `volume * growth_pct` fallback, which put scores 5-6 orders of magnitude
    above the primary formula (e.g. 914 862 000 vs a real max of 2 362) -
    since creators is null on ~95% of ingested rows, that fallback WAS the
    ranking in practice, and it rewarded raw volume, the opposite of the
    'untouched niche' the metric claims to measure. True garbage (zero
    volume) still returns 0.0."""
    try:
        v = float(vol or 0); c = float(creators or 0); g = float(growth_pct or 0)
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 0.0
    c_eff = c if c > 0 else _DEFAULT_CREATORS
    return round((v / c_eff) * (1 + g / 100.0), 2)



def _trend_potential_for_topic(topic):
    """Best potential score across all ingested trend snapshots for `topic`
    (case-insensitive term match). Returns 0.0 when the topic did not originate
    from a trend, so unrelated Studio runs card VEO prompts with a neutral score."""
    folded = (topic or "").strip().casefold()
    if not folded:
        return 0.0
    best = 0.0
    rows = None
    try:
        with _board_lock:
            con = sqlite3.connect(str(BOARD_DB), timeout=20)
            try:
                rows = con.execute("SELECT terms_json FROM trends").fetchall()
            finally:
                con.close()
    except Exception:  # noqa: BLE001 - best-effort, never break carding
        return 0.0
    for (tj,) in (rows or []):
        try:
            terms = json.loads(tj or "[]")
        except (ValueError, TypeError):
            continue
        if not isinstance(terms, list):
            continue
        for t in terms:
            if str((t or {}).get("term") or "").strip().casefold() == folded:
                s = _potential_score(t.get("volume"), t.get("creators"),
                                     t.get("growth_pct"))
                if s > best:
                    best = s
    return best


def _trend_related_for(term):
    """Comma-joined 'related' auto-suggest terms (OCR field, see
    TRENDS_VISION_PROMPT) for the best-volume ingested snapshot match of
    `term` (case-insensitive). '' when the term never came from a trend
    snapshot or carries no related terms.

    2026-08-22: this is the missing link for HMC_KEYWORD_CLUSTER. The LSI
    mandate in loop.py::writer_system() (added 16.08) has always been fully
    wired to consume it - nothing ever called queue_start()/trends_use() with
    a real value, so keyword_cluster sat at 0/68 populated in studio_queue.
    The 'related' terms were sitting unused in board.db.trends the whole
    time; this just reads them back out at queue-time instead of adding a
    new field."""
    folded = (term or "").strip().casefold()
    if not folded:
        return ""
    best_vol, best_related = -1.0, []
    try:
        with _board_lock:
            con = sqlite3.connect(str(BOARD_DB), timeout=20)
            try:
                rows = con.execute("SELECT terms_json FROM trends").fetchall()
            finally:
                con.close()
    except Exception:  # noqa: BLE001 - best-effort, never break queueing
        return ""
    for (tj,) in (rows or []):
        try:
            terms = json.loads(tj or "[]")
        except (ValueError, TypeError):
            continue
        if not isinstance(terms, list):
            continue
        for t in terms:
            if str((t or {}).get("term") or "").strip().casefold() != folded:
                continue
            try:
                vol = float(t.get("volume") or 0)
            except (TypeError, ValueError):
                vol = 0.0
            rel = [str(r).strip() for r in (t.get("related") or [])
                   if str(r or "").strip()]
            if rel and vol > best_vol:
                best_vol, best_related = vol, rel
    return ", ".join(best_related[:12])


def board_publish(tid):
    """Mark a generated-Veo-prompt card as published (manual Veo handoff done).
    Sets is_published=1 and records published_at. Idempotent; audit-logged.
    Refused with {"ok": false, "error": "gate 4.2 not met"} unless the card's
    score clears PUBLISH_GATE (D.1: a DRAFT never publishes)."""
    tid = (tid or "").strip()
    if not tid:
        return {"ok": False, "error": "no id"}
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            row = con.execute(
                "SELECT id, score FROM tasks WHERE id=?", (tid,)).fetchone()
            if row is None:
                return {"ok": False, "error": "not found"}
            # D.1 gate: `score` alone. It is the run's final_score on the 0-10
            # scale (written by veo_task_from_topic); potential_score is the
            # trend volume/creators ratio from _potential_score() - a
            # different scale, so it cannot say "approved content".
            # NULL/absent score is a DRAFT: refused, is_published untouched.
            if not _publish_gate_ok(row[1]):
                return {"ok": False, "error": "gate 4.2 not met"}
            con.execute(
                "UPDATE tasks SET is_published=1, published_at=CURRENT_TIMESTAMP, "
                "updated_at=? WHERE id=?",
                (dt.datetime.now().isoformat(timespec="seconds"), tid))
            con.commit()
        finally:
            con.close()
    audit_log("dashboard", "task_published",
              details="task=%s" % tid, status="SUCCESS")
    return {"ok": True, "id": tid, "published": True}


# --------------------------------------------------------------------------
# render_reviews - render review data in board.db
# --------------------------------------------------------------------------

def render_review_create(payload):
    rid=(payload.get("id") or uuid.uuid4().hex[:12])
    artifact_hash=(payload.get("artifact_hash") or "").strip()
    if not artifact_hash:
        return {"ok": False, "error": "artifact_hash required"}
    with _board_lock:
        con=sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("""INSERT INTO render_reviews
                (id, artifact_hash, run_id, selected_round, target,
                 render_version, reviewed_at, reviewer, output_reference,
                 result, criteria_subject, criteria_action, criteria_temporal,
                 criteria_camera, criteria_audio, criteria_typography, notes)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, artifact_hash, payload.get("run_id",""),
                 payload.get("selected_round"), payload.get("target"),
                 payload.get("render_version","unknown"),
                 dt.datetime.now().isoformat(timespec="seconds"),
                 payload.get("reviewer","unknown"),
                 payload.get("output_reference"),
                 payload.get("result","not-tested"),
                 payload.get("criteria_subject"), payload.get("criteria_action"),
                 payload.get("criteria_temporal"), payload.get("criteria_camera"),
                 payload.get("criteria_audio"), payload.get("criteria_typography"),
                 payload.get("notes")))
            con.commit()
        finally:
            con.close()
    return {"ok": True, "id": rid}

def render_review_list():
    with _board_lock:
        con=sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            rows=con.execute("""SELECT id, artifact_hash, run_id, selected_round,
                target, render_version, reviewed_at, reviewer, output_reference,
                result, criteria_subject, criteria_action, criteria_temporal,
                criteria_camera, criteria_audio, criteria_typography, notes
                FROM render_reviews ORDER BY created_at DESC""").fetchall()
            cols=["id","artifact_hash","run_id","selected_round","target",
                  "render_version","reviewed_at","reviewer","output_reference",
                  "result","criteria_subject","criteria_action","criteria_temporal",
                  "criteria_camera","criteria_audio","criteria_typography","notes"]
            return [dict(zip(cols,r)) for r in rows]
        finally:
            con.close()

# --------------------------------------------------------------------------
# prompt_sets - the Veo prompt library (same writable store as the board)
# --------------------------------------------------------------------------

MAX_SHOTS = 200
MAX_SHOT_CHARS = 8000


def arc_catalog():
    """Return arc catalog from tests/fixtures/arcs.json, cached by mtime/size."""
    import hashlib
    fixture='tests/fixtures/arcs.json'
    cache_key=None
    with _board_lock:
        try:
            st=os.stat(fixture)
            cache_key=(st.st_mtime, st.st_size)
        except OSError:
            return {'available': False}
    if cache_key==getattr(arc_catalog, '_cache', None):
        return getattr(arc_catalog, '_data', {'available': False})
    try:
        with open(fixture, encoding='utf-8') as f:
            data=json.load(f)
        arc_catalog._cache=cache_key
        arc_catalog._data={'available': True, 'catalog': data, 'checksum': hashlib.sha256(str(cache_key).encode()).hexdigest()[:12]}
        return arc_catalog._data
    except Exception:
        return {'available': False}

def prompts_list():
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        con.row_factory = sqlite3.Row
        try:
            # perf: cap full-table scan (0 rows today). See board_list note.
            rows = rows_to_dicts(con.execute(
                "SELECT id, name, shots_json, created_at FROM prompt_sets "
                "ORDER BY created_at DESC LIMIT 500"))
        finally:
            con.close()
    out = []
    for r in rows:
        try:
            shots = json.loads(r.pop("shots_json") or "[]")
        except ValueError:
            shots = []
        r["shots"] = shots if isinstance(shots, list) else []
        out.append(r)
    return out


def _clean_shots(raw):
    """Accept only the shape the parser produces. Anything else is dropped
    rather than stored, so a malformed POST cannot poison the library."""
    shots = []
    if not isinstance(raw, list):
        return shots
    if len(raw) > MAX_SHOTS:
        raise ValueError("shot count limit is %d; nothing saved" % MAX_SHOTS)
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if len(text) > MAX_SHOT_CHARS:
            raise ValueError("prompt character limit is %d; nothing saved" % MAX_SHOT_CHARS)
        if not text:
            continue
        label = str(item.get("label") or "").strip()[:120] or ("КАДЪР %d" % (len(shots) + 1))
        shots.append({"label": label, "text": text})
    return shots


def prompts_create(payload):
    name = str((payload or {}).get("name") or "").strip()[:200]
    if not name:
        return {"ok": False, "error": "name is empty"}
    try:
        shots = _clean_shots((payload or {}).get("shots"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not shots:
        return {"ok": False, "error": "no usable prompts"}
    pid = uuid.uuid4().hex
    now = dt.datetime.now().isoformat(timespec="seconds")
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute(
                "INSERT INTO prompt_sets (id,name,shots_json,created_at) VALUES (?,?,?,?)",
                (pid, name, json.dumps(shots, ensure_ascii=False), now))
            con.commit()
        finally:
            con.close()
    return {"ok": True, "id": pid, "created_at": now, "shots": len(shots)}


def prompts_delete(pid):
    if not pid:
        return {"ok": False, "error": "no id"}
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            con.execute("DELETE FROM prompt_sets WHERE id=?", (pid,))
            con.commit()
        finally:
            con.close()
    return {"ok": True}


def prompts_wipe():
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            n = con.execute("SELECT COUNT(*) FROM prompt_sets").fetchone()[0]
            con.execute("DELETE FROM prompt_sets")
            con.commit()
        finally:
            con.close()
    return {"ok": True, "deleted": n}


# --------------------------------------------------------------------------
# Analytics - derived from studio/runs.db. No new tables, no migration.
# --------------------------------------------------------------------------
#
# The one idea here that matters is VALIDITY.
#
# CLAUDE.md records that the `cw/` transport handed the critic a constant 62
# input tokens - the draft never arrived, so the score was invented. studio_data()
# averages those runs in with real ones and reports a single number, which looks
# like a measurement and is not one.
#
# CLAUDE.md draws the line by DATE ("numbers before 10.08 are invalid"). That
# date was only ever a proxy for the thing that actually went wrong: the critic
# did not receive the draft. usage_json stores the critic's prompt_tokens per
# iteration, so the real condition is measurable per run - which makes the date
# proxy unnecessary and, in both directions, wrong: a starved run after the
# cutoff would pass it, and a healthy `gemini/` run before the cutoff fails it
# for no reason.
#
# So validity is measured, and the date is kept only as a context flag.
# Two rules from CLAUDE.md drive the rest:
#     "Проверявай входа, преди да вярваш на оценка."
#     "Правило, което не е видимо в изхода, не се спазва."
# Hence: validity is a field on every run, and the UI paints it.

VALIDITY_CUTOFF = os.environ.get("HMC_VALID_AFTER", "2026-08-10")
MIN_CRITIC_INPUT_TOKENS = int(os.environ.get("HMC_MIN_CRITIC_TOKENS", "100"))


def _usage_of(raw):
    try:
        u = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}
    return u if isinstance(u, dict) else {}


def _critic_prompt_tokens(usage):
    c = usage.get("critic") if isinstance(usage, dict) else None
    if not isinstance(c, dict):
        return 0
    try:
        return int(c.get("prompt_tokens") or 0)
    except (TypeError, ValueError):
        return 0


STALE_RUN_MINUTES = int(os.environ.get("HMC_STALE_RUN_MINUTES", "120"))


def _older_than(iso, minutes):
    try:
        t = dt.datetime.fromisoformat(str(iso)[:19])
    except (TypeError, ValueError):
        return False
    return (dt.datetime.now() - t).total_seconds() > minutes * 60


REJECTED_DIR = HERE / "studio" / "rejected"


def rejected_draft(run_id):
    """The draft loop.py refused to score. id is validated as hex rather than
    sanitised - a whitelist of the only shape a run_id can have beats trying to
    strip whatever an attacker sends."""
    rid = (run_id or "").strip()
    if not rid or len(rid) > 64 or not re.fullmatch(r"[0-9a-fA-F]+", rid):
        return None
    p = REJECTED_DIR / ("%s.txt" % rid)
    if not p.exists():
        return None
    return (p.read_bytes(), "text/plain; charset=utf-8",
            "rejected-%s.txt" % rid[:12])


def _usage_epoch(iters):
    """The moment usage recording started working.

    Until 11.08 loop.py hardcoded "usage": {} for streamed replies, so EVERY
    iteration before the fix stores critic prompt_tokens = 0 - whether or not
    the critic actually got the draft. Reading those zeros as "the critic was
    starved" is the same mistake as trusting the scores: it treats a missing
    measurement as a measurement.

    So the boundary is derived from the data instead of hardcoded: the first
    iteration that ever recorded a non-zero critic token count. Anything with a
    zero before that is UNKNOWN, not bad."""
    best = None
    for it in iters:
        if _critic_prompt_tokens(it.get("_usage")) > 0:
            ts = str(it.get("created_at") or "")
            if ts and (best is None or ts < best):
                best = ts
    return best


def _run_mode(iters):
    """generated | draft | unknown

    Draft mode (--draft-file) skips generation entirely, so the writer never
    makes a call and its prompt_tokens stay 0 while the critic's do not. That
    distinction is the difference between measuring the WRITER and measuring
    the person who pasted the script - and the dashboard hid it: eight audits
    of hand-written drafts were averaged into one "avg score" and read as the
    model's quality. Every conclusion drawn from that number was about the
    wrong author.

    Before the usage fix both sides read 0, so the mode is genuinely unknown
    there rather than guessable. Calling it "draft" would repeat the original
    error in a new place."""
    if not iters:
        return "unknown"
    w = c = 0
    for it in iters:
        u = it.get("_usage") or {}
        wu = u.get("writer") if isinstance(u.get("writer"), dict) else {}
        try:
            w = max(w, int(wu.get("prompt_tokens") or 0))
        except (TypeError, ValueError):
            pass
        c = max(c, _critic_prompt_tokens(u))
    if w > 0:
        return "generated"
    if c > 0:
        return "draft"
    return "unknown"


def _classify(run, iters, epoch):
    """Four states, because there are four things that can be true. Machine-
    readable only - the UI owns the wording."""
    created = str(run.get("created_at") or "")
    pre = created[:10] < VALIDITY_CUTOFF
    base = {"pre_cutoff": pre}
    if not iters:
        st = run.get("status")
        # A row still marked "running" long after the fact is an orphan: the
        # process was killed before it could close its own record.
        #
        # The obvious fix - UPDATE runs SET status='abandoned' at startup - is
        # the wrong one. This file's first design rule is that it never writes
        # into a database another process owns, and loop.py may be mid-run
        # against runs.db right now. So the state is DERIVED instead of stored:
        # nothing is mutated, and the dashboard still stops counting orphans as
        # if they were live.
        #
        # A stored 'abandoned' (loop.py closes a TIMEOUT run that way, and the
        # one-off cleanup sweep does the same) is the SAME bucket, kept
        # explicit - it must not fall through to 'no_iterations', which is a
        # different fact (the loop refused to write a score).
        stale_orphan = (st == "running" and not run.get("finished_at")
                        and _older_than(created, STALE_RUN_MINUTES))
        if (stale_orphan or st == "abandoned"):
            base.update({"valid": False, "measured": False,
                         "reason": "abandoned", "critic_tokens": 0})
            return base
        base.update({"valid": False, "measured": False,
                     "reason": "no_iterations", "critic_tokens": 0})
        return base
    peak = 0
    for it in iters:
        peak = max(peak, _critic_prompt_tokens(it.get("_usage")))
    base["critic_tokens"] = peak
    if peak >= MIN_CRITIC_INPUT_TOKENS:
        base.update({"valid": True, "measured": True, "reason": "ok"})
    elif peak == 0 and epoch and created < epoch:
        # Predates the usage fix: the score may well be fine, there is simply
        # no evidence either way. Counted separately, never averaged in.
        base.update({"valid": False, "measured": False, "reason": "unmeasured"})
    else:
        base.update({"valid": False, "measured": True, "reason": "critic_starved"})
    return base


def _agg(rows):
    alln = len(rows)
    # Pass-rate is over VERDICTS only - passed is a pass, everything else the
    # loop called as a terminal answer is a failure. 'TIMEOUT' is a HARD
    # failure: the iteration exceeded its wall-clock ceiling and the run closed
    # with no renderable output - it counts in the denominator as a failure.
    # Only a genuinely 'abandoned' row (stalled 'running', force-killed before
    # it closed) is NOT a verdict: the loop never issued one, so counting it
    # would drag pass-rate down for a non-result. It still belongs in the total
    # run count below.
    # ROUTER_ERROR (2026-08-17: loop.py's dedicated status for a run closed
    # after MAX_ROUTER_ATTEMPTS transport retries were exhausted) belongs
    # alongside TIMEOUT here for the same reason the comment above gives for
    # TIMEOUT: the loop DID close the row with an explicit terminal state
    # rather than being force-killed mid-run, so it is not an "abandoned"
    # orphan - it counts in the denominator as a failure.
    verdicts = [r for r in rows if r.get("status")
                in ("passed", "failed", "error", "TIMEOUT", "ROUTER_ERROR")]
    n = len(verdicts)
    passed = sum(1 for r in verdicts if r.get("status") == "passed")
    first = sum(1 for r in verdicts
                if r.get("status") == "passed" and (r.get("rounds_used") or 0) <= 1)
    tin = sum(r.get("input_tokens") or 0 for r in rows)
    tout = sum(r.get("output_tokens") or 0 for r in rows)
    # 2026-08-17: loop.py writes final_score=-1.0 (a sentinel, not NULL) for
    # any run that never reached a real critic evaluation - draft rejected
    # pre-critic, DRAFT_NOT_RECEIVED, ROUTER_ERROR, or a TIMEOUT with no
    # completed round. `is not None` let those -1.0 rows into the sum,
    # silently dragging avg_score toward zero for runs that were never
    # actually scored - a network failure is not a "Score 0" evaluation.
    real_scores = [r["final_score"] for r in verdicts
                   if r.get("final_score") is not None and r["final_score"] >= 0]
    return {
        "runs": alln, "passed": passed, "failed": n - passed,
        "pass_rate": round(passed / n * 100, 1) if n else 0.0,
        "first_round_passes": first,
        "avg_score": round(sum(real_scores) / len(real_scores), 2) if real_scores else None,
        "avg_rounds": round(sum(r.get("rounds_used") or 0 for r in rows) / alln, 2) if alln else 0.0,
        "input_tokens": tin, "output_tokens": tout,
        "tokens_per_run": int(round((tin + tout) / alln)) if alln else 0,
    }


def _axis_stats(rows):
    acc, blocked = {}, {}
    for r in rows:
        for k, v in (r.get("axes") or {}).items():
            try:
                acc.setdefault(k, []).append(float(v))
            except (TypeError, ValueError):
                continue
        for k in (r.get("blocking") or []):
            blocked[k] = blocked.get(k, 0) + 1
    out = [{"axis": k,
            "avg": round(sum(v) / len(v), 2),
            "min": round(min(v), 2), "max": round(max(v), 2),
            "n": len(v), "blocked": blocked.get(k, 0)}
           for k, v in acc.items()]
    out.sort(key=lambda x: x["avg"])   # worst first - that is the whole point
    return out


def _blocking_stats(rows):
    c = {}
    for r in rows:
        for k in (r.get("blocking") or []):
            c[k] = c.get(k, 0) + 1
    return sorted([{"axis": k, "count": v} for k, v in c.items()],
                  key=lambda x: (-x["count"], x["axis"]))


# --- analytics memo (2026-09-30, payload-v2 / CP-005) ----------------------
# /api/studio/analytics measured p50 = 123.7 ms over 5 sequential requests
# (5/5 > 100 ms; scratch run 2026-09-29), cost dominated by the runs.db +
# iterations scan in _studio_analytics_compute(). The plan's rule: touch the
# code only if p50 > 100 ms repeatably AND a <= 10 s memo gives >= 30% at
# p50. A 5 s TTL satisfies both (hit path ~0.2 ms; the first call after
# expiry still pays the scan - the win is for repeat pollers/bursts). Pure
# in-memory: no file, no DB row, the only staleness is the TTL itself. The
# cached object is returned as-is; every caller (route, export_runs,
# run_report_md) treats the result as read-only. The cache key is the
# active STUDIO_DB path: tests patch server.STUDIO_DB (see
# tests/test_studio_metrics.py) and a bare TTL memo leaked the missing-db
# result into the next test (KeyError 'pass' in
# test_selected_iteration_and_cohorts); the key makes each patch a miss.
_ANALYTICS_MEMO = {"ts": 0.0, "key": None, "data": None}
_ANALYTICS_TTL_S = 5.0


def studio_analytics():
    now = time.time()
    key = str(STUDIO_DB)
    hit = _ANALYTICS_MEMO["data"]
    if (hit is not None and _ANALYTICS_MEMO["key"] == key
            and now - _ANALYTICS_MEMO["ts"] < _ANALYTICS_TTL_S):
        return hit
    data = _studio_analytics_compute()
    _ANALYTICS_MEMO["data"] = data
    _ANALYTICS_MEMO["key"] = key
    _ANALYTICS_MEMO["ts"] = now
    return data


def _studio_analytics_compute():
    from studio.metrics import COHORT_FIELDS, cohort_key, finite_number, role_metrics, summarize
    from studio.metrics import target_from_topic

    if not STUDIO_DB.exists():
        return {"available": False, "runs": [], "metrics_version": 1,
                "metrics": summarize([]), "cohorts": [],
                "cutoff": VALIDITY_CUTOFF, "min_critic_tokens": MIN_CRITIC_INPUT_TOKENS,
                "sparkline": []}

    runs = rows_to_dicts(ro_query(STUDIO_DB, """
        SELECT id, topic, domain, writer_model, critic_model, threshold, max_rounds,
               status, final_score, rounds_used, created_at, finished_at,
               artifact_path, total_input_tokens, total_output_tokens
        FROM runs ORDER BY created_at ASC"""))
    # C6: iterations.wall_s arrives with the studio/loop.py change; until that
    # column exists every duration is null ("not measured", never coerced to 0).
    _iter_cols = ("run_id, round, score_total, passed, scores_json, "
                  "blocking_json, draft_chars, usage_json, created_at")
    if "wall_s" in [r[1] for r in ro_query(STUDIO_DB,
                                           "PRAGMA table_info(iterations)")]:
        _iter_cols += ", wall_s"
    iters = rows_to_dicts(ro_query(STUDIO_DB, """
        SELECT %s
        FROM iterations ORDER BY run_id, round, id""" % _iter_cols))

    by_run = {}
    for it in iters:
        it["_usage"] = _usage_of(it.pop("usage_json", None))
        try:
            it["scores"] = json.loads(it.pop("scores_json") or "{}")
        except (ValueError, TypeError):
            it["scores"] = {}
        try:
            it["blocking"] = json.loads(it.pop("blocking_json") or "[]")
        except (ValueError, TypeError):
            it["blocking"] = []
        by_run.setdefault(it["run_id"], []).append(it)

    epoch = _usage_epoch(iters)
    out = []
    for r in runs:
        its = by_run.get(r["id"], [])
        candidates = [i for i in its
                      if (finite_number(i.get("score_total")) is not None
                          and 0 <= finite_number(i["score_total"]) <= 10
                          and not any(str(b).startswith("invalid_score:")
                                      for b in i["blocking"]))]
        pool = [i for i in candidates if i.get("passed") == 1] or candidates
        last = max(pool, key=lambda i: (float(i["score_total"]), -i["round"])) if pool else {}
        cls = _classify(r, [last] if last else its, epoch)
        if its and not last:
            cls.update(valid=False, reason="invalid_score")
        elif last and cls["critic_tokens"] == 0:
            cls.update(valid=False, measured=False, reason="unmeasured")
        usage = last.get("_usage") or {}
        writer_usage = usage.get("writer") if isinstance(usage.get("writer"), dict) else {}
        selected_score = finite_number(last.get("score_total"))
        mismatch = bool(last and (finite_number(r["final_score"]) != selected_score
                        or ((r["status"] == "passed") != bool(last.get("passed")))))
        out.append({
            "id": r["id"], "topic": r["topic"], "domain": r["domain"],
            "status": "abandoned" if cls["reason"] == "abandoned" else r["status"],
            "final_score": selected_score, "recorded_final_score": r["final_score"],
            "score": selected_score, "selected_round": last.get("round"),
            "selected_passed": bool(last.get("passed")) if last else None,
            "selection_source": "iteration_legacy", "artifact_verified": False,
            "selection_warning": "historical_selection_mismatch" if mismatch else "artifact_not_verified",
            "usage": usage, "writer_tokens": finite_number(writer_usage.get("prompt_tokens")),
            "render_target": target_from_topic(r["topic"], r["domain"]),
            "render_target_source": "topic_legacy",
            "rubric_hash": None, "methodology_hash": None,
            "rounds_used": r["rounds_used"], "max_rounds": r["max_rounds"],
            "threshold": r["threshold"], "created_at": r["created_at"],
            "finished_at": r["finished_at"],
            "writer_model": r["writer_model"], "critic_model": r["critic_model"],
            "input_tokens": r["total_input_tokens"],
            "output_tokens": r["total_output_tokens"],
            "artifact_path": r["artifact_path"],
            "draft_chars": last.get("draft_chars") or 0,
            "axes": last.get("scores") or {},
            "blocking": last.get("blocking") or [],
            "trail": [{"round": i.get("round"), "score": i.get("score_total"),
                       "passed": i.get("passed"), "created_at": i.get("created_at"),
                       "usage": i.get("_usage") or {},
                       "critic_tokens": _critic_prompt_tokens(i.get("_usage")),
                       # C6: wall_s is null until loop.py measures it - null
                       # means "not measured", it is never turned into 0.
                       "duration_s": finite_number(i.get("wall_s"))}
                      for i in its],
            "valid": cls["valid"], "reason": cls["reason"],
            "measured": cls["measured"],
            "mode": _run_mode(its),
            "has_rejected": (REJECTED_DIR / ("%s.txt" % r["id"])).exists(),
            "critic_tokens": cls["critic_tokens"], "pre_cutoff": cls["pre_cutoff"],
        })

    # C2: runs per local day for the last 30 days, oldest->newest, zero-filled
    # so quiet days show as dips instead of gaps. The available:false branch
    # above is the only one that returns [].
    _today = dt.date.today()
    _per_day = collections.Counter()
    for _r in runs:
        try:
            _day = dt.date.fromisoformat(str(_r.get("created_at") or "")[:10])
        except ValueError:
            continue
        _per_day[_day] += 1
    _sparkline = [_per_day.get(_today - dt.timedelta(days=_off), 0)
                  for _off in range(29, -1, -1)]

    good = [r for r in out if r["valid"]]
    grouped = {}
    for row in out:
        grouped.setdefault(cohort_key(row), []).append(row)
    cohorts = [{"key": dict(zip(COHORT_FIELDS, key)), "metrics": summarize(rows),
                "comparison_ready": False} for key, rows in grouped.items()]
    return {
        "available": True, "metrics_version": 1,
        "metrics": summarize(out), "role_metrics": role_metrics(out), "cohorts": cohorts,
        "cutoff": VALIDITY_CUTOFF,
        "usage_epoch": epoch,
        "sparkline": _sparkline,
        "buckets": {
            "ok": sum(1 for r in out if r["reason"] == "ok"),
            "unmeasured": sum(1 for r in out if r["reason"] == "unmeasured"),
            "critic_starved": sum(1 for r in out if r["reason"] == "critic_starved"),
            "no_iterations": sum(1 for r in out if r["reason"] == "no_iterations"),
            "abandoned": sum(1 for r in out if r["reason"] == "abandoned"),
        },
        # Split by author, not just by validity. An average that mixes the
        # writer's output with hand-pasted drafts is not a measurement of
        # either one.
        "modes": {
            "generated": sum(1 for r in good if r["mode"] == "generated"),
            "draft": sum(1 for r in good if r["mode"] == "draft"),
            "unknown": sum(1 for r in good if r["mode"] == "unknown"),
        },
        "totals_by_mode": {
            "generated": _agg([r for r in good if r["mode"] == "generated"]),
            "draft": _agg([r for r in good if r["mode"] == "draft"]),
        },
        "axes_by_mode": {
            "generated": _axis_stats([r for r in good if r["mode"] == "generated"]),
            "draft": _axis_stats([r for r in good if r["mode"] == "draft"]),
        },
        "blocking_by_mode": {
            "generated": _blocking_stats([r for r in good if r["mode"] == "generated"]),
            "draft": _blocking_stats([r for r in good if r["mode"] == "draft"]),
        },
        "stale_after_minutes": STALE_RUN_MINUTES,
        "min_critic_tokens": MIN_CRITIC_INPUT_TOKENS,
        "runs": out,
        "totals": {"all": _agg(out), "valid": _agg(good)},
        "axes": {"all": _axis_stats(out), "valid": _axis_stats(good)},
        "blocking": {"all": _blocking_stats(out), "valid": _blocking_stats(good)},
    }


def studio_analyst():
    """Прескриптивен слой над studio_analytics(). Препоръките се извеждат от
    studio/analyst.py; импортът е мързелив, за да не дърпа runs.db при старт."""
    import sys as _sys
    if str(STUDIO_DIR) not in _sys.path:
        _sys.path.insert(0, str(STUDIO_DIR))
    import analyst  # studio/analyst.py
    return analyst.analyze()


# --------------------------------------------------------------------------
# Export / import
# --------------------------------------------------------------------------

def _stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M")


def backups_data():
    """Списък на .pre-* резервните копия (сортиран ново->старо).

    2026-10-20 (родител): обхватът е разширен от САМО корена на всички места,
    в които оперативно се пазят backup-и. Причина: коренът бъде изчистен от
    кампанията, но `backups/`, `studio/`, `studio/knowledge/`,
    `studio/selfimprove/` и `tests/.backup/` държат backup-и от ПРЕДИШНИ цикли.
    Ако glob-ът остане само върху корена, дашбордът ще показва 0 и ще лъже
    оператора, че няма от какво да се върне.

    Върнатият `name` е път ОТНОСНО към корена на сървъра (напр.
    "backups/index.pre-step3-opts.html"), защото името само вече не е
    уникално - едно и също име се среща в няколко папки."""
    pats = ["*.pre-*", "index.pre-*.html", "server.pre-*.py"]
    # (директория, базови glob-и) - първият е коренът на сървъра
    # zamiast edin glob: rglob, zashtoto arhivniyat dir e edno nivo po-dalyabo
    # ("backups/backup-archive-<TS>/") i pri plosko glob tozi red izpavashta
    # ot broia (izmereno: 235 -> 187 sled arhiviraneto).
    search_dirs = [
        HERE,
        HERE / "backups",
        HERE / "studio",
        HERE / "studio" / "knowledge",
        HERE / "studio" / "selfimprove",
        HERE / "tests" / ".backup",
    ]
    found = {}
    for base in search_dirs:
        if not base.is_dir():
            continue
        for pat in pats:
            try:
                hits = list(base.rglob(pat))
            except OSError:
                continue
            for f in hits:
                if not f.is_file():
                    continue
                try:
                    rel = f.relative_to(HERE).as_posix()
                except ValueError:
                    continue
                if rel in found:
                    continue
                try:
                    mtime = f.stat().st_mtime
                except OSError:
                    continue
                found[rel] = mtime
    items = sorted(found.items(), key=lambda kv: -kv[1])
    return {"count": len(items),
            "files": [{"name": rel,
                         "mtime": dt.datetime.fromtimestamp(mt).isoformat(timespec="seconds")}
                       for rel, mt in items]}
def _csv_bytes(rows, cols):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])
    # The BOM is not decoration: without it Excel on a Bulgarian Windows opens
    # UTF-8 as CP1251 and every Cyrillic topic arrives as mojibake.
    return ("﻿" + buf.getvalue()).encode("utf-8")


RUN_COLS = ["id", "created_at", "topic", "domain", "status", "final_score",
            "threshold", "rounds_used", "valid", "reason", "critic_tokens",
            "draft_chars", "input_tokens", "output_tokens",
            "writer_model", "critic_model"]
BOARD_COLS = ["id", "title", "status", "priority", "notes", "created_at", "updated_at"]


def export_runs(fmt="csv", valid_only=False):
    rows = (studio_analytics().get("runs") or [])
    if valid_only:
        rows = [r for r in rows if r.get("valid")]
    if fmt == "json":
        return (json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8"),
                "application/json; charset=utf-8", "hermes-runs-%s.json" % _stamp())
    flat, cols = [], list(RUN_COLS)
    for r in rows:
        d = dict((k, r.get(k)) for k in RUN_COLS)
        for k, v in (r.get("axes") or {}).items():
            key = "axis_" + str(k)
            d[key] = v
            if key not in cols:
                cols.append(key)
        d["blocking"] = ", ".join(r.get("blocking") or [])
        flat.append(d)
    if "blocking" not in cols:
        cols.append("blocking")
    return (_csv_bytes(flat, cols), "text/csv; charset=utf-8",
            "hermes-runs-%s.csv" % _stamp())


def export_board(fmt="csv"):
    rows = board_list()
    if fmt == "json":
        return (json.dumps({"kind": "hermes-board", "version": 1,
                            "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
                            "tasks": rows}, ensure_ascii=False, indent=2).encode("utf-8"),
                "application/json; charset=utf-8", "hermes-board-%s.json" % _stamp())
    return (_csv_bytes(rows, BOARD_COLS), "text/csv; charset=utf-8",
            "hermes-board-%s.csv" % _stamp())


def export_prompts():
    return (json.dumps({"kind": "hermes-prompt-sets", "version": 1,
                        "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
                        "sets": prompts_list()}, ensure_ascii=False, indent=2).encode("utf-8"),
            "application/json; charset=utf-8", "hermes-prompts-%s.json" % _stamp())


def _artifact_text(path_str):
    """Read a run's artifact, but only from inside this install. artifact_path
    comes out of a database; treating it as a trusted path would turn any row
    into an arbitrary file read. The dashboard already reads HERMES_HOME/content
    by design (_content_path), so both HERE and HERMES_HOME are whitelisted."""
    if not path_str:
        return ""
    try:
        p = pathlib.Path(str(path_str)).resolve()
        roots = [HERE.resolve()]
        for cand in (HERMES_HOME,):
            if cand:
                roots.append(pathlib.Path(cand).resolve())
        # Artifacts (loop.py save_artifact) go to the BASE install's
        # content/ dir. HERMES_HOME can resolve to a profile subdir
        # (profiles/<name>) that is NOT on the artifact path, so also
        # whitelist the base install root when it exists.
        la = os.environ.get("LOCALAPPDATA")
        if la:
            base = (pathlib.Path(la) / "hermes").resolve()
            if base.exists():
                roots.append(base)
        ok = False
        for root in roots:
            if root in p.parents or p == root:
                ok = True
                break
        if not ok:
            return ""
        if p.suffix.lower() not in (".txt", ".md"):
            return ""
        return p.read_text(encoding="utf-8", errors="replace")[:60000]
    except (OSError, ValueError):
        return ""


# --------------------------------------------------------------------------
# Veo-ready prompts: auto-board-task on a passing run + batch export.
# --------------------------------------------------------------------------
# A studio artifact encodes the render as `▸ КАДЪР N` / `PROMPT:` blocks
# (see SCRIPT-ENGINE-v1.md формат на изхода). The engine produces ONE
# continuous 10s clip (LOCAL-DELTAS L4), where `Then`/`Finally` markers are the
# reliable temporal lever (L6) - so a "clean 3-shot prompt" for immediate Veo
# use is the three PROMPT lines joined into a single flowing prompt, not three
# separate clips.

VEO_SHOT_TIME = ["[0-3s]", "[3-6.5s]", "[6.5-10s]"]

# Minimum final_score for a run to be exportable/cardable as a Veo prompt.
# Was an inline 4.0 literal in two functions; one constant so the two gates
# cannot drift apart silently.
VEO_MIN_SCORE = 4.0


# 2026-09-30 (payload-v2): side-by-side shot diff for the studio UI.
# Reads two runs from runs.db (read-only SELECTs) and extracts the canonical
# per-shot texts with the same tolerant reader the export flow uses
# (_veo_shots -> _artifact_text), so the modal shows exactly what the
# renderer/exporter would consume. Any missing run or unreadable/empty
# artifact returns {"ok": false, "error": ...} with HTTP 200: the modal
# renders the error inline and the endpoint stays side-effect free for any
# input (the smoke probes it with unknown ids).
def studio_shots_diff(run_a, run_b):
    run_a = (run_a or "").strip()
    run_b = (run_b or "").strip()
    if not run_a or not run_b:
        return {"ok": False, "error": "run_a and run_b are required"}
    sides = {}
    for key, rid in (("a", run_a), ("b", run_b)):
        rows = rows_to_dicts(ro_query(
            STUDIO_DB,
            "SELECT id, topic, artifact_path FROM runs WHERE id=?", (rid,)))
        if not rows:
            return {"ok": False, "error": "%s: run not found" % key}
        art = _artifact_text(rows[0]["artifact_path"] or "")
        shots = _veo_shots(art)
        if not art.strip() or not shots:
            return {"ok": False, "error": "%s: no shots in artifact" % key}
        sides[key] = {
            "run_id": rows[0]["id"],
            "topic": rows[0]["topic"],
            "artifact_path": rows[0]["artifact_path"],
            "shots": [{"idx": i + 1, "label": "Shot %d" % (i + 1), "text": s}
                      for i, s in enumerate(shots)],
        }
    return {"ok": True, "a": sides["a"], "b": sides["b"]}



def _veo_shots(text):
    """Extract the per-shot visual PROMPT lines from a script artifact.

    2026-09-22: tolerant label match. The old strict `^PROMPT:` matched only
    the deprecated per-beat format; the methodology's current Step-10 label
    is written by a MODEL and arrives decorated - `▸ VEO ПРОМПТ:`,
    `🎞️ **VEO ПРОМПТ:**` - sometimes with the prompt on the NEXT line and a
    parenthetical note on the label line itself. Corpus check: 297→327
    artifacts yield shots, 0 regressions on the old format. Same tolerant
    pattern lives in parser.js (the shared frontend parser).

    2026-09-22 (b): two more label families, measured on the same corpus.
    `**VIDEO PROMPT (Veo 3):**` / `**VIDEO PROMPT:**` read 0 shots, and the
    MiniMax H3 artifacts (one `▸ MASTER PROMPT (MiniMax H3):` header plus an
    `integrated_multimodal_description:` body) had NO branch here while
    parser.js had one - two readers of the same format disagreeing again, so
    Export Veo fell back to the bare topic. Both readers now accept the same
    label families. Change both or they drift.
    """
    shots = []
    text = text or ""
    lines = text.splitlines()
    label = re.compile(
        r"^\s*(?:[^\w\s]\s*){0,4}\**\s*(?:VIDEO\s+)?(?:VEO\s*3?\s*)?"
        r"(?:\u041f\u0420\u041e\u041c\u041f\u0422|PROMPT)\**\s*"
        r"(?:\([^)\n]{0,24}\)\s*)?(?:[:\uff1a]\s*\**\s*(?P<inline>.*)$|\s*$)"
    )
    stop = re.compile(r"^\s*(?:\u25b8|#{1,4}\s|\*\*|\u0422\u0415\u041a\u0421\u0422\s*:|TEXT\s*[:(])")
    for i, ln in enumerate(lines):
        m = label.match(ln)
        if not m:
            continue
        inline = (m.group("inline") or "").strip()   # no colon -> None (label alone)
        if inline and not inline.startswith("("):
            shots.append(inline)
            continue
        buf = []
        for t in (x.strip() for x in lines[i + 1:]):
            if not t:
                if buf:
                    break
                continue
            if label.match(t) or stop.match(t):
                break
            buf.append(t)
        if buf:
            shots.append(" ".join(buf))
    if not shots:
        # MiniMax H3 / Fantastic: one continuous block, no per-shot label.
        # Mirrors the H3 branch parser.js has always had.
        payload = None
        try:
            payload = json.loads(text.strip())
        except Exception:
            payload = None
        if (isinstance(payload, dict)
                and isinstance(payload.get("prompt_text"), str)
                and payload["prompt_text"].strip()):
            shots.append(payload["prompt_text"].strip())
        else:
            m = re.search(r"MASTER\s+PROMPT[^\n]*\n(.*?)(?=\n\s*\u25b8|$)",
                          text, re.S | re.I)
            if not m:
                m = re.search(
                    r"integrated_multimodal_description\s*:[^\n]*\n?(.*?)"
                    r"(?=\n\s*\u25b8|\n\s*#[^\n]*\n|$)", text, re.S | re.I)
            body = " ".join(x.strip() for x in (m.group(1) if m else "").splitlines() if x.strip())
            if body:
                shots.append(body)
    return shots


def _veo_prompt_block(title, topic, shots):
    """One paintable Veo prompt from a script's shots. Falls back to the topic
    when the artifact has no PROMPT lines (e.g. artifact unreadable)."""
    if not shots:
        return (title or topic or "").strip()
    if len(shots) == 1:
        return shots[0]
    n = len(shots)
    parts = []
    for i, s in enumerate(shots):
        tag = (VEO_SHOT_TIME[i] + " ") if i < len(VEO_SHOT_TIME) else ""
        pre = "" if i == 0 else ("Finally " if i == n - 1 else "Then ")
        parts.append(pre + tag + s)
    return " ".join(parts)


def veo_export_data():
    """(title, topic, score, prompt) for every run with status 'passed' or a
    final_score >= VEO_MIN_SCORE. Read-only against runs.db."""
    if not STUDIO_DB.exists():
        return []
    rows = rows_to_dicts(ro_query(STUDIO_DB, """
        SELECT topic, final_score, status, artifact_path, finished_at
        FROM runs WHERE status='passed' OR final_score >= ?
        ORDER BY finished_at DESC""", (VEO_MIN_SCORE,)))
    out = []
    for r in rows:
        try:
            score = float(r.get("final_score"))
        except (TypeError, ValueError):
            continue
        if score < VEO_MIN_SCORE:
            continue
        topic = (r.get("topic") or "").strip()
        title = topic or "Untitled"
        art = _artifact_text(r.get("artifact_path"))
        shots = _veo_shots(art) if art else []
        out.append({
            "title": title,
            "topic": topic,
            "score": round(score, 2),
            "prompt": _veo_prompt_block(title, topic, shots),
        })
    return out


def veo_export(fmt="txt"):
    items = veo_export_data()
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    if fmt == "json":
        body = json.dumps({
            "kind": "hermes-veo-prompts",
            "version": 1,
            "exported_at": stamp,
            "count": len(items),
            "items": items,
        }, ensure_ascii=False, indent=2).encode("utf-8")
        return (body, "application/json; charset=utf-8",
                "veo-prompts-%s.json" % _stamp())
    lines = ["# Google Veo - запазени скриптове (passed / score >= 4.0)", "",
             "Един промпт на скрипт - целият блок отива във Veo като един",
             "непрекъснат 10s клип; Then/Finally задават смяната на кадър.", ""]
    for it in items:
        lines.append("## %s  (score %s)" % (it["title"], it["score"]))
        lines.append(it["prompt"])
        lines.append("")
    body = "\n".join(lines).encode("utf-8")
    return (body, "text/plain; charset=utf-8", "veo-prompts-%s.txt" % _stamp())


def veo_task_from_topic(topic):
    """When a Studio run clears the threshold, card it into the Tasks board's
    'Ready for Veo' column so the manual render step is tracked. Idempotent:
    a second passing run on the same topic does not duplicate the card."""
    topic = (topic or "").strip()
    if not topic:
        return {"ok": False, "error": "empty topic"}
    if not STUDIO_DB.exists():
        return {"ok": False, "error": "no runs.db"}
    run = None
    for r in rows_to_dicts(ro_query(STUDIO_DB, """
            SELECT topic, final_score, status, artifact_path
            FROM runs WHERE status='passed' AND topic=?
            ORDER BY finished_at DESC LIMIT 1""", (topic,))):
        run = r
        break
    if not run:
        return {"ok": False, "error": "no passed run for topic"}
    try:
        score = float(run.get("final_score"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "run has no score"}
    if score < VEO_MIN_SCORE:
        return {"ok": False, "error": "score below %.1f" % VEO_MIN_SCORE}
    art = _artifact_text(run.get("artifact_path"))
    shots = _veo_shots(art) if art else []
    prompt = _veo_prompt_block(topic, topic, shots)
    title = "[Veo Ready] %s" % topic[:250]
    now = dt.datetime.now().isoformat(timespec="seconds")
    pot = _trend_potential_for_topic(topic)
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            existing = con.execute(
                "SELECT id FROM tasks WHERE status='ready_for_veo' AND title=?",
                (title,)).fetchone()
            if existing:
                # Idempotent: no duplicate card, but keep its score in sync with
                # the latest passing run's exact final_score.
                con.execute(
                    "UPDATE tasks SET score=?, potential_score=?, updated_at=? WHERE id=?",
                    (score, pot, now, existing[0]))
                con.commit()
                audit_log("veo", "task_updated", details=topic, status="SUCCESS")
                return {"ok": True, "id": existing[0], "created": False}
            tid = uuid.uuid4().hex
            con.execute(
                "INSERT INTO tasks (id,title,status,priority,notes,created_at,score,potential_score) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (tid, title, "ready_for_veo", "high", prompt[:2000], now, score, pot))
            con.commit()
            audit_log("veo", "task_created", details=topic, status="SUCCESS")
        finally:
            con.close()
    return {"ok": True, "id": tid, "created": True}


REASON_BG = {
    "ok": "измерим - критикът е получил черновата",
    "critic_starved": "НЕВАЛИДЕН - измерено, че критикът не е получил черновата",
    "unmeasured": "НЕИЗВЕСТЕН - прогонът е отпреди поправката на usage брояча",
    "no_iterations": "БЕЗ ОЦЕНКА - цикълът е отказал да запише",
    "abandoned": "ИЗОСТАВЕН - процесът е убит, преди да затвори записа си",
}


def run_report_md(run_id):
    run_id = (run_id or "").strip()
    if not run_id:
        return None
    a = studio_analytics()
    run = None
    for r in a.get("runs") or []:
        if r["id"] == run_id or r["id"].startswith(run_id):
            run = r
            break
    if not run:
        return None

    L = ["# %s" % (run["topic"] or "untitled"), ""]
    L.append("| | |")
    L.append("|---|---|")
    L.append("| Прогон | `%s` |" % run["id"])
    L.append("| Дата | %s |" % str(run["created_at"] or "").replace("T", " "))
    L.append("| Домейн | %s |" % run["domain"])
    L.append("| Резултат | **%s** |" % ("минал" if run["status"] == "passed" else "ескалиран"))
    L.append("| Оценка | **%s** / праг %s |" % (
        run["final_score"] if run["final_score"] is not None else "—",
        run["threshold"]))
    L.append("| Рундове | %s / %s |" % (run["rounds_used"], run["max_rounds"]))
    L.append("| Writer | `%s` |" % (run["writer_model"] or "?"))
    L.append("| Critic | `%s` |" % (run["critic_model"] or "?"))
    L.append("| Вход на критика | %s токена |" % run["critic_tokens"])
    L.append("| Валидност | %s |" % REASON_BG.get(run["reason"], run["reason"]))
    L.append("")

    if run["reason"] == "critic_starved":
        L.append("> **Оценките по-долу не значат нищо.** Критикът е получил %d входни "
                 "токена, под прага от %d - тоест не е видял скрипта, който оценява."
                 % (run["critic_tokens"], MIN_CRITIC_INPUT_TOKENS))
        L.append("")
    elif run["reason"] == "unmeasured":
        L.append("> **Оценките по-долу не са проверени.** Прогонът е отпреди поправката "
                 "на usage брояча, тоест нулата не е измерване, а липса на измерване. "
                 "Може да са наред; няма как да се докаже.")
        L.append("")

    if run["axes"]:
        L.append("## Оценки по оси")
        L.append("")
        L.append("| Ос | Оценка | Блокира |")
        L.append("|---|---|---|")
        for k in sorted(run["axes"], key=lambda x: run["axes"][x]):
            L.append("| %s | %.2f | %s |" % (
                k, float(run["axes"][k]), "да" if k in run["blocking"] else ""))
        L.append("")

    if run["trail"]:
        L.append("## Ход на цикъла")
        L.append("")
        for t in run["trail"]:
            L.append("- рунд %s — %.2f%s (вход на критика: %s токена)" % (
                t["round"], float(t["score"] or 0),
                " ✅" if t["passed"] else "", t["critic_tokens"]))
        L.append("")

    text = _artifact_text(run.get("artifact_path"))
    if text:
        L.append("## Скрипт")
        L.append("")
        L.append(text.rstrip())
        L.append("")

    L.append("---")
    L.append("*Hermes Mission Control · %s*"
             % dt.datetime.now().isoformat(timespec="seconds"))
    body = "\n".join(L).encode("utf-8")
    name = re.sub(r"[^0-9A-Za-zА-Яа-я_-]+", "-", (run["topic"] or "run"))[:60].strip("-")
    return body, "text/markdown; charset=utf-8", "%s-%s.md" % (name or "run", run["id"][:8])


def import_prompts(payload):
    sets = (payload or {}).get("sets")
    if not isinstance(sets, list):
        return {"ok": False, "error": "no sets in payload"}
    # Validate limits before any writes, especially before replace wipes data.
    if len(sets) > 500:
        return {"ok": False, "error": "set count limit is 500; nothing saved"}
    try:
        for item in sets:
            if isinstance(item, dict):
                _clean_shots(item.get("shots"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    mode = (payload or {}).get("mode") or "merge"
    added = skipped = 0
    existing = set(s["name"] for s in prompts_list())
    if mode == "replace":
        prompts_wipe()
        existing = set()
    for s in sets[:500]:
        if not isinstance(s, dict):
            skipped += 1
            continue
        name = str(s.get("name") or "").strip()[:200]
        if not name or (mode == "merge" and name in existing):
            skipped += 1
            continue
        r = prompts_create({"name": name, "shots": s.get("shots")})
        if r.get("ok"):
            added += 1
            existing.add(name)
        else:
            skipped += 1
    return {"ok": True, "added": added, "skipped": skipped, "mode": mode}


def import_board(payload):
    tasks = (payload or {}).get("tasks")
    if not isinstance(tasks, list):
        return {"ok": False, "error": "no tasks in payload"}
    mode = (payload or {}).get("mode") or "merge"
    existing = set(t["title"] for t in board_list())
    added = skipped = 0
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            if mode == "replace":
                con.execute("DELETE FROM tasks")
                existing = set()
            now = dt.datetime.now().isoformat(timespec="seconds")
            for t in tasks[:2000]:
                if not isinstance(t, dict):
                    skipped += 1
                    continue
                title = str(t.get("title") or "").strip()[:300]
                if not title or (mode == "merge" and title in existing):
                    skipped += 1
                    continue
                status = t.get("status") if t.get("status") in (
                    "pending", "in_progress", "done") else "pending"
                prio = t.get("priority") if t.get("priority") in (
                    "high", "medium", "low") else "medium"
                con.execute(
                    "INSERT INTO tasks (id,title,status,priority,notes,created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (uuid.uuid4().hex, title, status, prio,
                     str(t.get("notes") or "")[:2000], str(t.get("created_at") or now)))
                existing.add(title)
                added += 1
            con.commit()
        finally:
            con.close()
    return {"ok": True, "added": added, "skipped": skipped, "mode": mode}


# --------------------------------------------------------------------------
# Bulk actions on board.db (+ restore, which is what makes undo possible)
# --------------------------------------------------------------------------

def board_bulk(payload):
    ids = (payload or {}).get("ids")
    action = str((payload or {}).get("action") or "").strip()
    value = (payload or {}).get("value")
    if not isinstance(ids, list) or not ids:
        return {"ok": False, "error": "no ids"}
    ids = [str(i) for i in ids if isinstance(i, (str, int))][:500]
    if not ids:
        return {"ok": False, "error": "no usable ids"}
    marks = ",".join("?" for _ in ids)

    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        con.row_factory = sqlite3.Row
        try:
            # Snapshot first: delete hands the rows back so the UI can offer undo
            # without this file needing a trash table.
            rows = rows_to_dicts(con.execute(
                "SELECT * FROM tasks WHERE id IN (%s)" % marks, ids))
            if action == "delete":
                con.execute("DELETE FROM tasks WHERE id IN (%s)" % marks, ids)
            elif action == "status":
                if value not in ("pending", "in_progress", "done"):
                    return {"ok": False, "error": "bad status"}
                con.execute("UPDATE tasks SET status=?, updated_at=? WHERE id IN (%s)" % marks,
                            [value, dt.datetime.now().isoformat(timespec="seconds")] + ids)
            elif action == "priority":
                if value not in ("high", "medium", "low"):
                    return {"ok": False, "error": "bad priority"}
                con.execute("UPDATE tasks SET priority=?, updated_at=? WHERE id IN (%s)" % marks,
                            [value, dt.datetime.now().isoformat(timespec="seconds")] + ids)
            else:
                return {"ok": False, "error": "unknown action"}
            con.commit()
        finally:
            con.close()
    return {"ok": True, "action": action, "count": len(rows), "rows": rows}


def board_restore(payload):
    rows = (payload or {}).get("tasks")
    if not isinstance(rows, list) or not rows:
        return {"ok": False, "error": "nothing to restore"}
    n = 0
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            for t in rows[:500]:
                if not isinstance(t, dict) or not t.get("id"):
                    continue
                con.execute(
                    "INSERT OR REPLACE INTO tasks "
                    "(id,title,status,priority,notes,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (str(t["id"]), str(t.get("title") or "")[:300],
                     t.get("status") or "pending", t.get("priority") or "medium",
                     str(t.get("notes") or "")[:2000],
                     t.get("created_at") or dt.datetime.now().isoformat(timespec="seconds"),
                     t.get("updated_at")))
                n += 1
            con.commit()
        finally:
            con.close()
    return {"ok": True, "restored": n}


# --------------------------------------------------------------------------
# Batch queue - run a list of topics one after another
# --------------------------------------------------------------------------
#
# This is run-batch20.ps1's job moved into the dashboard. Two decisions worth
# stating, because both are easy to get wrong later:
#
#   * A manual run started from the Studio tab WINS. The queue waits for the
#     slot instead of failing, so a person at the keyboard is never blocked by
#     a background list.
#   * Only a BROKEN run is retried. loop.py exits 0 on pass and 2 on escalation;
#     an escalation is a real result and repeating it just burns tokens to get
#     the same answer. Exit 1 / 130 / crash is what a retry is for.

# --------------------------------------------------------------------------
# Studio batch queue  (DB-backed, 2026-08-16)
#
# The queue used to live in `_queue["items"]`/`_queue["done"]` - plain lists
# that vanished on restart. It is now persisted in board.db.studio_queue so
# a pending batch survives a server restart. _queue here keeps ONLY the live
# coordination flags (single worker, cancel, current) that have no meaning
# across a process boundary.
#
# Retry semantics (the "offline router" requirement): loop.py exits 0 on a
# PASS, 2 on a FAIL/escalation (both are legitimate verdicts -> the item is
# terminal), and 1 on a RouterError / crash (infrastructure). A router that
# is momentarily down must not fail the item permanently: it is reverted to
# 'pending' with an increasing backoff, so it is retried in-batch when the
# router returns, and if the retry budget is spent it still stays 'pending'
# (persisted) for the next batch instead of being dropped.
# --------------------------------------------------------------------------

RETRY_BACKOFF = 10          # seconds between in-batch retry attempts
RETRY_LONG_BACKOFF = 120    # after retries exhausted: keep pending, retry next batch
BACKOFF_MAX_WAIT = 300      # how long a worker parks waiting for a backoff item

# 2026-08-19: a 'processing' row younger than this is NEVER touched by crash
# recovery - it is a row whose claim just committed but whose _queue['current']
# mirror is not set yet (or whose run is legitimately still going). Only older
# rows are treated as crash debris. See _q_recover_stale().
QUEUE_STALE_PROCESS_MIN = 10

_queue_lock = threading.Lock()
_queue = {"running": False, "cancel": False, "current": None,
          "started_at": None, "retries": 1}


def _now_iso():
    return dt.datetime.now().isoformat(timespec="seconds")


def _q_connect():
    con = sqlite3.connect(str(BOARD_DB), timeout=20)
    con.row_factory = sqlite3.Row
    return con


def _q_exec(sql, params=()):
    con = _q_connect()
    try:
        cur = con.execute(sql, params)
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def _q_query(sql, params=()):
    con = _q_connect()
    try:
        return [dict(r) for r in con.execute(sql, params)]
    finally:
        con.close()


def _q_set(qid, **fields):
    if not fields:
        return
    sets, params = [], []
    for k, v in fields.items():
        sets.append("%s=?" % k)
        params.append(v)
    params.append(qid)
    _q_exec("UPDATE studio_queue SET %s WHERE id=?" % ",".join(sets), params)


def _q_claim():
    """Atomically pull the oldest ready 'pending' item and mark it 'processing'.
    Returns the row dict, or None when nothing is claimable right now."""
    con = _q_connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT * FROM studio_queue WHERE status='pending' "
            "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
            "ORDER BY created_at, rowid LIMIT 1", (time.time(),)).fetchone()
        if row:
            con.execute("UPDATE studio_queue SET status='processing', started_at=? "
                        "WHERE id=?", (_now_iso(), row["id"]))
            con.commit()
            return dict(row)
        con.rollback()
        return None
    finally:
        con.close()


def retry_delay(value, now):
    from studio.metrics import finite_number
    epoch = finite_number(value)
    return max(0.0, epoch - now) if epoch is not None else None


def _q_next_due_in():
    """Seconds until the next pending item matures out of its backoff window,
    or None when nothing is pending at all."""
    rows = _q_query("SELECT next_attempt_at FROM studio_queue "
                    "WHERE status='pending' AND next_attempt_at IS NOT NULL")
    if not rows:
        return None
    now = time.time()
    deltas = [d for r in rows
              if (d := retry_delay(r["next_attempt_at"], now)) is not None]
    if not deltas:
        return None
    return max(0.0, min(deltas))


def _q_pending_count():
    row = _q_query("SELECT COUNT(*) AS n FROM studio_queue WHERE status='pending'")
    return int((row or [{"n": 0}])[0]["n"])


def _q_recover_stale():
    """Crash recovery: rows left 'processing' by a server that died mid-run are
    reset to 'pending' so they reprocess. The live in-flight row (mirrored in
    _queue['current']) is left alone.

    2026-08-19: only rows whose started_at is older than QUEUE_STALE_PROCESS_MIN
    minutes are reset. Before this, any 'processing' row not mirrored in
    _queue['current'] was reverted - and there is a real window where that
    condition is TRUE for a healthy row: _q_claim() commits status='processing'
    BEFORE _q_process() sets _queue['current']. A queue_status() poll landing in
    that window used to flip the just-claimed row back to 'pending', so a second
    worker claim could run the same topic twice. Age-gating makes recovery a
    crash-recovery pass, not a race."""
    with _queue_lock:
        cur_topic = (_queue.get("current") or {}).get("topic")
    cutoff = time.time() - QUEUE_STALE_PROCESS_MIN * 60
    if cur_topic is None:
        _q_exec("UPDATE studio_queue SET status='pending', next_attempt_at=NULL "
                "WHERE status='processing' "
                "AND (started_at IS NULL OR started_at < ?)",
                (dt.datetime.fromtimestamp(cutoff).isoformat(timespec="seconds"),))
    else:
        _q_exec("UPDATE studio_queue SET status='pending', next_attempt_at=NULL "
                "WHERE status='processing' AND topic<>? "
                "AND (started_at IS NULL OR started_at < ?)",
                (cur_topic,
                 dt.datetime.fromtimestamp(cutoff).isoformat(timespec="seconds"),))


def _purge_stuck_queue():
    """Maintenance action (2026-08-16, run on demand -- NOT on every startup):
    force-reset the studio batch queue to a clean idle state.

    Unlike _q_recover_stale() (which only recovers rows a CRASHED server left
    'processing' and deliberately leaves the currently in-flight row alone),
    this unconditionally clears every non-terminal row and the in-memory
    _queue state, for the case where the queue itself is wedged/looping and
    needs to be force-unstuck rather than crash-recovered. Returns a dict with
    what it touched so the caller can log an honest audit entry."""
    with _queue_lock:
        _queue["cancel"] = True
        _queue["running"] = False
        _queue["current"] = None
    reset = _q_exec("UPDATE studio_queue SET status='pending', next_attempt_at=NULL "
                    "WHERE status='processing'")
    with _queue_lock:
        _queue["cancel"] = False
    return {"ok": True, "reset_processing_rows": reset}


def queue_status():
    # 2026-08-19: no _q_recover_stale() here anymore. Every UI poll used to run
    # a write transaction against board.db, and a poll landing in the window
    # between _q_claim()'s commit (status='processing') and _q_process()'s
    # setting of _queue['current'] reverted the just-claimed row to 'pending' -
    # a second worker could then claim and run the same topic twice. Recovery
    # now runs at startup (main) and on the purge endpoint only, age-gated by
    # QUEUE_STALE_PROCESS_MIN.
    with _queue_lock:
        cur = _queue["current"]
        # perf: pending list was unbounded (2 rows today, polled every 5s
        # by _qPoll). Cap at 200; count query below stays exact via COUNT(*).
        pending_rows = _q_query(
            "SELECT topic, created_at, next_attempt_at, attempt FROM studio_queue WHERE status='pending' "
            "ORDER BY created_at, rowid LIMIT 200")
        pending = [r["topic"] for r in pending_rows]
        done = _q_query(
            "SELECT topic, attempt, exit_code, last_error AS error, finished_at, created_at, started_at, next_attempt_at "
            "FROM studio_queue WHERE status IN ('completed','failed') "
            "ORDER BY COALESCE(finished_at, created_at) DESC, rowid DESC LIMIT 50")
        running = _queue["running"] or cur is not None
        pending_count = len(pending)
        # ponytail: seconds until next retry, null if none due — O(n) scan, fine at <50 rows
        now = time.time()
        delays = [d for pr in pending_rows
                  if (d := retry_delay(pr.get("next_attempt_at"), now)) is not None]
        next_due_in = int(min(delays)) if delays else None
        # 2026-08-17: once the worker gives up parking for a due backoff item
        # (BACKOFF_MAX_WAIT), `running` goes False while items are still
        # 'pending' - that used to look identical to "batch finished" to the
        # UI. A router outage (OmniRoute down) then hid behind a status label
        # that read as done. last_activity_at is the latest 'queue' audit
        # row (fires on every requeue/deferral, not just terminal ones), so a
        # long gap with pending items still queued is unambiguous evidence of
        # a stalled router, not a finished batch. See board.db.system_audit
        # rows "err=router down or process crash".
        last_activity_at = None
        stalled_minutes = None
        if not running and pending_count:
            rows = _q_query(
                "SELECT MAX(timestamp) AS ts FROM system_audit WHERE actor='queue'")
            last_activity_at = rows[0]["ts"] if rows else None
            if last_activity_at:
                try:
                    # system_audit.timestamp is SQLite's CURRENT_TIMESTAMP,
                    # which is UTC - unlike created_at/_now_iso() elsewhere in
                    # this file, which are naive local time. Compare against
                    # utcnow(), not now(), or this drifts by the local UTC
                    # offset (3h in Europe/Kiev) and over-reports staleness.
                    last_dt = dt.datetime.fromisoformat(last_activity_at)
                    stalled_minutes = max(0, int(
                        (dt.datetime.utcnow() - last_dt).total_seconds() // 60))
                except ValueError:
                    stalled_minutes = None
        return {"running": running,
                "current": cur, "pending": pending, "pending_detailed": pending_rows, "done": done,
                "started_at": _queue["started_at"], "retries": _queue["retries"],
                "pending_count": pending_count, "next_due_in": next_due_in,
                "stalled": bool(not running and pending_count and
                                (stalled_minutes is None or stalled_minutes >= 5)),
                "last_activity_at": last_activity_at,
                "stalled_minutes": stalled_minutes}


def queue_cancel():
    with _queue_lock:
        _queue["cancel"] = True
        dropped = _q_exec("DELETE FROM studio_queue WHERE status='pending'")
        running = _queue["running"]
    # The process already in flight is deliberately left alone: killing a model
    # call mid-stream leaves a half-written row and buys nothing.
    return {"ok": True, "dropped": dropped, "note": "current run finishes",
            "was_running": running}


def _selfimprove_paths():
    """Пътища към selfimprove данни — една истина с __init__.py."""
    si = pathlib.Path(__file__).resolve().parent / "studio" / "selfimprove"
    return {
        "ledger": si.parent.parent / "studio" / "knowledge" / "self-improve" / "ledger.jsonl",
        "calib_dir": si.parent.parent / "studio" / "knowledge" / "calibration",
        "cycles_dir": si / "cycles",
    }


def selfimprove_status():
    """Агрегат за панел #si-panel — делегира към studio.selfimprove.status()."""
    try:
        si_dir = str(pathlib.Path(__file__).resolve().parent / "studio" / "selfimprove")
        if si_dir not in sys.path:
            sys.path.insert(0, si_dir)
        from studio.selfimprove import status as si_status
        return si_status(pathlib.Path(__file__).resolve().parent)
    except Exception as e:
        return {"ok": False, "error": str(e)}


def calibration_status():
    """Последен calibration файл или null."""
    try:
        p = _selfimprove_paths()
        if p["calib_dir"].exists():
            calib_files = sorted(p["calib_dir"].glob("calib-*.json"))
            if calib_files:
                try:
                    return {"ok": True, "data": json.loads(calib_files[-1].read_text(encoding="utf-8"))}
                except (json.JSONDecodeError, OSError):
                    pass
        return {"ok": True, "data": None}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _slot_free():
    with _jobs_lock:
        return not any(j["proc"].poll() is None for j in _jobs.values())


def _wait_for_slot(limit_s=1800):
    t0 = time.time()
    while time.time() - t0 < limit_s:
        if _slot_free():
            return True
        with _queue_lock:
            if _queue["cancel"]:
                return False
        time.sleep(3)
    return False


def _run_and_wait(topic, domain, writer, critic, timeout, prompt_suffix=None,
                  keyword_cluster=None, queue_id=None, target=None,
                  requested_arc=None, rubric_sha256=None,
                  writer_provider=None, critic_provider=None):
    if not _wait_for_slot():
        return {"ok": False, "error": "no free slot"}
    res = studio_start(topic, domain, writer, critic, timeout,
                       prompt_suffix=prompt_suffix,
                       keyword_cluster=keyword_cluster, queue_id=queue_id,
                       target=target, requested_arc=requested_arc,
                       rubric_sha256=rubric_sha256,
                       writer_provider=writer_provider,
                       critic_provider=critic_provider)
    if not res.get("ok"):
        return res
    jid = res["job_id"]
    deadline = time.time() + int(timeout) + 900
    while time.time() < deadline:
        with _jobs_lock:
            j = _jobs.get(jid)
            rc = j["proc"].poll() if j else -1
        if rc is not None:
            return {"ok": True, "job_id": jid, "exit_code": rc}
        time.sleep(3)
    return {"ok": True, "job_id": jid, "exit_code": None, "error": "timed out waiting"}


def _q_process(row):
    """Run one queue item to a terminal state (completed/failed) or revert it
    to 'pending' when the router is unreachable."""
    qid = row["id"]
    topic = row["topic"]
    with _queue_lock:
        _queue["current"] = {"topic": topic, "attempt": 1}
    try:
        budget = min(4, int(row["max_retries"] or 1) + 1)
        attempt = 1
        while attempt <= budget:
            if _queue["cancel"]:
                _q_finish(qid, attempt, None, "cancelled before start")
                audit_log("queue", "item_cancelled", details=topic, status="SUCCESS")
                return
            with _queue_lock:
                if _queue["current"]:
                    _queue["current"]["attempt"] = attempt
            r = _run_and_wait(row["topic"], row["domain"], row["writer"],
                              row["critic"], row["timeout"],
                              row.get("prompt_suffix"),
                              row.get("keyword_cluster"),
                              queue_id=row["id"],
                              target=row.get("target"),
                              requested_arc=row.get("requested_arc"),
                              rubric_sha256=row.get("rubric_sha256"),
                              writer_provider=row.get("writer_provider"),
                              critic_provider=row.get("critic_provider"))
            ec = r.get("exit_code") if r.get("ok") else None
            if r.get("ok") and ec in (0, 2):
                # 0 PASS / 2 FAIL-or-escalation: both are legitimate verdicts
                # from the subprocess -> the item is terminal.
                if ec == 0:
                    # A clean pass -> card it into the Tasks board's
                    # "Ready for Veo" column (idempotent per topic).
                    try:
                        veo_task_from_topic(row["topic"])
                    except Exception as e:  # never wedge the queue on a card
                        print("veo task error: %r" % e)
                _q_finish(qid, attempt, ec, r.get("error"))
                audit_log("queue", "item_finished",
                          details="%s exit=%s" % (topic, ec),
                          status="SUCCESS" if ec == 0 else "FAIL")
                return
            # Everything else is infrastructure: the router is down (exit 1),
            # the subprocess crashed, the slot never freed, or we timed out
            # waiting. None of those is a quality verdict - never drop the item.
            err = r.get("error") or "router down or process crash"
            if attempt < budget:
                _q_requeue(qid, attempt, ec, err, RETRY_BACKOFF)
                audit_log("queue", "item_requeued",
                          details="%s attempt=%d err=%s" % (topic, attempt, err),
                          status="FAIL")
                time.sleep(RETRY_BACKOFF)
                attempt += 1
                continue
            # Retry budget spent and the router is still not answering. Do NOT
            # fail it permanently: keep it 'pending' so a later batch picks it
            # up (this is the offline-router requirement).
            _q_requeue(qid, attempt, ec, err, RETRY_LONG_BACKOFF)
            audit_log("queue", "item_deferred",
                      details="%s budget spent err=%s" % (topic, err),
                      status="FAIL")
            return
    finally:
        with _queue_lock:
            if _queue["current"] and _queue["current"].get("topic") == topic:
                _queue["current"] = None


def _q_finish(qid, attempt, exit_code, error):
    status = "completed" if exit_code == 0 else "failed"
    _q_set(qid, status=status, attempt=attempt, exit_code=exit_code,
           last_error=error, finished_at=_now_iso(), next_attempt_at=None)


def _q_requeue(qid, attempt, exit_code, error, backoff=RETRY_BACKOFF):
    next_at = time.time() + backoff if backoff > 0 else None
    _q_set(qid, status="pending", attempt=attempt, exit_code=exit_code,
           last_error=error, finished_at=None, next_attempt_at=next_at)


def _queue_worker():
    idle_deadline = time.time() + BACKOFF_MAX_WAIT
    try:
        while not _queue["cancel"]:
            item = _q_claim()
            if item is not None:
                idle_deadline = time.time() + BACKOFF_MAX_WAIT
                _q_process(item)
                continue
            # Nothing claimable right now - wait for a backoff item to mature,
            # or retire when no pending work remains.
            if _queue["cancel"]:
                break
            wait = _q_next_due_in()
            if wait is None:
                break  # queue genuinely empty -> this worker is done
            if wait <= 0:
                continue
            if time.time() + wait > idle_deadline:
                # Too long to park; the item stays 'pending' (persisted) and a
                # later batch / restart processes it.
                break
            time.sleep(min(wait, 5.0))
    finally:
        with _queue_lock:
            _queue["running"] = False
            _queue["cancel"] = False
            _queue["current"] = None


def _q_maybe_start():
    """Reach back into the DB on startup and resume anything left pending by a
    previous server process - this is what makes the queue survive a restart."""
    with _queue_lock:
        if _queue["running"] or _q_pending_count() == 0:
            return
        _queue["running"] = True
        _queue["cancel"] = False
        _queue["started_at"] = time.time()
    threading.Thread(target=_queue_worker, daemon=True).start()


def queue_start(payload):
    topics_out = (payload or {}).get("topics")
    raw = topics_out if isinstance(topics_out, list) else ([topics_out] if isinstance(topics_out, str) else None)
    # 2026-09-18: run metadata for traceability (microtask 3).
    # Unknown historical stays unknown -> defaults to None.
    _target = (payload or {}).get("target")
    _requested_arc = (payload or {}).get("requested_arc")
    _rubric_sha256 = (payload or {}).get("rubric_sha256")
    if isinstance(raw, str):
        raw = [ln for ln in raw.splitlines()]
    if not isinstance(raw, list):
        return {"ok": False, "error": "no topics"}
    topics = []
    for t in raw[:100]:
        t = str(t or "").strip()
        if t and not t.startswith("#"):
            topics.append(t[:500])
    if not topics:
        return {"ok": False, "error": "no usable topics"}

    n = len(topics)
    try:
        retries = max(0, min(3, int((payload or {}).get("retries", 1))))
    except (TypeError, ValueError):
        retries = 1
    domain = (payload or {}).get("domain") or "video"
    writer = (payload or {}).get("writer") or None
    critic = (payload or {}).get("critic") or None
    # 2026-09-29: role providers ride WITH the pair, per row, so a batch run
    # routes to the same endpoints the Studio dropdowns showed (the batch
    # posts writer/critic from those selects too). Invalid/absent -> NULL,
    # which makes studio_start fall back to the saved role provider.
    def _role_prov(key):
        v = (payload or {}).get(key)
        v = v.strip() if isinstance(v, str) else ""
        return v if v in PROVIDERS else None
    writer_provider = _role_prov("writer_provider")
    critic_provider = _role_prov("critic_provider")
    try:
        timeout = max(30, min(1800, int((payload or {}).get("timeout") or 300)))
    except (TypeError, ValueError):
        timeout = 300
    now = _now_iso()

    prompt_suffix = (payload or {}).get("prompt_suffix") or None
    if prompt_suffix:
        prompt_suffix = str(prompt_suffix)[:2000]
    keyword_cluster = (payload or {}).get("keyword_cluster") or None
    if keyword_cluster:
        keyword_cluster = str(keyword_cluster)[:2000]
    # 2026-08-19: INSERT OR IGNORE never fired - the PK is a fresh uuid, so
    # nothing ever collided and the same topic could be queued twice (nightly
    # cron + a manual add, or a double click). Dedup by casefolded topic
    # against (a) earlier topics in THIS payload and (b) existing
    # pending/processing rows; duplicates are skipped and counted, matching
    # trends_use()'s pending/processing-only semantics.
    queue_ids = []
    with _queue_lock:
        was_running = _queue["running"]
        seen = {str(t["topic"]).strip().casefold() for t in _q_query(
            "SELECT topic FROM studio_queue WHERE status IN ('pending','processing')")}
        skipped_dupes = 0
        for t in topics:
            key = t.casefold()
            if key in seen:
                skipped_dupes += 1
                # Reuse the existing queue_id so the caller gets
                # a stable reference (idempotent enqueue).
                _existing = _q_query(
                    "SELECT id FROM studio_queue WHERE topic = ?", (t,))
                queue_ids.append(_existing[0]["id"] if _existing else None)
                continue
            seen.add(key)
            _qid = uuid.uuid4().hex
            queue_ids.append(_qid)
            try:
                _q_exec("INSERT INTO studio_queue "
                "(id, topic, status, domain, writer, critic, timeout, "
                "max_retries, attempt, created_at, prompt_suffix, keyword_cluster, "
                "target, requested_arc, rubric_sha256, writer_provider, "
                "critic_provider) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (_qid, t, "pending", domain, writer, critic,
                 timeout, retries, 0, now, prompt_suffix, keyword_cluster,
                 _target, _requested_arc, _rubric_sha256,
                 writer_provider, critic_provider))
            except sqlite3.IntegrityError:
                # Topic already in queue (race or duplicate) —
                # reuse the existing queue_id instead of failing.
                _existing = _q_query(
                    "SELECT id FROM studio_queue WHERE topic = ?", (t,))
                _qid = _existing[0]["id"] if _existing else _qid
                queue_ids[-1] = _qid
        queued_n = n - skipped_dupes
        if was_running:
            return {"ok": True, "queued": queued_n, "appended": True,
                    "skipped_dupes": skipped_dupes, "queue_ids": queue_ids}
        if queued_n == 0:
            return {"ok": True, "queued": 0, "appended": False,
                    "skipped_dupes": skipped_dupes,
                    "note": "all topics already pending or processing",
                    "queue_ids": queue_ids}
        _queue["running"] = True
        _queue["cancel"] = False
        _queue["started_at"] = time.time()
        _queue["retries"] = retries

    threading.Thread(target=_queue_worker, daemon=True).start()
    return {"ok": True, "queued": queued_n, "appended": False,
            "skipped_dupes": skipped_dupes, "queue_ids": queue_ids}


# --------------------------------------------------------------------------
# Nightly automated Trends -> Studio queue (2026-08-16)
#
# A background daemon checks the clock every 30s and, on the FIRST tick inside
# the configured HH:MM window of a given day, pushes the top N "viral"
# keywords that have not yet been processed into board.db.studio_queue.
#   * "viral"      = ranked by search volume desc (same sort the Trends tab
#                    uses), tie-broken by growth %. A keyword the UI shows at
#                    the top is exactly what should be auto-generated.
#   * "unprocessed" = the term text is absent (casefold) from the ENTIRE
#                    studio_queue history AND not already carded as
#                    'ready_for_veo' in tasks - so a keyword handled on one
#                    night is not re-fed the next. This is wider than
#                    trends_use()'s pending/processing-only check on purpose.
# Kill-switch HMC_NIGHTLY_CRON=0. At: HMC_NIGHTLY_CRON_AT "HH:MM" (default
# 02:00). Count: HMC_NIGHTLY_CRON_TOP (default 3).
# --------------------------------------------------------------------------
NIGHTLY_CRON_INTERVAL_S = 30
NIGHTLY_CRON_TOP = int(os.environ.get("HMC_NIGHTLY_CRON_TOP", "3"))
# Raw screenshot/OCR extractions spill fragments that only burn Studio tokens
# (e.g. 'cute dog and p'). Minimum length + no lone trailing letter.
_KEYWORD_MIN_LEN = int(os.environ.get("HMC_NIGHTLY_CRON_MINLEN", "8"))
# High content-gap threshold for the nightly cron: keywords are ranked by the
# trends opportunity score and only those at/above this floor are auto-fed to
# the Studio, so every nightly run targets an untouched niche, not a crowded one.
_MIN_POTENTIAL = float(os.environ.get("HMC_NIGHTLY_CRON_MIN_POTENTIAL", "2.0"))
# Injected verbatim into the Writer system prompt for cron-originated runs so the
# first shot lands the searchable keyword on screen (mandatory SEO anchor).
SEO_MANDATORY_ANCHOR = ("Mandatory SEO Anchor: Display the exact keyword "
                        "on-screen during Shot 1 (0-2s).")



def _is_good_keyword(term):
    """True only for terms unlikely to be an OCR/screenshot fragment. Rejects
    terms shorter than _KEYWORD_MIN_LEN chars, or ending in a lone trailing
    letter ('cute dog and p' -> ' p'), which gain Studio nothing but cost a run."""
    t = (term or "").strip()
    if len(t) < _KEYWORD_MIN_LEN:
        return False
    if re.search(r"\s[a-z]$", t, re.IGNORECASE):
        return False
    return True


def _nightly_cron_at():
    """Resolve the fire time (HH, MM) from HMC_NIGHTLY_CRON_AT or default 02:00."""
    raw = os.environ.get("HMC_NIGHTLY_CRON_AT", "02:00")
    try:
        hh, mm = raw.strip().split(":")
        return int(hh) % 24, int(mm) % 60
    except (ValueError, TypeError):
        return 2, 0


def _trends_viral_unprocessed(top):
    """Top `top` trending keywords from the Trends table that have never been
    queued or carded. Best-effort; silently ignores malformed terms."""
    # Everything ever queued (any status) counts as processed.
    existing_fold = {str(r["topic"]).casefold()
                     for r in _q_query("SELECT topic FROM studio_queue")}
    # A keyword already carded into the 'Ready for Veo' column is processed
    # too, otherwise every night would re-enqueue what it already handled.
    carded_fold = set()
    with _board_lock:
        con = sqlite3.connect(str(BOARD_DB), timeout=20)
        try:
            titles = [str(r[0]) for r in con.execute(
                "SELECT title FROM tasks WHERE status='ready_for_veo'")]
        finally:
            con.close()
    for title in titles:
        if title.lower().startswith("[veo ready] "):
            carded_fold.add(title[len("[veo ready] "):].casefold())

    # term.casefold -> {term, vol, g, cr, pot}; keep the max-volume occurrence
    # of a term when it appears in several snapshots, carrying its creators +
    # computed potential score from that SAME snapshot (not a cross-snapshot mix).
    seen = {}
    for snap in trends_list():
        for t in snap.get("terms") or []:
            term = (t.get("term") or "").strip()
            if not _is_good_keyword(term):
                continue
            try:
                vol = float(t.get("volume") or 0)
            except (TypeError, ValueError):
                vol = 0.0
            try:
                g = float(t.get("growth_pct") or 0)
            except (TypeError, ValueError):
                g = 0.0
            try:
                cr = float(t.get("creators") or 0)
            except (TypeError, ValueError):
                cr = 0.0
            key = term.casefold()
            if key not in seen or vol > seen[key]["vol"]:
                seen[key] = {"term": term, "vol": vol, "g": g, "cr": cr,
                             "pot": _potential_score(vol, cr, g)}

    cands = [v for v in seen.values()
             if v["term"].casefold() not in existing_fold
             and v["term"].casefold() not in carded_fold
             and v["pot"] >= _MIN_POTENTIAL]
    # Content-gap ordering: potential score desc (primary), then volume desc,
    # then growth desc. A high-potential untouched niche outranks a crowded
    # keyword even if the latter has more raw search volume.
    cands.sort(key=lambda v: (-v["pot"], -v["vol"], -v["g"],
                              v["term"].casefold()))
    return [c["term"] for c in cands[:top]]


def _nightly_cron_fire():
    """Run once per day at the configured time. Best-effort: never let a queue
    error take the server down."""
    topics = _trends_viral_unprocessed(NIGHTLY_CRON_TOP)
    if not topics:
        audit_log("nightly-cron", "fired", details="no unprocessed viral keywords",
                  status="SUCCESS")
        print("[nightly] 02:00 tick - no unprocessed viral keywords")
        return
    # 2026-08-22: one queue_start() call per topic, not one batched call -
    # queue_start applies a single keyword_cluster value to every row in its
    # INSERT loop, so a batched call would give all NIGHTLY_CRON_TOP topics
    # the SAME cluster. Per-topic calls let each term carry its own related
    # terms (see _trend_related_for).
    queued_ok = 0
    for term in topics:
        r = queue_start({"topics": [term], "retries": 1,
                         "prompt_suffix": SEO_MANDATORY_ANCHOR,
                         "keyword_cluster": _trend_related_for(term) or None})
        if r.get("ok"):
            queued_ok += 1
    audit_log("nightly-cron", "fired",
              details="queued=%d/%d terms=%r" % (queued_ok, len(topics), topics),
              status="SUCCESS" if queued_ok == len(topics) else "PARTIAL")
    print("[nightly] 02:00 tick - queued %d/%d: %r" % (
        queued_ok, len(topics), topics))


def _nightly_cron_loop():
    """Background daemon: on the first tick inside the configured HH:MM window
    of each day, feed Trends keywords into the Studio queue."""
    hh, mm = _nightly_cron_at()
    fired_day = None
    while True:
        time.sleep(NIGHTLY_CRON_INTERVAL_S)
        now = dt.datetime.now()
        if (now.hour, now.minute) != (hh, mm):
            fired_day = None
            continue
        key = now.date().isoformat()
        if fired_day == key:
            continue  # already fired today
        try:
            _nightly_cron_fire()
        except Exception as exc:  # noqa: BLE001 - never take the server down
            print("[nightly] failed: %s: %s" % (type(exc).__name__, exc))
        fired_day = key


# --------------------------------------------------------------------------
# Snapshot
# --------------------------------------------------------------------------

# 2026-08-19: one shared snapshot per SSE_INTERVAL window. build_snapshot()
# walks every Hermes DB (including a 30-day heatmap query over messages), and
# _sse() used to rebuild it for EVERY connected client every 5s - three open
# tabs meant three parallel full builds. The cache is guarded by a semaphore
# so concurrent readers wait for one build instead of racing their own; the
# first reader in an expired window rebuilds, everyone else reuses.
_snapshot_cache = {"built_at": 0.0, "payload": None}
_snapshot_sem = threading.Semaphore()


def get_snapshot():
    """Return a snapshot at most SSE_INTERVAL old (shared across clients)."""
    now = time.time()
    if (_snapshot_cache["payload"] is not None
            and now - _snapshot_cache["built_at"] < SSE_INTERVAL):
        return _snapshot_cache["payload"]
    with _snapshot_sem:
        # Re-check inside the lock: N waiters were all stale on entry, but
        # only the first one to hold the semaphore needs to build.
        now = time.time()
        if (_snapshot_cache["payload"] is not None
                and now - _snapshot_cache["built_at"] < SSE_INTERVAL):
            return _snapshot_cache["payload"]
        snap = build_snapshot()
        _snapshot_cache["built_at"] = time.time()
        _snapshot_cache["payload"] = snap
        return snap


def build_snapshot():
    sess = safe(sessions_data)
    act = safe(activity_data)
    events = safe(event_counts)
    stats = {"messages": 0, "tool_calls": 0, "sessions": 0, "failed": 0,
             "events": 0, "events_by_role": {}}
    if isinstance(sess, dict) and isinstance(sess.get("totals"), dict):
        stats["messages"] = sess["totals"].get("messages", 0)
        stats["tool_calls"] = sess["totals"].get("tool_calls", 0)
        stats["sessions"] = sess.get("count", 0)
    if isinstance(events, dict) and "total" in events:
        stats["events"] = events["total"]
        stats["events_by_role"] = events.get("by_role", {})
    if isinstance(act, list):
        stats["failed"] = sum(1 for a in act if a.get("status") == "failed")

    return {
        "ts": time.time(),
        "build": HMC_BUILD,
        "started_at": START_TS,
        "pid": os.getpid(),
        "hermes_home": str(HERMES_HOME),
        "hermes_home_ok": hpath("state.db").exists(),
        "gateway": safe(gateway_data),
        "host": safe(host_health),
        "sessions": sess,
        "events": events,
        "models": safe(models_data),
        "activity": act,
        "tools": safe(tools_data),
        "activity_by_day": safe(activity_by_day),
        "activity_heatmap": safe(activity_heatmap),
        "kanban": safe(kanban_data),
        "agents": safe(agents_data),
        "projects": safe(projects_data),
        "crons": safe(crons_data),
        "skills": safe(skills_data),
        "memories": safe(memories_data),
        "content": safe(content_data),
        "backups": safe(backups_data),
        "studio": safe(studio_data),
        "stats": stats,
    }


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

class RobustThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that survives client-side socket aborts.

    On Windows, bulk base64 uploads (e.g. screenshot streams) that get cut off
    mid-transfer surface as ConnectionAbortedError (WinError 10053) rather than
    the plain ConnectionResetError/BrokenPipeError seen elsewhere. socketserver
    only wraps finish_request() in try/except -> handle_error(); it does NOT
    wrap shutdown_request() (the socket-close step run in a `finally`), so a
    close-time abort on an already-dead connection can propagate out of the
    per-request thread uncaught. None of this is an application bug - it's
    just a client that went away - so both paths are logged quietly instead of
    dumping a traceback or taking a worker thread down.
    """

    daemon_threads = True
    allow_reuse_address = True

    _QUIET_EXC = (ConnectionAbortedError, ConnectionResetError,
                  BrokenPipeError, TimeoutError, socket.timeout)

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, self._QUIET_EXC):
            print("[server] socket abort from %s (%s) - ignored" %
                  (client_address, exc.__class__.__name__))
            try:
                audit_log("server", "socket_abort",
                          details="%s from %s" % (exc.__class__.__name__, client_address),
                          status="SUCCESS")
            except Exception:  # noqa: BLE001 - audit must never crash a worker
                pass
            return
        super().handle_error(request, client_address)

    def shutdown_request(self, request):
        try:
            super().shutdown_request(request)
        except self._QUIET_EXC as exc:
            print("[server] socket abort while closing connection (%s) - ignored" %
                  exc.__class__.__name__)


def promptor_call(provider, payload, timeout):
    # Explicit provider binding: never use shared fallback transport.
    if provider == "openrouter":
        if not os.environ.get("OPENROUTER_API_KEY", "").strip():
            raise PermissionError("OpenRouter credential missing")
        base = "https://openrouter.ai/api/v1"
    elif provider == "opencode-go":
        # 2026-09-21: OpenCode Go (OpenAI-съвместим zen/go). Отделен акаунт -
        # без cross-fallback към OpenRouter/OmniRoute ключ. UA е задължителен:
        # Cloudflare пред opencode.ai връща 403 на Python-urllib.
        spec = PROVIDERS["opencode-go"]
        key = os.environ.get(spec["key_env"], "").strip()
        if not key:
            raise PermissionError("OpenCode Go credential missing")
        return _router_call_once(spec["base"], payload, timeout, key=key,
                                 extra_headers={"User-Agent": UA_HEADER,
                                                "x-opencode-session": OPENCODE_GO_SESSION})
    elif provider == "omniroute":
        if not (os.environ.get("OMNIROUTE_API_KEY") or os.environ.get("OMNI_API_KEY")):
            raise PermissionError("OmniRoute credential missing")
        base = ROUTER_BASE
        parsed = urlparse(base)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("OmniRoute must be local")
    else:
        raise ValueError("invalid provider")
    return _router_call_once(base, payload, timeout)


class Handler(BaseHTTPRequestHandler):
    server_version = "HermesMissionControl/1.0"

    # Bounds how long a single client connection can sit idle mid-request
    # (e.g. a stalled large base64 screenshot upload) before the socket read
    # gives up with a timeout instead of hanging a worker thread forever.
    timeout = 30

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # -- helpers -----------------------------------------------------------
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str))

    def _download(self, triple):
        """triple = (bytes, content_type, filename), or None for 404."""
        if not triple:
            return self._json({"error": "not found"}, 404)
        body, ctype, name = triple
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""
        except (ValueError, OSError):
            return b""

    @staticmethod
    def _content_path(agent, fname):
        """Directory-traversal guard: fixed agent list + strict filename shape."""
        if agent not in AGENT_ORDER + AGENT_NAMES:
            return None
        if not fname or "/" in fname or "\\" in fname or ".." in fname:
            return None
        if not fname.endswith(".md"):
            return None
        return hpath(CONTENT_DIRNAME, agent, fname)

    # -- routes ------------------------------------------------------------
    @_timed_dispatch
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)

        if u.path == "/promptor.html":
            return self._send(200, (HERE / "promptor.html").read_bytes(), "text/html; charset=utf-8")
        if u.path in ("/api/promptor/defaults", "/api/promptor/presets"):
            from studio.promptor_api import dispatch
            code, result = dispatch(sys.modules[__name__], u.path)
            return self._json(result, code)

        if u.path == "/":
            f = HERE / "index.html"
            if not f.exists():
                return self._send(500, "index.html not found next to server.py", "text/plain")
            return self._send(200, f.read_bytes(), "text/html; charset=utf-8")

        # Static HTML pages served next to server.py. Whitelisted by name -
        # no path traversal, no directory listing, no arbitrary file reads.
        if u.path == "/parser.js":
            f = HERE / "parser.js"
            if not f.exists():
                return self._send(404, "parser.js not found", "text/plain")
            return self._send(200, f.read_bytes(), "text/javascript; charset=utf-8")

        if u.path in ("/library.html", "/library"):
            f = HERE / "library.html"
            if not f.exists():
                return self._send(404, "library.html not found", "text/plain")
            return self._send(200, f.read_bytes(), "text/html; charset=utf-8")

        if u.path == "/api/snapshot":
            return self._json(safe(get_snapshot))
        if u.path == "/api/overview/detail":
            return self._json(safe(overview_detail_data))

        if u.path == "/api/board":
            return self._json(board_list())
        if u.path == "/api/trends":
            return self._json(trends_list())
        if u.path == "/api/trends/status":
            return self._json(trends_status())
        if u.path == "/api/trends/suggest":
            # live Google suggest proxy — no key, public endpoint; server proxies to avoid CORS
            term = (q.get("q") or [""])[0].strip()[:80]
            if not term:
                return self._json({"ok": True, "suggestions": []})
            try:
                import urllib.request, json as _json
                url = "https://suggestqueries.google.com/complete/search?client=firefox&q=" + __import__('urllib.parse').parse.quote(term)
                with urllib.request.urlopen(url, timeout=4) as r:
                    data = _json.loads(r.read().decode('utf-8', errors='ignore'))
                    sug = data[1] if len(data)>1 and isinstance(data[1], list) else []
                    return self._json({"ok": True, "suggestions": sug[:8]})
            except Exception as e:
                return self._json({"ok": False, "error": str(e)[:200], "suggestions": []})
        if u.path == "/api/chat":
            return self._json(chat_list())

        if u.path == "/api/system/audit":
            return self._json(system_audit_list(
                (q.get("limit") or ["50"])[0],
                actor=(q.get("actor") or [None])[0],
                action=(q.get("action") or [None])[0],
                status=(q.get("status") or [None])[0],
                offset=(q.get("offset") or ["0"])[0]))

        # 2026-09-30 (payload-v2): grouped LIKE search for the
        # command palette -> {ok, q, count, items, groups}.
        if u.path == "/api/search":
            return self._json(search_all(
                (q.get("q") or [""])[0],
                (q.get("limit") or ["20"])[0]))

        if u.path == "/api/health":
            return self._json(safe(health_data))

        if u.path == "/api/prompts":
            return self._json(prompts_list())

        if u.path == "/api/studio/jobs":
            return self._json(studio_jobs())

        if u.path == "/api/studio/selfimprove":
            return self._json(safe(selfimprove_status))

        if u.path == "/api/studio/calibration":
            return self._json(calibration_status())

        if u.path == "/api/models":
            return self._json(models_list())

        # 2026-09-21: агрегат за таб Настройки (провайдъри + роли + агенти).

        # MOD-004 CP-002 (2026-10-20): the single source of truth for the
        # dashboard thresholds (score gate from rubrics.json + publish floor).
        if u.path == "/api/studio/config":
            return self._json(safe(studio_config_read))
        if u.path == "/api/settings":
            return self._json(settings_read())

        if u.path == "/api/model-config":
            return self._json(model_config_read())

        # 2026-09-21 (Фаза 5.4): списъкът с рендер прегледи беше само в do_POST.
        # Планът го иска GET (`readModule`), а инструментите за проверка пращат
        # GET -> 404. POST-ът остава за обратна съвместимост.
        if u.path == "/api/render-reviews":
            return self._json(render_review_list())

        # 2026-09-21 (Фаза 5.5): каталогът с арки също беше само POST. Четенето
        # на каталог е GET; POST-ът остава заради стари клиенти.
        if u.path == "/api/arc-catalog":
            return self._json(arc_catalog())

        if u.path == "/api/content/read":
            p = self._content_path((q.get("agent") or [""])[0], (q.get("file") or [""])[0])
            if p is None:
                return self._json({"error": "invalid path"}, 400)
            if not p.exists():
                return self._json({"error": "not found"}, 404)
            return self._json({"text": p.read_text(encoding="utf-8", errors="replace")})

        if u.path == "/api/agents/status":
            return _handle_agents_status(self, q)

        # -- analytics, queue, exports (added 11.08.2026) --------------------
        # Analytics is a separate endpoint on purpose: it walks every row in
        # runs.db, and the SSE snapshot goes out every 5 seconds. Folding it
        # into build_snapshot() would pay that cost forever for a tab nobody
        # is looking at most of the time.
        if u.path == "/api/studio/analytics":
            return self._json(safe(studio_analytics))

        if u.path == "/api/studio/analyst":
            return self._json(safe(studio_analyst))

        if u.path == "/api/studio/queue":
            return self._json(queue_status())

        if u.path == "/api/studio/rejected":
            return self._download(rejected_draft((q.get("id") or [""])[0]))

        if u.path == "/api/studio/report":
            return self._download(run_report_md((q.get("id") or [""])[0]))

        # 2026-09-30 (payload-v2): per-shot diff of two runs veo scripts
        # -> {"ok": true, "a": {...}, "b": {...}} | {"ok": false, "error":...}
        if u.path == "/api/studio/shots-diff":
            return self._json(studio_shots_diff(
                (q.get("run_a") or [""])[0], (q.get("run_b") or [""])[0]))

        if u.path == "/api/studio/export-veo":
            return self._download(veo_export((q.get("fmt") or ["txt"])[0]))

        if u.path == "/api/export/runs":
            return self._download(export_runs(
                (q.get("fmt") or ["csv"])[0],
                (q.get("valid") or ["0"])[0] in ("1", "true", "yes")))

        if u.path == "/api/export/board":
            return self._download(export_board((q.get("fmt") or ["csv"])[0]))

        if u.path == "/api/export/prompts":
            return self._download(export_prompts())

        if u.path == "/events":
            return self._sse()

        # 2026-09-08: Fantastic H3 bridge endpoints (read-only validate + meta)
        # 2026-09-08: Fantastic vendored web assets — guide + promptbuilder previews
        if u.path == "/fantastic/guide":
            f = HERE / "studio" / "comfy_fantastic" / "web" / "video-prompt-writing-guide.html"
            if not f.exists():
                return self._json({"error": "guide not found"}, 404)
            return self._send(200, f.read_bytes(), "text/html; charset=utf-8")
        if u.path.startswith("/fantastic/web/"):
            # path containment: only serve files inside studio/comfy_fantastic/web
            rel = u.path[len("/fantastic/web/"):].lstrip("/")
            if ".." in rel or rel.startswith("/"):
                return self._json({"error": "not found"}, 404)
            f = HERE / "studio" / "comfy_fantastic" / "web" / rel
            try:
                real = f.resolve()
                root = (HERE / "studio" / "comfy_fantastic" / "web").resolve()
                if root not in real.parents and real != root:
                    return self._json({"error": "not found"}, 404)
            except Exception:
                return self._json({"error": "not found"}, 404)
            if not f.exists() or not f.is_file():
                return self._json({"error": "not found"}, 404)
            ctype = "text/html; charset=utf-8" if f.suffix==".html" else "application/javascript" if f.suffix==".js" else "text/plain"
            return self._send(200, f.read_bytes(), ctype)

        if u.path == "/api/h3/fantastic/status":
            return self._json({"ok": _H3_FANTASTIC_OK, "build": HMC_BUILD, "vendored": _H3_FANTASTIC_OK})
        if u.path == "/api/h3/fantastic/limits":
            try:
                mode = (q.get("mode") or ["REF"])[0]
                # 2026-09-21: тук стоеше буквалният '{"mode":"%s"}' БЕЗ
                # форматиране, тоест _infer_mode виждаше mode="%s", не го
                # намираше в MODE_LIMITS и връщаше T2VA -> всички лимити 0 за
                # всеки mode. Дефектът изглеждаше като валиден отговор.
                if mode not in _H3_MODES:
                    mode = "REF"
                lim = _h3_validate("", json.dumps({"mode": mode})).get("limits", {}) if _h3_validate else {}
                # fallback if mode not in limits
                if not lim and _h3_validate:
                    lim = _h3_validate("", json.dumps({"mode": "REF"})).get("limits", {})
                return self._json({"mode": mode, "limits": lim, "ok": _H3_FANTASTIC_OK})
            except Exception as e:
                return self._json({"error": str(e)}, 500)

        return self._json({"error": "not found"}, 404)

    def _drain_body(self):
        """Consume unread POST bytes so Windows does not abort the socket (10053)."""
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = 0
        # Cap 1 MiB: must exceed the 256000-byte guard limit so every
        # rejected request body is drained (smaller cap leaves oversized
        # bodies unread and Windows aborts the socket).
        if 0 < length <= 1048576:
            self.rfile.read(length)

    @_timed_dispatch
    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/api/promptor/"):
            from studio.promptor_api import dispatch, request_guard
            body_read = False
            try:
                request_guard(self)
                raw = self._body()
                body_read = True
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("payload must be an object")
            except (ValueError, UnicodeDecodeError) as exc:
                # 2026-09-18: Windows aborts (WinError 10053) when the socket
                # closes with unread request bytes; drain so the client gets
                # the 400. Drain ONLY when the body was never read (guard
                # rejection) - after a read the stream is exhausted and a
                # second read would block the handler until the client times
                # out. No retry is added anywhere.
                if not body_read:
                    try:
                        self._drain_body()
                    except OSError:
                        pass
                return self._json({"ok": False, "error": "invalid_request", "message": str(exc)}, 400)
            code, result = dispatch(sys.modules[__name__], u.path, payload)
            return self._json(result, code)
        raw = self._body()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            payload = {}
        # Non-object JSON (array/string/number) has no .get(): every handler
        # below expects a dict. Coerce to {} so handlers return their normal
        # "missing field" errors instead of raising AttributeError, which
        # would escape the handler and drop the connection with no response.
        # Consistent with the empty-body fallback above.
        if not isinstance(payload, dict):
            payload = {}

        if u.path == "/api/studio/run":
            return self._json(studio_start(
                payload.get("topic"), payload.get("domain"),
                payload.get("writer"), payload.get("critic"),
                payload.get("timeout") or 300, payload.get("draft"),
                prompt_suffix=payload.get("prompt_suffix"),
                keyword_cluster=payload.get("keyword_cluster"),
                # 2026-08-30: provider rides alongside writer/critic. If the
                # UI didn't send one (older dashboard), fall back to whatever
                # model-config.json currently says so cron-originated runs
                # without a UI payload still respect the saved choice.
                provider=payload.get("provider") or model_config_read().get("provider"),
                # 2026-09-29 studio-role-providers: the Studio dropdown sends
                # the provider each role's model came from; absent = saved.
                writer_provider=payload.get("writer_provider"),
                critic_provider=payload.get("critic_provider")))

        if u.path == "/api/studio/selfimprove":
            # Пуска selfimprove цикъл (measure → drift → coverage → propose → ledger)
            si_dir = pathlib.Path(__file__).resolve().parent / "studio" / "selfimprove"
            try:
                r = subprocess.run(
                    [sys.executable, "-B", str(si_dir / "cycle.py"), "--once"],
                    capture_output=True, text=True, timeout=600,
                    cwd=str(pathlib.Path(__file__).resolve().parent)
                )
                return self._json({"ok": r.returncode == 0, "output": (r.stdout + r.stderr)[-500:]})
            except subprocess.TimeoutExpired:
                return self._json({"ok": False, "error": "timeout"}, 500)
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 500)

        if u.path == "/api/model-config":
            return self._json(model_config_write(payload))

        # 2026-09-21: частична промяна на studio/agents.json от таб Настройки.
        if u.path == "/api/settings/agents":
            return self._json(agents_cfg_write(payload))

        if u.path == "/api/board":
            return self._json(board_create(payload))
        if u.path == "/api/board/update":
            return self._json(board_update((q.get("id") or [""])[0], payload))

        # 2026-09-30 (payload-v2): due_at setter -> {ok:true|false}; the
        # handler returns (body, code) - 400 bad format, 404 unknown id.
        if u.path == "/api/board/due":
            _body, _code = board_set_due(
                (payload or {}).get("id") or (q.get("id") or [""])[0],
                (payload or {}).get("due_at"))
            return self._json(_body, _code)
        if u.path == "/api/board/publish":
            return self._json(board_publish((payload or {}).get("id")))
        if u.path == "/api/board/delete":
            return self._json(board_delete((q.get("id") or [""])[0]))
        # 2026-09-27 (wave 2, C5): включи/изключи едно Hermes cron задание.
        # Договор с UI: {"id":..,"enabled":bool} -> {"ok":true,"enabled":bool}
        # | {"ok":false,"error":".."}. Записът е върху същия файл, който
        # crons_data() чете - backup + атомарен replace в cron_toggle().
        if u.path == "/api/schedule/toggle":
            return self._json(cron_toggle((payload or {}).get("id"),
                                           (payload or {}).get("enabled")))
        if u.path == "/api/render-review":
            return self._json(render_review_create(payload))
        if u.path == "/api/render-reviews":
            return self._json(render_review_list())
        if u.path == "/api/arc-catalog":
            return self._json(arc_catalog())

        if u.path == "/api/prompts":
            return self._json(prompts_create(payload))
        if u.path == "/api/prompts/delete":
            return self._json(prompts_delete((q.get("id") or [""])[0]))
        if u.path == "/api/prompts/wipe":
            return self._json(prompts_wipe())

        # -- bulk / restore / import / queue (added 11.08.2026) --------------
        if u.path == "/api/board/bulk":
            return self._json(board_bulk(payload))
        if u.path == "/api/board/restore":
            return self._json(board_restore(payload))

        if u.path == "/api/import/board":
            return self._json(import_board(payload))
        if u.path == "/api/import/prompts":
            return self._json(import_prompts(payload))

        if u.path == "/api/studio/queue":
            return self._json(queue_start(payload))
        if u.path == "/api/studio/queue/cancel":
            return self._json(queue_cancel())
        if u.path == "/api/studio/queue/purge":
            # 2026-08-16: force-unstuck the batch queue on demand (distinct
            # from /cancel, which only drops pending rows and leaves the
            # in-flight run alone). See _purge_stuck_queue() docstring.
            r = _purge_stuck_queue()
            audit_log("dashboard", "queue_purged",
                      details="reset_processing_rows=%s" % r.get("reset_processing_rows"),
                      status="SUCCESS")
            return self._json(r)
        if u.path == "/api/studio/queue/clear":
            # clear whole queue history (pending + done) — user requested delete
            with _queue_lock:
                _queue["cancel"] = True
            try:
                n = _q_exec("DELETE FROM studio_queue")
                audit_log("dashboard", "queue_cleared", details="deleted=%s" % n, status="SUCCESS")
                return self._json({"ok": True, "deleted": n})
            finally:
                with _queue_lock:
                    _queue["cancel"] = False
        if u.path == "/api/trends/upload":
            return self._json(trends_upload(payload))
        if u.path == "/api/trends/ingest":
            return self._json(trends_ingest(payload))
        if u.path == "/api/trends/confirm":
            return self._json(trends_confirm())
        if u.path == "/api/trends/discard":
            return self._json(trends_discard())
        if u.path == "/api/trends/use":
            return self._json(trends_use((payload or {}).get("term"),
                                         (payload or {}).get("keyword_cluster")))
        if u.path == "/api/chat":
            return self._json(chat_send(payload))
        if u.path == "/api/agents/run":
            return _handle_agents_run(self, raw)
        if u.path == "/api/gateway/notify":
            return self._json(gateway_notify(payload))

        if u.path == "/api/content/save":
            p = self._content_path((q.get("agent") or [""])[0], (q.get("file") or [""])[0])
            if p is None:
                return self._json({"error": "invalid path"}, 400)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(payload.get("text", ""), encoding="utf-8")
            return self._json({"ok": True})

        if u.path == "/api/content/delete":
            p = self._content_path((q.get("agent") or [""])[0], (q.get("file") or [""])[0])
            if p is None:
                return self._json({"error": "invalid path"}, 400)
            if not p.exists():
                return self._json({"error": "not found"}, 404)
            p.unlink()
            return self._json({"ok": True})

        # 2026-09-08: Fantastic H3 bridge — validate / export / import (stdlib only)
        if u.path == "/api/h3/fantastic/validate":
            if not _H3_FANTASTIC_OK:
                return self._json({"error": "fantastic bridge unavailable"}, 503)
            try:
                draft = payload.get("draft") or payload.get("prompt_text") or ""
                state = payload.get("builder_state") or ""
                # draft may be full Hermes draft or bare prompt_text
                res = _h3_validate(draft, state)
                return self._json(res)
            except Exception as e:
                return self._json({"error": str(e)}, 500)
        if u.path == "/api/h3/fantastic/export":
            if not _H3_FANTASTIC_OK:
                return self._json({"error": "fantastic bridge unavailable"}, 503)
            try:
                draft = payload.get("draft") or ""
                state = payload.get("builder_state") or ""
                topic = payload.get("topic") or ""
                res = _h3_export(draft, state, topic)
                return self._json(res)
            except Exception as e:
                return self._json({"error": str(e)}, 500)
        if u.path == "/api/h3/fantastic/import":
            if not _H3_FANTASTIC_OK:
                return self._json({"error": "fantastic bridge unavailable"}, 503)
            try:
                prompt_text = payload.get("prompt_text") or ""
                state = payload.get("builder_state") or ""
                draft = _h3_import(prompt_text, state)
                # one validation path: empty input stays unclean even though
                # import synthesized a wrapper (plan 4.2 edge fixtures)
                validation = _h3_validate(prompt_text, state)
                return self._json({"draft": draft, **validation})
            except Exception as e:
                return self._json({"error": str(e)}, 500)

        return self._json({"error": "not found"}, 404)

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            while True:
                # 2026-08-19: shared per-interval snapshot instead of a full
                # rebuild per client per tick. `ts` stays the send moment, so
                # clients still see a fresh heartbeat even on a cache hit.
                snap = get_snapshot()
                if isinstance(snap, dict):
                    snap = dict(snap)
                    snap["ts"] = time.time()
                payload = json.dumps(snap, ensure_ascii=False, default=str)
                self.wfile.write(("data: %s\n\n" % payload).encode("utf-8"))
                self.wfile.flush()
                time.sleep(SSE_INTERVAL)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


def _housekeeping_once():
    """Run studio/housekeeping.py's jobs inline (no subprocess) and log a one-line
    summary. Any failure is caught and reported, never fatal to the server."""
    try:
        if _HK_SPEC is None or _HK_SPEC.origin is None:
            _load_housekeeping()
        report = _HK_MOD.run_maintenance(
            days=HOUSEKEEP_DAYS, max_log_bytes=HOUSEKEEP_MAX_LOG,
            dry_run=False, do_logs=True, do_board=True)
        s = report.get("summary", {})
        audit_log("housekeeping", "run",
                  details="purged=%d archived=%d board=%d logs=%d" % (
                      s.get("purged_runs", 0), s.get("archived_runs", 0),
                      s.get("board_pruned", 0), s.get("logs_rotated", 0)),
                  status="SUCCESS")
        print("[housekeeping] purged=%d archived=%d board=%d logs=%d"
              % (s.get("purged_runs", 0), s.get("archived_runs", 0),
                 s.get("board_pruned", 0), s.get("logs_rotated", 0)))
    except Exception as exc:  # noqa: BLE001 - maintenance must never take the server down
        audit_log("housekeeping", "run",
                  details="%s: %s" % (type(exc).__name__, exc), status="FAIL")
        print("[housekeeping] failed: %s: %s" % (type(exc).__name__, exc))


def _load_housekeeping():
    global _HK_SPEC, _HK_MOD
    _HK_SPEC = importlib.util.spec_from_file_location(
        "housekeeping", str(HERE / "studio" / "housekeeping.py"))
    _HK_MOD = importlib.util.module_from_spec(_HK_SPEC)
    _HK_SPEC.loader.exec_module(_HK_MOD)


def _housekeeping_loop():
    """Background maintenance daemon: run once at startup, then on interval."""
    while True:
        _housekeeping_once()
        time.sleep(HOUSEKEEP_INTERVAL_S)


def main():
    board_init()
    # Automated housekeeping: purge/archive terminal runs + rotate execution
    # logs, once at startup and then every HOUSEKEEP_INTERVAL_S. Kill-switch via
    # HMC_HOUSEKEEPING=0. Daemon so it never blocks shutdown.
    if os.environ.get("HMC_HOUSEKEEPING", "1") != "0":
        threading.Thread(target=_housekeeping_loop, daemon=True,
                         name="housekeeping").start()
    # Nightly automated job: each 02:00 push the top unprocessed viral Trends
    # keywords into the Studio queue. Kill-switch via HMC_NIGHTLY_CRON=0.
    # Daemon so it never blocks shutdown or prevents startup.
    if os.environ.get("HMC_NIGHTLY_CRON", "1") != "0":
        threading.Thread(target=_nightly_cron_loop, daemon=True,
                         name="nightly-cron").start()
    # 2026-08-16: the studio queue is now persistent. Recover any rows a hard
    # kill left mid-flight ('processing' -> 'pending'), then resume any pending
    # batch that survived the previous process. Order matters: the table must
    # exist (board_init) before either reads it.
    _q_recover_stale()
    _q_maybe_start()
    ok = hpath("state.db").exists()
    print("=" * 62)
    print(" Hermes Mission Control")
    print("=" * 62)
    print(" HERMES_HOME : %s" % HERMES_HOME)
    print(" detected    : %s" % ("OK - state.db found" if ok
                                 else "MISSING - set the HERMES_HOME env var"))
    print(" board.db    : %s" % BOARD_DB)
    print(" listening   : http://%s:%d" % (HOST, PORT))
    print("=" * 62)
    try:
        srv = RobustThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(" ERROR: cannot bind %s:%d - %s" % (HOST, PORT, exc))
        print(" Most likely the dashboard is already running.")
        print(" Open http://%s:%d, or set HMC_PORT to a free port." % (HOST, PORT))
        return
    srv.daemon_threads = True

    # PID file so stop/status can target this exact process instead of killing
    # every python on the machine.
    pid_file = HERE / "server.pid"
    try:
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pid_file = None

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        srv.server_close()
        if pid_file:
            try:
                pid_file.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
