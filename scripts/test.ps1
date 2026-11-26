# deltabot test runner (PowerShell 5.1 compatible: no &&, no ternary).
#   scripts\test.ps1 -Profile fast|full|chaos|research|gate|live-demo|all [-Step NN] [-Python <python.exe>]
# Profiles (root CLAUDE.md):
#   fast      not slow / chaos / stat / live_demo (also the pre-commit hook), budget < 60 s
#   full      everything except live_demo, stat and chaos (slow included), with coverage, budget < 10 min
#   chaos     the chaos matrix
#   research  stat tests
#   gate      python -m deltabot.testkit.gate --step NN  (refuses on a dirty tree, writes reports/gates/)
#   live-demo sets DELTABOT_LIVE_DEMO=1 and passes --live-demo (needs the user present)
#   all       full, then chaos
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("fast", "full", "chaos", "research", "gate", "live-demo", "all")]
    [string]$Profile,
    [string]$Step = "",
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $Root ".venv\Scripts\python.exe" }
if (-not (Test-Path $Python)) { Write-Error "python not found: $Python (run scripts\dev_install.ps1)"; exit 2 }

function Get-TestPaths {
    param([string]$StepNo)
    $paths = @()
    if ($StepNo) {
        $dirs = @(Get-ChildItem -Directory $Root | Where-Object { $_.Name -like "$StepNo`_*" })
        if ($dirs.Count -ne 1) { Write-Error "step $StepNo not found (or ambiguous)"; exit 2 }
        $t = Join-Path $dirs[0].FullName "tests"
        if (Test-Path $t) { $paths += $t }
    } else {
        foreach ($d in (Get-ChildItem -Directory $Root | Where-Object { $_.Name -match '^\d\d_' -or $_.Name -eq 'testkit' } | Sort-Object Name)) {
            $t = Join-Path $d.FullName "tests"
            if (Test-Path $t) { $paths += $t }
        }
    }
    return ,$paths
}

function Invoke-Pytest {
    param([string]$Marker, [string[]]$Extra)
    $paths = Get-TestPaths $Step
    if ($paths.Count -eq 0) { Write-Host "no tests for step '$Step'"; return 0 }
    $args_ = @("-m", "pytest", "-m", $Marker) + $Extra + $paths
    Push-Location $Root
    try {
        & $Python @args_ | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -eq 5) { $code = 0 }  # no tests collected for this marker
    return $code
}

$fastMarker = "not slow and not chaos and not stat and not live_demo"
$fullMarker = "not live_demo and not stat and not chaos"
$code = 0
switch ($Profile) {
    "fast" { $code = Invoke-Pytest $fastMarker @("-q", "-p", "no:cacheprovider") }
    "full" { $code = Invoke-Pytest $fullMarker @("-q", "--cov=deltabot", "--cov-branch", "--cov-report=term-missing") }
    "chaos" { $code = Invoke-Pytest "chaos" @("-q") }
    "research" { $code = Invoke-Pytest "stat" @("-q") }
    "live-demo" {
        $env:DELTABOT_LIVE_DEMO = "1"
        try { $code = Invoke-Pytest "live_demo" @("-q", "--live-demo") } finally { Remove-Item Env:\DELTABOT_LIVE_DEMO }
    }
    "gate" {
        if (-not $Step) { Write-Error "-Profile gate needs -Step NN"; exit 2 }
        Push-Location $Root
        try {
            & $Python -m deltabot.testkit.gate --step $Step
            $code = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    }
    "all" {
        $code = Invoke-Pytest $fullMarker @("-q", "--cov=deltabot", "--cov-branch", "--cov-report=term-missing")
        if ($code -eq 0) { $code = Invoke-Pytest "chaos" @("-q") }
    }
}
exit $code
