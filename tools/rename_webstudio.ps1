$ErrorActionPreference = 'Stop'
$managerRoot = 'E:\webServer\ServerTray'
$stageRoot = 'E:\codex\Suno\tools\web-deploy'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = "E:\webServer\backups\music-studio-name-$stamp"
if ([IO.Path]::GetFullPath($managerRoot) -ne 'E:\webServer\ServerTray') { throw 'Unexpected manager path' }
if (!(Test-Path -LiteralPath "$stageRoot\ServerTray.exe")) { throw 'Build staged manager first' }
New-Item -ItemType Directory -Path $backupRoot | Out-Null
foreach ($name in @('servers.json','presets.json','Server.cs','SettingsWindow.cs','ServerTray.exe')) {
    Copy-Item -LiteralPath "$managerRoot\$name" -Destination "$backupRoot\$name"
}
foreach ($name in @('servers.json','presets.json')) {
    $entries = Get-Content -LiteralPath "$managerRoot\$name" -Raw | ConvertFrom-Json
    $entry = $entries | Where-Object Id -eq 'suno'
    if (!$entry) { throw "Missing music server in $name" }
    $entry.Name = "hoon's music studio"
    $entries | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath "$managerRoot\$name" -Encoding utf8
}
$ui = Get-CimInstance Win32_Process -Filter "Name = 'ServerTray.exe'" | Where-Object { $_.ExecutablePath -eq "$managerRoot\ServerTray.exe" -and $_.CommandLine -notmatch '--serve|--control|--status' }
foreach ($process in $ui) { Stop-Process -Id $process.ProcessId -Force }
Copy-Item -LiteralPath "$stageRoot\Server.cs" -Destination "$managerRoot\Server.cs" -Force
Copy-Item -LiteralPath "$stageRoot\SettingsWindow.cs" -Destination "$managerRoot\SettingsWindow.cs" -Force
# Only the tray UI is restarted; existing server workers keep running.
Move-Item -LiteralPath "$managerRoot\ServerTray.exe" -Destination "$managerRoot\ServerTray.before-name-$stamp.exe"
Copy-Item -LiteralPath "$stageRoot\ServerTray.exe" -Destination "$managerRoot\ServerTray.exe"
Start-Process -FilePath "$managerRoot\ServerTray.exe" -WorkingDirectory $managerRoot -WindowStyle Hidden
Write-Output "Renamed music server; backup: $backupRoot"
