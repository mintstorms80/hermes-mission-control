"""Narrow HTTP/SQLite adapter. No global Studio settings or runs.db writes."""
import datetime
import json
import re
import sqlite3
import uuid
from urllib.parse import urlparse
from . import promptor
from .promptor import validate_request


def _presets(server, action, payload=None):
    payload = payload or {}
    with server._board_lock:
        con = sqlite3.connect(str(server.BOARD_DB), timeout=20)
        try:
            exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='promptor_presets'").fetchone()
            if not exists:
                # SQLite backup is consistent even when the Studio uses board.db.
                backup = str(server.BOARD_DB) + '.pre-promptor-' + uuid.uuid4().hex + '.bak'
                dest = sqlite3.connect(backup)
                try:
                    con.backup(dest)
                finally:
                    dest.close()
                con.execute('CREATE TABLE promptor_presets (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, config_json TEXT NOT NULL, created_at TEXT NOT NULL)')
                con.commit()
            if action == 'list':
                return dict(ok=True, presets=[dict(id=r[0], name=r[1], config=json.loads(r[2]), created_at=r[3])
                            for r in con.execute('SELECT id,name,config_json,created_at FROM promptor_presets ORDER BY created_at DESC')])
            if action == 'save':
                name = payload.get('name')
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
                    raise ValueError('name must be 1..80 characters')
                config = promptor.validate_request(payload.get('config'), require_scene=False)
                ident = uuid.uuid4().hex
                con.execute('INSERT INTO promptor_presets VALUES (?,?,?,?)',
                            (ident, name.strip(), json.dumps(config, ensure_ascii=False), datetime.datetime.now().isoformat()))
                con.commit()
                return dict(ok=True, id=ident)
            ident = payload.get('id')
            if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{32}', ident):
                raise ValueError('invalid preset ID')
            cur = con.execute('DELETE FROM promptor_presets WHERE id=?', (ident,))
            con.commit()
            return dict(ok=True, deleted=cur.rowcount)
        finally:
            con.close()


def request_guard(handler):
    """Reject cross-origin/oversized POST before reading its body."""
    host = handler.headers.get('Host', '')
    expected = 'http://' + host
    parsed = urlparse(expected)
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != handler.server.server_port:
        raise ValueError('invalid Host')
    origin = handler.headers.get('Origin')
    if origin and origin != expected:
        raise ValueError('invalid Origin')
    if handler.headers.get('Sec-Fetch-Site') == 'cross-site':
        raise ValueError('cross-site request rejected')
    if handler.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
        raise ValueError('Content-Type must be application/json')
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        raise ValueError('invalid Content-Length') from None
    if not 0 < length <= 256000:
        raise ValueError('body must be 1..256000 bytes')


def dispatch(server, path, payload=None):
    """Returns (HTTP status, response). Inject the existing server instance."""
    try:
        if path == '/api/promptor/defaults':
            return 200, promptor.defaults()
        if path == '/api/promptor/presets':
            return 200, _presets(server, 'list' if payload is None else 'save', payload)
        if not isinstance(payload, dict):
            raise ValueError('payload must be an object')
        if path == '/api/promptor/presets/delete':
            return 200, _presets(server, 'delete', payload)
        if path == '/api/promptor/refine':
            # MOD-003 CP-002/CP-005 (2026-10-20): refine carries its own
            # envelope {config, section_name, section_content, instruction}.
            # The config sub-object is the one that is normalized; the
            # envelope itself is validated inside promptor.refine().
            if not isinstance(payload.get('config'), dict):
                raise ValueError('invalid refine payload')
            ctx = validate_request(payload['config'], require_scene=False,
                                   require_model=True)
            return 200, promptor.refine(dict(payload, config=ctx), server.promptor_call)
        # MOD-003 CP-002/CP-005 (2026-10-20): ONE normalization point for the
        # flat actions. preview()/enhance() both expect a normalized ctx, so
        # the payload is validated once here and the SAME ctx is handed to
        # both - one contract for all three actions. The require_scene /
        # require_model strictness is unchanged from the module contract:
        # preview tolerates a blank scene, enhance requires scene + model.
        if path == '/api/promptor/preview':
            ctx = validate_request(payload, require_scene=False)
            return 200, promptor.preview(ctx)
        if path == '/api/promptor/enhance':
            ctx = validate_request(payload, require_scene=True, require_model=True)
            result = promptor.enhance(ctx, server.promptor_call)
            return (200 if result['ok'] else 502), result
        return 404, dict(ok=False, error='not_found')
    except ValueError as exc:
        return 400, dict(ok=False, error='invalid_request', message=str(exc))
    except Exception:
        return 500, dict(ok=False, error='internal', message='Promptor unavailable; original text is unchanged.')
