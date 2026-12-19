<#
  Install-PornothekProtocol.ps1 - richtet fuer den angemeldeten Benutzer das Protokoll
  "pornothek://" ein, damit Links aus der Pornothek-Karte Ordner der Sammlung im Explorer
  oeffnen. Keine Administratorrechte noetig (HKCU).

  .\Install-PornothekProtocol.ps1             einrichten
  .\Install-PornothekProtocol.ps1 -Uninstall  wieder entfernen
#>
param([switch]$Uninstall)
$ErrorActionPreference = 'Stop'
$target = Join-Path $env:LOCALAPPDATA 'Pornothek'
$handler = Join-Path $target 'pornothek-open.ps1'
$key = 'HKCU:\Software\Classes\pornothek'

if ($Uninstall) {
  if (Test-Path $key) { Remove-Item -Path $key -Recurse }
  if (Test-Path $handler) { Remove-Item -LiteralPath $handler }
  Write-Host 'Protokoll pornothek:// entfernt.'
  exit 0
}

New-Item -ItemType Directory -Path $target -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'pornothek-open.ps1') -Destination $handler -Force
New-Item -Path $key -Force | Out-Null
Set-ItemProperty -Path $key -Name '(default)' -Value 'URL:Pornothek'
Set-ItemProperty -Path $key -Name 'URL Protocol' -Value ''
New-Item -Path "$key\shell\open\command" -Force | Out-Null
$cmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$handler`" `"%1`""
Set-ItemProperty -Path "$key\shell\open\command" -Name '(default)' -Value $cmd
Write-Host "Protokoll pornothek:// eingerichtet ($handler)."
Write-Host 'Beim ersten Klick fragt der Browser, ob er den Link öffnen darf.'
