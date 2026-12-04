@echo off
rem Paper Trading Lab - one-time installation (educational simulator, virtual funds only).
rem Runs scripts\install.ps1. "-ExecutionPolicy Bypass" applies to this one PowerShell process
rem only; it does not change any system setting. No administrator rights are needed.
rem Options: install.bat -Dev   (also installs pytest and runs the tests)
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
set "EXITCODE=%ERRORLEVEL%"
echo.
pause
exit /b %EXITCODE%
