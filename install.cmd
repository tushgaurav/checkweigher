@echo off
rem Double-click to install, or to update after new code was copied or pulled. Options: see scripts\windows\install.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\install.ps1" %*
set RESULT=%ERRORLEVEL%
echo.
if not defined CW_NO_PAUSE pause
exit /b %RESULT%
