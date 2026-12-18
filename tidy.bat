@echo off
REM Подреждане на папката - ПРЕГЛЕД. Нищо не се мести.
REM
REM За да се извърши наистина, отвори PowerShell тук и пусни:
REM     .\tidy.ps1 -Apply
REM
REM Прагове по подразбиране: -KeepBackups 3  -KeepRuns 20  -KeepBatches 2
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tidy.ps1"
