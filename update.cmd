@echo off
rem Windows does not run .ps1 files until it is told to, so this starts the one next to it.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*
set CODE=%ERRORLEVEL%
rem Opened with a double-click, the window would close before anybody read it.
echo "%CMDCMDLINE:"=%" | find /i "%~nx0" >nul && pause
exit /b %CODE%
