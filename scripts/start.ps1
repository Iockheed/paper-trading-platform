<#
.SYNOPSIS
    Starts Paper Trading Lab on this computer (http://127.0.0.1:8000 by default) and opens it
    in the default browser. Press Ctrl+C in this window to stop; the simulation state is saved.

.DESCRIPTION
    Runs "python -m app" from backend\.venv. The server binds to the loopback interface only,
    so other computers cannot reach it. No administrator rights are needed and nothing is
    downloaded.

.PARAMETER NoBrowser
    Do not open the browser.
#>
[CmdletBinding()]
param([switch]$NoBrowser)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

if (-not (Test-Path $VenvPython)) {
    Stop-WithError 'The app is not installed yet. Run install.bat first.'
}
if (-not (Test-Path (Join-Path $FrontendDir 'dist\index.html'))) {
    Write-Note 'The dashboard has not been built (frontend\dist is missing). Run install.bat to build it; the API will still start.'
}

$app = Get-AppUrl
$probeHost = if ($app.Host -in @('0.0.0.0', '::', 'localhost')) { '127.0.0.1' } else { $app.Host.Trim('[', ']') }

# Already running? Then just open it instead of failing on the busy port.
if (Test-PortOpen $probeHost $app.Port) {
    $health = Get-Health $app.Url
    if ($health -and $health.status) {
        Write-Ok "Paper Trading Lab is already running at $($app.Url)."
        if (-not $NoBrowser) { Start-Process $app.Url }
        exit 0
    }
    Stop-WithError ("Port $($app.Port) is already used by another program.`n" +
        "Set APP_PORT to a free port in .env (and add the new address to APP_CORS_ORIGINS).")
}

Write-Host ''
Write-Host 'Paper Trading Lab - educational simulator, virtual funds only.' -ForegroundColor White
Write-Host "Starting on $($app.Url)  (press Ctrl+C to stop)" -ForegroundColor DarkGray
Write-Host ''

$server = Start-Process -FilePath $VenvPython -ArgumentList @('-m', 'app') -WorkingDirectory $BackendDir -NoNewWindow -PassThru
$null = $server.Handle  # keeps the process handle so ExitCode is available after it exits

try {
    # Wait until the API answers, then open the browser.
    $deadline = (Get-Date).AddSeconds(60)
    $ready = $false
    while ((Get-Date) -lt $deadline -and -not $server.HasExited) {
        if (Get-Health $app.Url) { $ready = $true; break }
        Start-Sleep -Milliseconds 500
    }
    if ($server.HasExited) {
        Stop-WithError "The server stopped during start-up (exit code $($server.ExitCode)). See the messages above and logs\app.log."
    }
    if (-not $ready) {
        Write-Note "The server has not answered after 60 seconds; open $($app.Url) manually when it is ready."
    } elseif (-not $NoBrowser) {
        Start-Process $app.Url
    }
    Wait-Process -Id $server.Id
    $code = $server.ExitCode
    # 0 = normal shutdown; -1073741510 (0xC000013A) = stopped with Ctrl+C.
    if ($null -ne $code -and $code -ne 0 -and $code -ne -1073741510) {
        Write-Note "The server stopped unexpectedly (exit code $code). The simulation state up to the last processed bar is saved; run start.bat to continue."
        exit 1
    }
} finally {
    if (-not $server.HasExited) {
        # Ctrl+C reaches the server too; give it time to save state before forcing it to stop.
        # The venv python.exe is a launcher with a child interpreter, so stop the whole tree.
        if (-not $server.WaitForExit(10000)) { & taskkill.exe /PID $server.Id /T /F | Out-Null }
    }
}
