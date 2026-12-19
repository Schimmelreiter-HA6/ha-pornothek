<#
  pornothek-open.ps1 - Handler fuer Links "pornothek://open/<Pfad>" aus der Pornothek-Karte.
  Der Pfad kommt ohne Laufwerksbuchstaben (\Dateien\Porn\...); das Skript nimmt das erste
  Laufwerk, auf dem er existiert (QUATTRO: E:, andere PCs: S:) und oeffnet ihn im Explorer.
  Eingerichtet von Install-PornothekProtocol.ps1.
#>
param([string]$Url)
$Drives = @('E', 'S')
$Base = '\Dateien\Porn\'

function Show-Message([string]$text) {
  Add-Type -AssemblyName System.Windows.Forms
  [void][System.Windows.Forms.MessageBox]::Show($text, 'Pornothek')
}

$rel = $Url -replace '^pornothek://open/?', ''
$rel = [uri]::UnescapeDataString($rel).TrimEnd('/', '\')
# Only folders and files of the collection; nothing else is opened.
if (-not $rel.StartsWith($Base, [StringComparison]::OrdinalIgnoreCase) -or
    $rel -match '(^|\\)\.\.(\\|$)' -or $rel -match '[:*?"<>|/]' -or $rel.Contains('\\')) {
  Show-Message "Ungültiger Pfad: $rel"
  exit 1
}
foreach ($d in $Drives) {
  $full = "${d}:$rel"
  if (Test-Path -LiteralPath $full -PathType Container) {
    Start-Process -FilePath explorer.exe -ArgumentList "`"$full`""
    exit 0
  }
  if (Test-Path -LiteralPath $full -PathType Leaf) {
    Start-Process -FilePath explorer.exe -ArgumentList "/select,`"$full`""
    exit 0
  }
}
Show-Message ("Nicht gefunden auf " + (($Drives | ForEach-Object { "${_}:" }) -join ', ') + ":`n$rel")
exit 2
