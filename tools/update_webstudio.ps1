param([switch]$RecoverWorkspace)
$ErrorActionPreference = 'Stop'
if (!$env:STUDIO_HOME -or !$env:TRAY_HOME) { throw 'Set STUDIO_HOME (deployed studio) and TRAY_HOME (ServerTray) first' }
$sourceRoot = Split-Path $PSScriptRoot
$targetRoot = $env:STUDIO_HOME
$manager = Join-Path $env:TRAY_HOME 'ServerTray.exe'
$servers = Get-Content (Join-Path $env:TRAY_HOME 'servers.json') -Raw | ConvertFrom-Json
$entry = $servers | Where-Object Id -eq 'suno'
if (!$entry -or $entry.ServerRoot -ne $targetRoot -or $entry.Port -ne 9092) { throw 'Unexpected server registration' }
try { $state = Invoke-RestMethod 'http://127.0.0.1:9092/api/workspace' }
catch {
    if (!$RecoverWorkspace) { throw }
    $state = Get-Content -LiteralPath (Join-Path $targetRoot 'data\workspace.json') -Raw | ConvertFrom-Json
}
if (@($state.jobs.PSObject.Properties.Value | Where-Object status -in 'running','queued').Count) { throw 'Wait for current music jobs before deploying' }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = Join-Path (Split-Path $targetRoot) "backups\hoons-v2-$stamp"
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$control = Start-Process -FilePath $manager -ArgumentList '--control stop suno' -WindowStyle Hidden -PassThru
$control.WaitForExit()
if ($control.ExitCode) { throw 'Failed to stop music server' }
try {
    Copy-Item -LiteralPath (Join-Path $targetRoot 'data\workspace.json') -Destination (Join-Path $backupRoot 'workspace.json')
    foreach ($part in @('webstudio','studio')) {
        & robocopy (Join-Path $targetRoot $part) (Join-Path $backupRoot $part) /E /XD __pycache__ /XF '*.pyc' /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -gt 7) { throw "Backup failed: $part" }
        & robocopy (Join-Path $sourceRoot $part) (Join-Path $targetRoot $part) /E /XD __pycache__ /XF '*.pyc' /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -gt 7) { throw "Deployment copy failed: $part" }
    }
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'docs\WEB_STUDIO.md') -Destination (Join-Path $targetRoot 'README.md') -Force
} finally {
    $control = Start-Process -FilePath $manager -ArgumentList '--control start suno' -WindowStyle Hidden -PassThru
    $control.WaitForExit()
}
$health = Invoke-RestMethod 'http://127.0.0.1:9092/api/health' -TimeoutSec 10
if (!$health.ok -or $health.version -ne '2.0.0') { throw 'Updated server health failed' }
$files = Get-ChildItem -LiteralPath @((Join-Path $sourceRoot 'webstudio'),(Join-Path $sourceRoot 'studio')) -File -Recurse | Where-Object Extension -ne '.pyc' | ForEach-Object { @{path=$_.FullName.Substring($sourceRoot.Length+1);sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash} }
@{deployedAt=(Get-Date).ToString('o');source=$sourceRoot;target=$targetRoot;backup=$backupRoot;health=$health;files=$files;authorizedBy='User requested music studio updates including single-song i2MV, image framing, typography, visualization and album navigation on existing server'} | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $targetRoot 'deployment.json') -Encoding utf8
Write-Output "Updated hoon's music studio: http://localhost:9092 — backup $backupRoot"
