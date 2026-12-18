@echo off
REM Регистрира Hermes Gateway да се пуска автоматично при всяко влизане в
REM Windows, през Task Scheduler - БЕЗ администраторски права (/rl limited).
REM Пусни го ЕДНЪЖ. Целта: да не се случва пак 22 часа "gateway stopped".
REM
REM За проверка:   schtasks /query /tn "HermesGatewayAutostart"
REM За тест сега:  schtasks /run /tn "HermesGatewayAutostart"
REM За премахване: schtasks /delete /tn "HermesGatewayAutostart" /f

setlocal
set "TASK=HermesGatewayAutostart"
set "SCRIPT=%~dp0gateway-start-hidden.vbs"

echo.
echo  Регистрирам "%TASK%" ...
echo  Тригър:   при всяко влизане в Windows
echo  Действие: %SCRIPT%  (без видим прозорец)
echo.

schtasks /create /tn "%TASK%" /tr "wscript.exe \"%SCRIPT%\"" /sc onlogon /rl limited /f

if errorlevel 1 (
    echo.
    echo  ГРЕШКА при регистрация. Пробвай да пуснеш този файл като администратор
    echo  ^(десен клик - "Run as administrator"^).
    pause
    exit /b 1
)

echo.
echo  ГОТОВО. От следващото влизане в Windows gateway-ът ще стартира сам.
echo  Провери веднага, без рестарт на машината:
echo      schtasks /run /tn "%TASK%"
echo.
pause
endlocal
