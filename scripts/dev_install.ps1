# Install the deltabot dev environment (PowerShell 5.1 compatible, no &&).
#   1. third-party packages, pinned by constraints.txt
#   2. every step as `pip install --no-deps -e`, in numeric order, testkit right after 02_domain
# Usage: scripts\dev_install.ps1 [-Venv <dir>] [-Python <base python.exe>]
param(
    [string]$Venv = "",
    [string]$Python = "C:\Users\saileshdev\AppData\Local\Programs\Python\Python314\python.exe"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Venv) { $Venv = Join-Path $Root ".venv" }
$py = Join-Path $Venv "Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Creating venv at $Venv from $Python"
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$constraints = Join-Path $Root "constraints.txt"
$thirdParty = @(
    # runtime
    "pydantic", "httpx", "websockets", "python-dotenv",
    # test
    "pytest", "pytest-asyncio", "pytest-timeout", "pytest-cov", "hypothesis", "respx", "psutil", "cosmic-ray",
    # static
    "ruff", "mypy", "import-linter",
    # research only
    "pyarrow", "pandas", "numpy",
    # build
    "hatchling"
)

$sw = [System.Diagnostics.Stopwatch]::StartNew()
& $py -m pip install --disable-pip-version-check -q -c $constraints @thirdParty
if ($LASTEXITCODE -ne 0) { Write-Error "third-party install failed"; exit $LASTEXITCODE }

# Steps in numeric order; testkit is inserted right after 02_domain.
$steps = Get-ChildItem -Directory $Root | Where-Object { $_.Name -match '^\d\d_' } | Sort-Object Name
$ordered = @()
$testkitDone = $false
foreach ($s in $steps) {
    $num = [int]$s.Name.Substring(0, 2)
    if (-not $testkitDone -and $num -gt 2) { $ordered += (Join-Path $Root "testkit"); $testkitDone = $true }
    $ordered += $s.FullName
}
if (-not $testkitDone) { $ordered += (Join-Path $Root "testkit") }

foreach ($dir in $ordered) {
    if (-not (Test-Path (Join-Path $dir "pyproject.toml"))) { continue }
    Write-Host "editable install: $dir"
    & $py -m pip install --disable-pip-version-check -q --no-deps --no-build-isolation -e $dir
    if ($LASTEXITCODE -ne 0) { Write-Error "editable install failed: $dir"; exit $LASTEXITCODE }
}
$sw.Stop()
Write-Host ("dev_install done in {0:N1} s" -f $sw.Elapsed.TotalSeconds)
exit 0
