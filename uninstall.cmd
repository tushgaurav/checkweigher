@echo off
rem Removes the icons and the automatic start. Recorded data, settings and the program folder stay.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\install.ps1" -Uninstall %*
set RESULT=%ERRORLEVEL%
echo.
if not defined CW_NO_PAUSE pause
exit /b %RESULT%
