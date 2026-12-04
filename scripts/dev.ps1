<#
.SYNOPSIS
    Development mode: backend with auto-reload on http://127.0.0.1:8000 (in a second window)
    and the Vite dev server with hot reload on http://127.0.0.1:5173 (in this window).

.DESCRIPTION
    Requires install.ps1 to have been run once. Open http://127.0.0.1:5173 while developing;
    Vite forwards /api and /ws to the backend. Close both windows (or press Ctrl+C) to stop.
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

if (-not (Test-Path $VenvPython)) { Stop-WithError 'Run install.bat first.' }
if (-not (Test-Path (Join-Path $FrontendDir 'node_modules'))) { Stop-WithError 'Frontend packages are missing. Run install.bat first.' }

Write-Step 'Starting the backend with auto-reload in a new window'
$quotedBackend = $BackendDir.Replace("'", "''")
$quotedPython = $VenvPython.Replace("'", "''")
$backendCommand = "`$env:APP_ENV = 'development'; Set-Location -LiteralPath '$quotedBackend'; & '$quotedPython' -m app"
Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-NoExit', '-Command', $backendCommand) | Out-Null

Write-Step 'Starting the Vite dev server (http://127.0.0.1:5173)'
Push-Location $FrontendDir
try {
    & npm.cmd run dev
} finally {
    Pop-Location
}
