$ErrorActionPreference = 'Stop'
$state = Join-Path $PSScriptRoot 'data/bot-process.json'

if (!(Test-Path -LiteralPath $state)) {
    Write-Output 'No background bot process is recorded.'
    exit 0
}

$record = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
$process = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
if (!$process) {
    Write-Output 'Bot is already stopped.'
    Remove-Item -LiteralPath $state -Force
    exit 0
}
if ($record.started -and $process.StartTime.ToString('o') -ne $record.started) {
    throw 'Recorded PID belongs to another process; nothing was stopped.'
}

Stop-Process -Id $process.Id
Remove-Item -LiteralPath $state -Force
Write-Output 'Bot stopped.'
