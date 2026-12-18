@echo off
REM Hermes Mission Control - двоен клик, за да рестартираш сървъра.
REM
REM Тънката обвивка е нарочна: цялата работа е в restart.ps1, защото .bat не
REM може да чете командния ред на чужд процес, нито да чака порт да се освободи.
REM
REM -ExecutionPolicy Bypass важи само за този процес - не пипа настройката
REM на машината.

cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restart.ps1"
