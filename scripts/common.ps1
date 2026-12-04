# Shared helpers for the Paper Trading Lab scripts. Dot-sourced by install.ps1, start.ps1 and dev.ps1.
# Nothing in here downloads anything or changes system settings.

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot 'backend'
$FrontendDir = Join-Path $ProjectRoot 'frontend'
$VenvPython = Join-Path $BackendDir '.venv\Scripts\python.exe'
$EnvFile = Join-Path $ProjectRoot '.env'

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "    $Message" -ForegroundColor Green }
function Write-Note([string]$Message) { Write-Host "    $Message" -ForegroundColor Yellow }

function Stop-WithError([string]$Message) {
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

# Runs a native program and stops the script if it fails.
function Invoke-Checked {
    param([Parameter(Mandatory)][string]$FilePath, [string[]]$Arguments = @(), [string]$What = $FilePath)
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) { Stop-WithError "$What failed (exit code $LASTEXITCODE)." }
}

# Reads one APP_* setting: process environment first, then .env, then the default.
function Get-AppSetting([string]$Name, [string]$Default) {
    $fromEnv = [Environment]::GetEnvironmentVariable($Name)
    if ($fromEnv) { return $fromEnv.Trim() }
    if (Test-Path $EnvFile) {
        foreach ($line in Get-Content -Path $EnvFile -Encoding UTF8) {
            if ($line -match "^\s*$([regex]::Escape($Name))\s*=\s*(.*?)\s*$") {
                $value = $Matches[1].Trim('"', "'")
                if ($value) { return $value }
            }
        }
    }
    return $Default
}

function Get-AppUrl {
    $bindHost = Get-AppSetting 'APP_HOST' '127.0.0.1'
    $port = Get-AppSetting 'APP_PORT' '8000'
    $urlHost = if ($bindHost -eq '::1') { '[::1]' } elseif ($bindHost -in @('0.0.0.0', '::')) { '127.0.0.1' } else { $bindHost }
    return [pscustomobject]@{ Host = $bindHost; Port = [int]$port; Url = "http://${urlHost}:$port" }
}

function Test-PortOpen([string]$HostName, [int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $connect = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $connect.AsyncWaitHandle.WaitOne(500)) { return $false }
        $client.EndConnect($connect)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-Health([string]$BaseUrl) {
    try {
        return Invoke-RestMethod -Uri "$BaseUrl/api/health" -TimeoutSec 3 -UseBasicParsing
    } catch {
        return $null
    }
}

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
