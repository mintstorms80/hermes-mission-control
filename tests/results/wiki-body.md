
## 2026-09-18 — WinError 10053 root cause and fix (guard-drain-v1)

**Root cause**: A handler that replies 400 before reading `Content-Length` bytes leaves unread request data in the socket; Windows sends RST and the client gets `ConnectionAbortedError` (WinError 10053) instead of the HTTP status code. Reproduced mechanically with mixed body sizes (`tests/probe_rst.py`): pre-fix baseline 2/20 + 3/5 aborts (RED vs `.hermes/pre-guard-drain-20260918-014907/server.py`), current 0/25 aborts + raw socket returns `HTTP/1.0 400` + valid POST intact (GREEN).

**Fix**: `Handler._drain_body()` drains unread bytes ONLY when the body was never read (a second `rfile.read` after `_body()` would block until client timeout — caught by `test_real_handler_routes`). Cap raised to 1 MiB to exceed the guard's 256 KB reject threshold so every rejected body drains. `promptor_api.py` guard restored to reject-before-read. `tests/test_live_panel.cjs` fixed (document mock: add `createElement` + `appendChild`).

**Result**: FIRST full green suite — 10 Node + 56 Python + 2 Chromium + probe + dashboard + browser. No retry anywhere; root cause, not masking.
