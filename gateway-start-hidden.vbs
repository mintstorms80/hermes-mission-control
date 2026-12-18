' Hermes Gateway - тих старт БЕЗ прозорец, за автоматично пускане при вход в
' Windows. Извиква gateway-start.ps1 -Silent - същата логика (провери дали
' вече върви, стартирай скрито, пиши лог, потвърди с heartbeat/lifecycle),
' само без Write-Host/Read-Host, защото при autostart няма кой да чете конзола.
'
' Огледва run-hidden.vbs (същия трик за таблото). Регистрира се от
' install-gateway-autostart.bat през Task Scheduler - не се пуска сам.

Option Explicit
Dim sh, fso, base, cmd

Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)

cmd = "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & _
      base & "\gateway-start.ps1"" -Silent"

sh.Run cmd, 0, False
