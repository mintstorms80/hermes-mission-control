@echo off
REM ============================================================
REM  Hermes Mission Control - one-click launcher
REM ------------------------------------------------------------
REM  Starts the dashboard server on 127.0.0.1:8765 in the
REM  background (minimized), waits until it actually answers on
REM  the port, then opens the browser automatically.
REM
REM  Port conflict is handled SILENTLY: if something already
REM  listens on the port, the running server is reused and no
REM  second process is spawned (a doomed second bind would only
REM  fail and exit). Only an untouched port triggers a new server.
REM
REM  Env overrides:
REM    HMC_PORT       change the port (default 8765)
REM    HMC_NO_BROWSER set to 1 to skip auto-opening the browser
REM  Runtime events are appended to board.db.system_audit.
REM ------------------------------------------------------------
setlocal EnableExtensions
title Hermes Mission Control

cd /d "%~dp0"

REM ---------------- port & url ----------------
set "PORT=8765"
if defined HMC_PORT set "PORT=%HMC_PORT%"
set "HMC_PORT=%PORT%"
set "URL=http://127.0.0.1:%PORT%"

REM ---------------- derive server version from server.py (self-maintaining) ---
REM The audit row carries the version that actually wrote it; read it from the
REM source so a version bump does not silently desync the launcher's log.
set "SYSVER="
for /f "usebackq tokens=1* delims==" %%a in (`findstr /b /c:"SYSTEM_VERSION =" server.py 2^>nul`) do set "SYSVER=%%b"
set "SYSVER=%SYSVER:"=%
set "SYSVER=%SYSVER: =%"
if not defined SYSVER set "SYSVER=v2.2.0-tiktok-fleet"
set "HMC_SYSVER=%SYSVER%"
set "HMC_DB=%~dp0board.db"

REM ---------------- locate python ----------------
set "PY="
if exist "%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe" set "PY=%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
    echo.
    echo  ERROR: no Python interpreter found.
    echo  Install Python 3.9+ or repair the Hermes installation.
    echo.
    pause
    exit /b 1
)

echo.
echo  ============================================================
echo   Hermes Mission Control - launch
echo  ============================================================
echo   dashboard  : %URL%
echo   server ver : %SYSVER%
echo.

REM ---------------- check whether the port is already alive ----------------
REM If yes, reuse the running server and do NOT spawn a second one. This is
REM the "silent port conflict" path: the check is quiet, no duplicate process.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$c=New-Object Net.Sockets.TcpClient;$c.Connect('127.0.0.1',%PORT%);$c.Close();exit 0}catch{exit 1}" >nul 2>&1
if not errorlevel 1 (
    echo  [port] %PORT% is already in use - reusing the running server.
    goto open_browser
)

REM ---------------- start server in the background (minimized) ----------------
echo  [start] launching server in the background (minimized)...
start "HMC server" /min "%PY%" server.py

REM ---------------- wait-for-port loop (single PS call, up to ~20s) ----------
echo  [wait] waiting for server to answer on port %PORT% ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false;for($i=0;$i -lt 40;$i++){try{$c=New-Object Net.Sockets.TcpClient;$c.Connect('127.0.0.1',%PORT%);$c.Close();$ok=$true;break}catch{Start-Sleep -Milliseconds 500}};if(-not $ok){exit 1}"
if errorlevel 1 goto wait_failed

REM ---------------- server alive: open browser + audit SUCCESS ---------------
:open_browser
echo  [ok] server is alive on %URL%
if not "%HMC_NO_BROWSER%"=="1" start "" "%URL%"
call :audit "server_start" "launched / confirmed alive on %URL%" "SUCCESS"
echo  Done. Dashboard: %URL%
echo.
endlocal
exit /b 0

REM ---------------- server never came up: audit FAIL -------------------------
:wait_failed
echo.
echo  [fail] server did not answer on port %PORT% within 20 seconds.
echo  Run start.bat to see the error in a foreground window.
call :audit "server_start" "port %PORT% did not come up within timeout" "FAIL"
echo.
pause
endlocal
exit /b 1

REM ---------------- audit helper: append one row to board.db.system_audit ----
:audit
REM  %1=action  %2=details  %3=status ; actor is fixed as 'launcher'
"%PY%" -c "import sqlite3,sys,os;c=sqlite3.connect(os.environ.get('HMC_DB'),timeout=20);c.execute('INSERT INTO system_audit (actor,action,details,status,system_version) VALUES (?,?,?,?,?)',('launcher',sys.argv[1],sys.argv[2],sys.argv[3],os.environ.get('HMC_SYSVER','v2.2.0-tiktok-fleet')));c.commit();c.close()" "%~1" "%~2" "%~3" 2>nul
exit /b 0
