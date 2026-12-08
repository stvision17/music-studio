$ErrorActionPreference='Stop'
$csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
Push-Location -LiteralPath $PSScriptRoot
try {
 & $csc /nologo /target:winexe /optimize+ /codepage:65001 /win32icon:ServerTray.ico /resource:ServerTray.ico,ServerTray.ico /reference:System.Windows.Forms.dll,System.Drawing.dll,System.Web.Extensions.dll /out:ServerTray.exe ServerTray.cs Server.cs SettingsWindow.cs HiddenServer.cs
 if($LASTEXITCODE){throw 'ServerTray build failed.'}
} finally {Pop-Location}
