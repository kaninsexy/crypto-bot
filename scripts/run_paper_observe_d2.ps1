# scripts/run_paper_observe_d2.ps1 -- Task Scheduler entry point for
# \crypto-bot\D2 paper observation.
#
# observation-only, retired design D2, not a deployment candidate.
#
# Runs scripts/paper_observe_d2.py once, in PAPER mode, and logs to
# logs\paper_observe_d2.log. The python script itself refuses unless
# TRADING_MODE == "paper", creates the exchange WITHOUT API keys, and only
# calls public endpoints (daily candles, funding history). No git pull, no
# commit, no push: the daily records accumulate in the working tree under
# research\paper_observation_d2\ (and one line a month in docs\bot_status.md).
#
# Created 2026-12-03 (crypto housekeeping STAGE 2, owner pre-authorization).

$ErrorActionPreference = "Continue"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -Path $RepoRoot

$LogDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }
$Log = Join-Path $LogDir "paper_observe_d2.log"

# Paper mode is set HERE, for this process only, so an inherited or .env
# TRADING_MODE can never route this run anywhere else.
$env:TRADING_MODE = "paper"
$env:PYTHONIOENCODING = "utf-8"

$Py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $Py) {
    "=== $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') python not found on PATH ===" |
        Out-File -Append -FilePath $Log -Encoding utf8
    exit 9
}

"=== paper_observe_d2 at $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') ($Py) ===" |
    Out-File -Append -FilePath $Log -Encoding utf8
& $Py (Join-Path $RepoRoot "scripts\paper_observe_d2.py") 2>&1 |
    ForEach-Object { "$_" } | Out-File -Append -FilePath $Log -Encoding utf8
$Exit = $LASTEXITCODE
"=== exit $Exit ===" | Out-File -Append -FilePath $Log -Encoding utf8
exit $Exit
