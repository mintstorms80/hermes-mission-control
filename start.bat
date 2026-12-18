@echo off
setlocal
title Hermes Mission Control

cd /d "%~dp0"

echo.
echo  ============================================================
echo   Hermes Mission Control
echo  ============================================================
echo.

REM ---- 1. Locate a Python interpreter -------------------------------------
REM Preference order: the Hermes bundled venv (present on every working
REM install, Python 3.11), then a system python, then the py launcher.

set "PY="

if exist "%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe" (
    set "PY=%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe"
    echo  [python] using the Hermes bundled venv
)

if not defined PY (
    where python >nul 2>&1 && (
        set "PY=python"
        echo  [python] using system python
    )
)

if not defined PY (
    where py >nul 2>&1 && (
        set "PY=py -3"
        echo  [python] using the py launcher
    )
)

if not defined PY (
    echo.
    echo  ERROR: no Python interpreter found.
    echo  Install Python 3.9+ or repair the Hermes installation.
    echo.
    pause
    exit /b 1
)

REM ---- 2. HERMES_HOME ------------------------------------------------------
REM server.py auto-detects this. Only set it here if the default guess is
REM wrong on your machine - uncomment and edit the next line.
REM set "HERMES_HOME=%LOCALAPPDATA%\hermes"

if exist "%LOCALAPPDATA%\hermes\state.db" (
    echo  [hermes] found %LOCALAPPDATA%\hermes
) else (
    echo  [hermes] WARNING: state.db not found under %LOCALAPPDATA%\hermes
    echo           the dashboard will start but show no data.
    echo           Set HERMES_HOME inside this file to fix it.
)

REM ---- 3. Launch -----------------------------------------------------------
REM 2026-09-03: port 51763 is inside a Windows-reserved dynamic range
REM (51675-51774 per `netsh int ipv4 show excludedportrange`). The server
REM fails to bind with WinError 10013. Use 8765 (free, below 51675) instead.
REM Override by setting HMC_PORT in the environment before launching.
if not defined HMC_PORT set "HMC_PORT=8765"
echo.
echo  Opening http://127.0.0.1:%HMC_PORT%
echo  Keep this window open. Press Ctrl+C to stop.
echo.

start "" "http://127.0.0.1:%HMC_PORT%"
%PY% server.py

echo.
echo  Server stopped.
pause
endlocal
