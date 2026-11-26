# Install the git pre-commit hook that runs scripts\pre-commit.ps1 (PowerShell 5.1).
# Git worktrees share the main repository's hooks directory, so run this once, by the orchestrator, on main.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$hooks = (git -C $Root rev-parse --git-common-dir)
if (-not [System.IO.Path]::IsPathRooted($hooks)) { $hooks = Join-Path $Root $hooks }
$hookFile = Join-Path $hooks "hooks\pre-commit"
$body = @'
#!/bin/sh
# deltabot: delegate to the checkout's own scripts\pre-commit.ps1
root="$(git rev-parse --show-toplevel)"
exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root/scripts/pre-commit.ps1"
'@
[System.IO.File]::WriteAllText($hookFile, $body.Replace("`r`n", "`n"))
Write-Host "installed $hookFile"
