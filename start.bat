@echo off
rem Paper Trading Lab - start the local server and open the dashboard.
rem Runs scripts\start.ps1. "-ExecutionPolicy Bypass" applies to this one PowerShell process
rem only. Press Ctrl+C to stop the server; the simulation state is saved.
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" pause
exit /b %EXITCODE%
