<#
.SYNOPSIS
    One-time setup for Paper Trading Lab (educational paper-trading simulator, virtual funds only).

.DESCRIPTION
    1. Checks that Python 3.12+ and Node.js 20.19+ are installed (it does not install them).
    2. Creates a Python virtual environment in backend\.venv and installs the pinned packages
       from backend\requirements.txt. Only pre-built wheels are accepted (--only-binary), so no
       package build code is executed.
    3. Installs the frontend packages exactly as recorded in frontend\package-lock.json
       (npm verifies every package against the lockfile's integrity hashes) with npm install
       scripts disabled (--ignore-scripts), then builds the dashboard into frontend\dist.
    4. Creates .env from .env.example if it does not exist yet.

    Packages come only from the official registries (pypi.org, registry.npmjs.org). The script
    does not download or run any other scripts, does not need administrator rights and does not
    change system settings. Everything is installed inside this project folder.

.PARAMETER Dev
    Also install the test tools (pytest) and run the backend test suite.

.PARAMETER SkipFrontend
    Skip the npm install and dashboard build (backend only).
#>
[CmdletBinding()]
param(
    [switch]$Dev,
    [switch]$SkipFrontend
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

Write-Host ''
Write-Host 'Paper Trading Lab - installation' -ForegroundColor White
Write-Host 'Educational simulator: virtual funds only, no real trading.' -ForegroundColor DarkGray
Write-Host ''

if (Test-IsAdministrator) {
    Write-Note 'You are running as administrator. This is not needed; a normal user account is recommended.'
}

# ------------------------------------------------------------------------------------------- Python
Write-Step 'Checking Python (3.12 or newer)'
$python = $null
$probes = @(
    @{ Exe = 'py'; Pre = @('-3') },       # the Windows Python launcher picks the newest 3.x
    @{ Exe = 'python'; Pre = @() },
    @{ Exe = 'python3'; Pre = @() }
)
foreach ($probe in $probes) {
    if (-not (Get-Command $probe.Exe -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    $pre = $probe.Pre
    try {
        $info = @(& $probe.Exe @pre -c "import sys; print(sys.executable); print(sys.version_info[0] * 100 + sys.version_info[1])" 2>$null)
    } catch {
        continue
    }
    # The Microsoft Store "python" alias prints nothing useful and returns an error code.
    if ($LASTEXITCODE -ne 0 -or $info.Count -lt 2) { continue }
    $version = [int]$info[1]
    if ($version -ge 312) {
        $python = $info[0].Trim()
        Write-Ok ("Found Python {0}.{1}: {2}" -f [math]::Floor($version / 100), ($version % 100), $python)
        break
    }
    Write-Note ("Ignoring Python {0}.{1} at {2} (too old)." -f [math]::Floor($version / 100), ($version % 100), $info[0])
}
if (-not $python) {
    Stop-WithError ("Python 3.12 or newer was not found.`n" +
        "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') or run:`n" +
        "    winget install --id Python.Python.3.12 --scope user`n" +
        'then open a new terminal and run install.bat again.')
}

# ------------------------------------------------------------------------------------------- Node
if (-not $SkipFrontend) {
    Write-Step 'Checking Node.js (20.19 or newer) and npm'
    if (-not (Get-Command node -CommandType Application -ErrorAction SilentlyContinue) -or
        -not (Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue)) {
        Stop-WithError ("Node.js was not found.`n" +
            "Install the LTS version from https://nodejs.org/ or run:`n" +
            "    winget install --id OpenJS.NodeJS.LTS`n" +
            'then open a new terminal and run install.bat again.')
    }
    $nodeVersion = (& node --version).Trim().TrimStart('v')
    $parts = $nodeVersion.Split('.')
    if ([int]$parts[0] -lt 20 -or ([int]$parts[0] -eq 20 -and [int]$parts[1] -lt 19)) {
        Stop-WithError "Node.js $nodeVersion is too old; version 20.19 or newer is required."
    }
    Write-Ok "Found Node.js $nodeVersion, npm $((& npm.cmd --version).Trim())"
}

# ------------------------------------------------------------------------------------------- venv
Write-Step 'Preparing the Python virtual environment (backend\.venv)'
$venvDir = Join-Path $BackendDir '.venv'
if (Test-Path $VenvPython) {
    & $VenvPython -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError ("backend\.venv exists but does not work with Python 3.12+.`n" +
            "Delete the folder '$venvDir' and run install.bat again.")
    }
    Write-Ok 'Using the existing virtual environment.'
} else {
    Invoke-Checked -FilePath $python -Arguments @('-m', 'venv', $venvDir) -What 'Creating the virtual environment'
    Write-Ok 'Created.'
}

Write-Step 'Installing Python packages (pinned versions, pre-built wheels only)'
$requirements = if ($Dev) { 'requirements-dev.txt' } else { 'requirements.txt' }
Invoke-Checked -FilePath $VenvPython -What 'pip install' -Arguments @(
    '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--only-binary=:all:',
    '-r', (Join-Path $BackendDir $requirements)
)
Write-Ok 'Python packages installed.'

# ------------------------------------------------------------------------------------------- frontend
if (-not $SkipFrontend) {
    Write-Step 'Installing frontend packages (from package-lock.json, install scripts disabled)'
    Push-Location $FrontendDir
    try {
        Invoke-Checked -FilePath 'npm.cmd' -What 'npm ci' -Arguments @('ci', '--ignore-scripts', '--no-audit', '--no-fund')
        Write-Step 'Building the dashboard (frontend\dist)'
        Invoke-Checked -FilePath 'npm.cmd' -What 'npm run build' -Arguments @('run', 'build')
    } finally {
        Pop-Location
    }
    Write-Ok 'Dashboard built.'
}

# ------------------------------------------------------------------------------------------- .env
Write-Step 'Configuration'
if (Test-Path $EnvFile) {
    Write-Ok '.env already exists - left unchanged.'
} else {
    Copy-Item -Path (Join-Path $ProjectRoot '.env.example') -Destination $EnvFile
    Write-Ok 'Created .env from .env.example (no secrets are needed).'
}

# ------------------------------------------------------------------------------------------- tests
if ($Dev) {
    Write-Step 'Running the backend test suite'
    Push-Location $BackendDir
    try {
        Invoke-Checked -FilePath $VenvPython -Arguments @('-m', 'pytest') -What 'Backend tests'
    } finally {
        Pop-Location
    }
}

Write-Host ''
Write-Host 'Installation complete.' -ForegroundColor Green
Write-Host 'Start the app with start.bat (or scripts\start.ps1). It opens http://127.0.0.1:8000.'
Write-Host ''
