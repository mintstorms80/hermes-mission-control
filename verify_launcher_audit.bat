@echo off
REM One-shot: logs an HONEST verification row to board.db.system_audit for the
REM already-existing launch_hermes.bat (found pre-built and already proven
REM working via its own server_start SUCCESS row - see below). Does NOT claim
REM to have created the launcher; that would be a fabricated log entry.
REM
REM Uses the same safe insert pattern as launch_hermes.bat's own :audit helper
REM (python sqlite3, timeout=20) so it will not corrupt board.db even if the
REM server is currently running and holding it open.
REM
REM Run this once, then delete this file.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="
if exist "%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe" set "PY=%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
    echo ERROR: no Python interpreter found.
    pause
    exit /b 1
)

set "SYSVER="
for /f "usebackq tokens=1* delims==" %%a in (`findstr /b /c:"SYSTEM_VERSION =" server.py 2^>nul`) do set "SYSVER=%%b"
set "SYSVER=%SYSVER:"=%"
set "SYSVER=%SYSVER: =%"
if not defined SYSVER set "SYSVER=v2.2.0-tiktok-fleet"

"%PY%" -c "import sqlite3,sys; c=sqlite3.connect('board.db', timeout=20); c.execute('INSERT INTO system_audit (actor,action,details,status,system_version) VALUES (?,?,?,?,?)', ('claude-worker','launcher_verified_preexisting','launch_hermes.bat was found already created (mtime predates this Claude session) and already had a proven server_start SUCCESS row in system_audit; verified content matches the one-click-launcher spec (silent port reuse, wait-for-port loop, auto-browser, dynamic SYSTEM_VERSION lookup). No file was overwritten. No create_desktop_launcher row was added, to avoid logging a creation event that did not happen in this session.','SUCCESS', sys.argv[1])); c.commit(); c.close(); print('audit row inserted OK')" "%SYSVER%"

echo.
echo Done - you can delete this file now.
pause
