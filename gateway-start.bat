@echo off
REM Hermes Gateway - двоен клик, за да пуснеш РЕАЛНИЯ gateway (ботът с 4-те
REM агента), не таблото. За таблото си остава restart.bat.
REM
REM Тънката обвивка е нарочна - цялата логика е в gateway-start.ps1.

cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0gateway-start.ps1"
