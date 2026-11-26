# deltabot pre-commit hook body (PowerShell 5.1). Blocks the commit unless:
#   1. no .env / var/ / data/ / .venv/ / exchange_tests/results/ path is staged;
#   2. ruff check and ruff format --check pass;
#   3. the fast test profile passes.
# Install with scripts\install_hooks.ps1 (run it once from the MAIN checkout; worktrees share the hook).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $Root ".venv\Scripts\python.exe"

$staged = @(git -C $Root diff --cached --name-only)
foreach ($f in $staged) {
    if ($f -match '(^|/)\.env$' -or $f -match '^(var|data|\.venv)/' -or $f -match '^exchange_tests/results/') {
        Write-Error "refusing to commit protected path: $f"
        exit 1
    }
}

& $py -m ruff check $Root
if ($LASTEXITCODE -ne 0) { exit 1 }
& $py -m ruff format --check $Root
if ($LASTEXITCODE -ne 0) { exit 1 }
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "test.ps1") -Profile fast
if ($LASTEXITCODE -ne 0) { exit 1 }
exit 0
