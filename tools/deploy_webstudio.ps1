$ErrorActionPreference = 'Stop'
$sourceRoot = 'E:\codex\Suno'
$targetRoot = 'E:\webServer\SunoStudio'
$managerRoot = 'E:\webServer\ServerTray'
$stageRoot = Join-Path $sourceRoot 'tools\web-deploy'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = Join-Path 'E:\webServer\backups' "suno-web-$stamp"

# Explicit, fixed deployment roots; no removal of libraries or runtime data.
if ([IO.Path]::GetFullPath($targetRoot) -ne 'E:\webServer\SunoStudio') { throw 'Unexpected deployment path' }
if (!(Test-Path -LiteralPath (Join-Path $stageRoot 'ServerTray.exe'))) { throw 'Build staged manager first' }
$servers = @(Get-Content -LiteralPath (Join-Path $managerRoot 'servers.json') -Raw | ConvertFrom-Json)
if ($servers | Where-Object { $_.Port -eq 9092 -and $_.Id -ne 'suno' }) { throw 'Port 9092 already registered' }
$existingSuno = $servers | Where-Object Id -eq 'suno'
if (!$existingSuno -and (Get-NetTCPConnection -State Listen -LocalPort 9092 -ErrorAction SilentlyContinue)) { throw 'Port 9092 already in use' }
if ($existingSuno) {
    $stop = Start-Process -FilePath (Join-Path $managerRoot 'ServerTray.exe') -ArgumentList '--control stop suno' -WindowStyle Hidden -PassThru
    $stop.WaitForExit()
    if ($stop.ExitCode) { throw 'Could not stop Suno for update' }
}
New-Item -ItemType Directory -Force -Path $targetRoot,$backupRoot | Out-Null
foreach ($name in @('servers.json','presets.json','Server.cs','SettingsWindow.cs','ServerTray.exe')) {
    Copy-Item -LiteralPath (Join-Path $managerRoot $name) -Destination (Join-Path $backupRoot $name)
}
foreach ($name in @('webstudio','studio')) {
    & robocopy (Join-Path $sourceRoot $name) (Join-Path $targetRoot $name) /E /XD __pycache__ /XF '*.pyc' /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -gt 7) { throw "Copy failed: $name" }
}
foreach ($name in @('vendor','resources\mastering_references','models','.venv')) {
    & robocopy (Join-Path $sourceRoot $name) (Join-Path $targetRoot $name) /E /XD __pycache__ .git /XF '*.pyc' /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -gt 7) { throw "Copy failed: $name" }
}
Copy-Item -LiteralPath (Join-Path $sourceRoot 'reference_library.json') -Destination $targetRoot -Force
Copy-Item -LiteralPath (Join-Path $sourceRoot 'requirements.txt') -Destination $targetRoot -Force
Copy-Item -LiteralPath (Join-Path $sourceRoot 'docs\WEB_STUDIO.md') -Destination (Join-Path $targetRoot 'README.md') -Force
$python = Join-Path $targetRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $targetRoot
try {
    & $python -c 'from webstudio.server import app; from studio.media import executable; print(executable("ffmpeg")); print("Deployment imports OK")'
    if ($LASTEXITCODE) { throw 'Deployment environment failed validation' }
} finally { Pop-Location }

# Other servers keep their existing workers.
$entry = Get-Content -LiteralPath (Join-Path $stageRoot 'suno-entry.json') -Raw | ConvertFrom-Json
$nextServers = @($servers | Where-Object Id -ne 'suno') + @($entry)
$nextServers | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $managerRoot 'servers.json.next') -Encoding utf8
$presets = @(Get-Content -LiteralPath (Join-Path $managerRoot 'presets.json') -Raw | ConvertFrom-Json)
(@($presets | Where-Object Id -ne 'suno') + @($entry)) | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $managerRoot 'presets.json') -Encoding utf8

$ui = Get-CimInstance Win32_Process -Filter "Name = 'ServerTray.exe'" | Where-Object { $_.ExecutablePath -eq (Join-Path $managerRoot 'ServerTray.exe') -and $_.CommandLine -notmatch '--serve|--control|--status' }
foreach ($process in $ui) { Stop-Process -Id $process.ProcessId -Force }
foreach ($name in @('Server.cs','SettingsWindow.cs')) { Copy-Item -LiteralPath (Join-Path $stageRoot $name) -Destination (Join-Path $managerRoot $name) -Force }
# Windows permits renaming a loaded executable; running hanja/seupjak workers stay alive.
$oldExe = Join-Path $managerRoot "ServerTray.before-suno-$stamp.exe"
Move-Item -LiteralPath (Join-Path $managerRoot 'ServerTray.exe') -Destination $oldExe
Copy-Item -LiteralPath (Join-Path $stageRoot 'ServerTray.exe') -Destination (Join-Path $managerRoot 'ServerTray.exe')
[IO.File]::Replace((Join-Path $managerRoot 'servers.json.next'), (Join-Path $managerRoot 'servers.json'), (Join-Path $managerRoot 'servers.json.previous'))
Start-Process -FilePath (Join-Path $managerRoot 'ServerTray.exe') -WorkingDirectory $managerRoot -WindowStyle Hidden
$start = Start-Process -FilePath (Join-Path $managerRoot 'ServerTray.exe') -ArgumentList '--control start suno' -WorkingDirectory $managerRoot -WindowStyle Hidden -PassThru
$start.WaitForExit()
if ($start.ExitCode) { throw 'Suno start failed; see ServerTray logs' }
$health = Invoke-RestMethod -Uri 'http://127.0.0.1:9092/api/health' -TimeoutSec 10
if (!$health.ok -or $health.instance -ne 'suno-studio') { throw 'Health check failed' }
@{ deployedAt=(Get-Date).ToString('o'); source=$sourceRoot; target=$targetRoot; backup=$backupRoot; health=$health; authorizedBy='User requested E:\webServer deployment and server registration' } | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $targetRoot 'deployment.json') -Encoding utf8
Write-Output "Deployed hoon's music studio: http://localhost:9092 — backup: $backupRoot"
