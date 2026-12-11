$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$entry = Join-Path $root 'run_bot.py'
$stateDir = Join-Path $root 'data'
$state = Join-Path $stateDir 'bot-process.json'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null

if (Test-Path -LiteralPath $state) {
    $record = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
    $existing = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
    if ($existing -and $existing.StartTime.ToString('o') -eq $record.started) {
        Write-Output "Bot is already running (PID $($record.pid))."
        exit 0
    }
}

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = (Get-Command python).Source
}
$process = Start-Process -FilePath $python -ArgumentList @('-X', 'utf8', 'run_bot.py') `
    -WorkingDirectory $root -WindowStyle Hidden -PassThru
Start-Sleep -Seconds 3
if ($process.HasExited) {
    throw "Bot exited immediately. See data/logs/bot.log."
}

@{
    entry   = $entry
    pid     = $process.Id
    started = $process.StartTime.ToString('o')
} | ConvertTo-Json | Set-Content -LiteralPath $state -Encoding UTF8

Write-Output "Bot started (PID $($process.Id)). Log: data/logs/bot.log"
