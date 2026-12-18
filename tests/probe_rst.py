"""Rejected POST must deliver 400, not WinError 10053 (unread body + close = RST).
RED: point at the pre-fix server copy. GREEN: current server drains before the 400.
Usage: python tests/probe_rst.py [path-to-server.py]
Checks: 20x cross-origin 64KB (< drain cap), 5x 300KB (> 256KB guard cap),
1 valid POST (no double-read), 1 raw-socket read with explicit timeout.
"""
import http.server, importlib.util, json, socket, sys, tempfile, threading, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'server.py'
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('probe_server', target)
app = importlib.util.module_from_spec(spec); sys.modules[spec.name] = app; spec.loader.exec_module(app)

out = {}
with tempfile.TemporaryDirectory() as temp:
    app.HERE = ROOT; app.BOARD_DB = Path(temp) / 'board.db'
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = '127.0.0.1:%d' % srv.server_port
    base = 'http://' + host

    def attempt(n, size):
        clean = aborted = 0
        for _ in range(n):
            try:
                r = urllib.request.urlopen(urllib.request.Request(
                    base + '/api/promptor/preview', data=b'x' * size,
                    headers={'Content-Type': 'application/json', 'Origin': 'https://evil.invalid'}), timeout=5)
                r.read(); clean += 1
            except urllib.error.HTTPError:
                clean += 1
            except ConnectionAbortedError:
                aborted += 1
            except OSError:
                aborted += 1
        return clean, aborted

    out['cross_origin_64k'] = attempt(20, 65536)
    out['oversized_300k'] = attempt(5, 300000)
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            base + '/api/promptor/defaults', data=b'{}', headers={'Content-Type': 'application/json'}), timeout=5)
        out['valid_post'] = bool(json.loads(r.read()).get('ok'))
    except Exception as e:
        out['valid_post'] = type(e).__name__
    body = b'x' * 65536
    s = socket.create_connection(('127.0.0.1', srv.server_port), timeout=5)
    s.sendall(b'POST /api/promptor/preview HTTP/1.1\r\nHost: ' + host.encode() +
              b'\r\nContent-Type: application/json\r\nOrigin: https://evil.invalid\r\n' +
              b'Content-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
    try:
        out['raw_socket'] = s.recv(64).split(b'\r\n')[0].decode(errors='replace')
    except OSError as e:
        out['raw_socket'] = type(e).__name__
    finally:
        s.close()
    srv.shutdown(); srv.server_close()

print(json.dumps(out))
ok = (out['cross_origin_64k'][1] == 0 and out['oversized_300k'][1] == 0
      and out['valid_post'] is True and out['raw_socket'].startswith('HTTP/1.'))
sys.exit(0 if ok else 1)
