<#
scripts/setup_scheduled_tasks.ps1 -- create, list, pause or remove the crypto-bot
Windows scheduled tasks. Same pattern as J:\ibkr-bot\scripts\setup_scheduled_tasks.ps1.

  powershell -NoProfile -ExecutionPolicy Bypass -File J:\crypto-bot\scripts\setup_scheduled_tasks.ps1            # create / update
  powershell -NoProfile -ExecutionPolicy Bypass -File J:\crypto-bot\scripts\setup_scheduled_tasks.ps1 -List      # show
  powershell -NoProfile -ExecutionPolicy Bypass -File J:\crypto-bot\scripts\setup_scheduled_tasks.ps1 -Disable   # pause all
  powershell -NoProfile -ExecutionPolicy Bypass -File J:\crypto-bot\scripts\setup_scheduled_tasks.ps1 -Enable    # resume all
  powershell -NoProfile -ExecutionPolicy Bypass -File J:\crypto-bot\scripts\setup_scheduled_tasks.ps1 -Remove    # delete all

Tasks (folder \crypto-bot\ in Task Scheduler; times are this PC's local time = Asia/Bangkok):
  D2 paper observation   every day 07:30 (= 00:30 UTC, 30 min after the daily close)
                         run_paper_observe_d2.ps1
                         observation-only, retired design D2, not a deployment candidate

The legacy \CryptoBotTrialQueue task (root folder, disabled) is NOT managed here.

Tasks run as the current user, only while the user is logged on, never elevated. A run
missed because the PC was off starts when it is next available. PAPER ONLY: the runner
forces TRADING_MODE=paper, uses no API keys, and never pulls, commits or pushes.
Created 2026-12-03 (crypto housekeeping STAGE 2, owner pre-authorization).
#>
param([switch]$List, [switch]$Remove, [switch]$Disable, [switch]$Enable)

$ErrorActionPreference = 'Continue'
$Folder = '\crypto-bot\'
$Label = 'observation-only, retired design D2, not a deployment candidate'
$Tasks = @(
    @{ Name = 'D2 paper observation'; Script = 'J:\crypto-bot\scripts\run_paper_observe_d2.ps1';
       Args = @('/SC', 'DAILY', '/ST', '07:30');
       Description = "$Label. Daily paper observation of retired design D2 (BTCUSDT, ETHUSDT) after the UTC daily close; funding line per record; monthly line to docs/bot_status.md." }
)

if ($List) {
    Get-ScheduledTask -TaskPath $Folder -ErrorAction SilentlyContinue |
        ForEach-Object {
            $i = $_ | Get-ScheduledTaskInfo
            "{0,-24} state={1,-8} next={2} last={3} result={4}" -f $_.TaskName, $_.State, $i.NextRunTime, $i.LastRunTime, $i.LastTaskResult
        }
    exit 0
}
foreach ($t in $Tasks) {
    $tn = $Folder + $t.Name
    if ($Remove) { & schtasks.exe /Delete /TN $tn /F; continue }
    if ($Disable) { & schtasks.exe /Change /TN $tn /DISABLE; continue }
    if ($Enable) { & schtasks.exe /Change /TN $tn /ENABLE; continue }
    $tr = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File $($t.Script)"
    & schtasks.exe /Create /TN $tn /TR $tr @($t.Args) /F
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED to create $tn (exit $LASTEXITCODE)"; exit 1 }
    $s = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    Set-ScheduledTask -TaskPath $Folder -TaskName $t.Name -Settings $s | Out-Null
    if (-not $?) { Write-Host "WARNING: could not set run-if-missed / time limit on $tn" }
    $task = Get-ScheduledTask -TaskPath $Folder -TaskName $t.Name
    $task.Description = $t.Description
    $task | Set-ScheduledTask | Out-Null
    if (-not $?) { Write-Host "WARNING: could not set the description on $tn" }
    Write-Host "created/updated $tn"
}
