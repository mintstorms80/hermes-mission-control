' Hermes Mission Control - start the dashboard with no console window.
'
' Uses pythonw.exe: the same interpreter as python.exe but without an attached
' console. Double-click this file and nothing visible happens - the server is
' running in the background on http://127.0.0.1:8765
'
' To stop or restart it, double-click restart.bat.
'
' (This line used to say "run autostart.bat and choose option 4".
'  There is no autostart.bat in this folder and there never was, so the
'  hidden server had no documented way to be stopped. Fixed 11.08.2026.)

Option Explicit

Dim sh, fso, base, py, cmd, venvPy, guess
Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

base = fso.GetParentFolderName(WScript.ScriptFullName)

' --- locate a windowed (console-less) interpreter -------------------------
py = ""

venvPy = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & _
         "\hermes\hermes-agent\venv\Scripts\pythonw.exe"
If fso.FileExists(venvPy) Then py = venvPy

If py = "" Then
    guess = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & _
            "\Programs\Python\Python311\pythonw.exe"
    If fso.FileExists(guess) Then py = guess
End If

If py = "" Then py = "pythonw.exe"   ' fall back to PATH

' A stale server.pid is harmless: the server refuses to bind an occupied port
' and exits on its own, so launching twice cannot corrupt anything.

' --- launch hidden --------------------------------------------------------
sh.CurrentDirectory = base
cmd = """" & py & """ """ & base & "\server.py"""
sh.Run cmd, 0, False
