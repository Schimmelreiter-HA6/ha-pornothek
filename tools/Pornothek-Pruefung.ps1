<#
  Pornothek-Pruefung.ps1 - prueft Videodateien der Sammlung und legt neben jede Datei
  "<Datei>.pornothek.json" mit Kopfdaten (ffprobe) und Dekodierfehlern (ffmpeg) ab.
  Wird ein Film ersetzt, verschwindet die Auswertung mit ihm; geaenderte Dateien
  (Groesse/Zeitstempel) werden neu geprueft.

  -Mode Probe : nur Kopfdaten (schnell)
  -Mode Full  : Kopfdaten + vollstaendige Dekodierung (ffmpeg -v error -f null -)
#>
param(
  [string]$Root = 'E:\Dateien\Porn\Genres',
  [ValidateSet('Probe','Full')][string]$Mode = 'Probe',
  [string]$Filter = '*',
  [int]$Parallel = 4,
  [int]$Limit = 0,
  [string]$FFmpeg = 'D:\Win64Tools\ffmpeg.exe',
  [string]$FFprobe = 'D:\Win64Tools\ffprobe.exe',
  [string[]]$ExcludeGenre = @('Zoophilia')
)
$ErrorActionPreference = 'Stop'
$SchemaVersion = 1
$Ext = @('.avi','.mp4','.mkv','.wmv','.mpg','.mpeg','.m4v','.mov','.vob','.ts','.m2ts','.flv','.divx','.asf','.webm','.3gp')
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-Json($path, $obj) {
  [IO.File]::WriteAllText($path, ($obj | ConvertTo-Json -Depth 6), $Utf8)
}

function Get-Videos {
  foreach ($g in Get-ChildItem -LiteralPath $Root -Directory -Filter $Filter) {
    if ($ExcludeGenre -contains $g.Name) { continue }
    $base = $g.FullName
    if ($g.LinkType -and $g.Target) { $base = @($g.Target)[0] }
    Get-ChildItem -LiteralPath $base -Recurse -File -ErrorAction SilentlyContinue |
      Where-Object { $Ext -contains $_.Extension.ToLower() }
  }
}

function Invoke-Probe($file) {
  $ErrorActionPreference = 'Continue'
  $out = & $FFprobe -v error -print_format json -show_format -show_streams -- $file.FullName 2>&1
  $txt = ($out | Where-Object { $_ -isnot [Management.Automation.ErrorRecord] }) -join "`n"
  $warn = @($out | Where-Object { $_ -is [Management.Automation.ErrorRecord] } | ForEach-Object { $_.ToString() } | Select-Object -First 20)
  try { $j = $txt | ConvertFrom-Json } catch { return @{ ok = $false; error = (($warn + $txt) -join "`n") } }
  $v = @($j.streams | Where-Object { $_.codec_type -eq 'video' -and -not ($_.disposition.attached_pic -eq 1) })[0]
  $a = @($j.streams | Where-Object { $_.codec_type -eq 'audio' })
  $dur = [double]0; [double]::TryParse([string]$j.format.duration, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$dur) | Out-Null
  $total = [long]0; [long]::TryParse([string]$j.format.bit_rate, [ref]$total) | Out-Null
  $abr = [long]0; foreach ($s in $a) { $x = [long]0; if ([long]::TryParse([string]$s.bit_rate, [ref]$x)) { $abr += $x } }
  $vbr = [long]0; if ($v) { [long]::TryParse([string]$v.bit_rate, [ref]$vbr) | Out-Null }
  $vbrSrc = 'stream'
  if ($vbr -le 0 -and $total -gt 0) { $vbr = [Math]::Max(0, $total - $abr); $vbrSrc = 'format-minus-audio' }
  $fps = $null
  if ($v -and $v.avg_frame_rate -match '^(\d+)/(\d+)$' -and [int]$Matches[2] -gt 0) { $fps = [Math]::Round([double]$Matches[1] / [double]$Matches[2], 3) }
  return @{
    ok = $true
    container = $j.format.format_name
    duration_s = [Math]::Round($dur, 1)
    bitrate = $total
    video = if ($v) { @{ codec = $v.codec_name; profile = $v.profile; width = $v.width; height = $v.height;
                        dar = $v.display_aspect_ratio; fps = $fps; field_order = $v.field_order;
                        bitrate = $vbr; bitrate_source = $vbrSrc } } else { $null }
    warnings = $warn
    audio = @($a | ForEach-Object { @{ codec = $_.codec_name; channels = $_.channels; bitrate = $_.bit_rate; language = $_.tags.language } })
  }
}

$files = @(Get-Videos)
if ($Limit -gt 0) { $files = $files | Select-Object -First $Limit }
Write-Host ("{0} Videodateien gefunden ({1})." -f $files.Count, $Mode)

$todo = New-Object System.Collections.Generic.List[object]
$n = 0
foreach ($f in $files) {
  $n++
  $jp = $f.FullName + '.pornothek.json'
  $stamp = $f.LastWriteTimeUtc.ToString('o')
  $old = $null
  if (Test-Path -LiteralPath $jp) { try { $old = [IO.File]::ReadAllText($jp) | ConvertFrom-Json } catch { $old = $null } }
  $same = $old -and $old.schema -eq $SchemaVersion -and [long]$old.size -eq $f.Length -and $old.mtime -eq $stamp
  if ($same -and ($Mode -eq 'Probe' -or $old.decode)) { continue }
  if ($same) { $rec = @{}; $old.PSObject.Properties | ForEach-Object { $rec[$_.Name] = $_.Value } }
  else {
    $rec = [ordered]@{
      schema = $SchemaVersion; file = $f.Name; size = $f.Length; mtime = $stamp
      upscaled = ($f.BaseName -match 'Wiederherstellungsmodell|Upscale|_\d{3,4}x\d{3,4}$')
      probed = (Get-Date).ToString('o'); probe = (Invoke-Probe $f); decode = $null
    }
    Write-Json $jp $rec
  }
  if ($Mode -eq 'Full') { $todo.Add(@{ file = $f; json = $jp; rec = $rec }) }
  if ($n % 200 -eq 0) { Write-Host ("  Kopfdaten: {0}/{1}" -f $n, $files.Count) }
}

if ($Mode -eq 'Full' -and $todo.Count) {
  Write-Host ("Dekodierpruefung fuer {0} Dateien, {1} parallel ..." -f $todo.Count, $Parallel)
  $running = @(); $i = 0; $done = 0
  $finish = {
    param($job)
    $job.proc.WaitForExit()
    $lines = @()
    if (Test-Path -LiteralPath $job.err) { $lines = @(Get-Content -LiteralPath $job.err -Encoding UTF8); Remove-Item -LiteralPath $job.err }
    # Datentraeger weg (Gehaeuse kurz getrennt)? Dann kein Urteil speichern, naechster Lauf prueft erneut.
    $still = $false; try { $fi = Get-Item -LiteralPath $job.path -ErrorAction Stop; $still = ($fi.Length -eq $job.size) } catch {}
    if (-not $still) { Write-Host ("  Abgebrochen (Datei nicht erreichbar): {0}" -f $job.name); return }
    $r = $job.rec
    $r['decode'] = @{
      checked = (Get-Date).ToString('o'); exit_code = $job.proc.ExitCode
      seconds = [Math]::Round(((Get-Date) - $job.start).TotalSeconds, 1)
      error_count = $lines.Count; errors = @($lines | Select-Object -First 50)
    }
    try { Write-Json $job.json $r } catch { Write-Host ("  Konnte Ergebnis nicht schreiben: {0}" -f $job.name) }
  }
  while ($i -lt $todo.Count -or $running.Count) {
    while ($i -lt $todo.Count -and $running.Count -lt $Parallel) {
      $t = $todo[$i]; $i++
      $err = Join-Path $env:TEMP ("ptk_{0}_{1}.txt" -f $PID, $i)
      $args = @('-nostdin','-hide_banner','-v','error','-threads','2','-i', ('"' + $t.file.FullName + '"'), '-f','null','-')
      $p = Start-Process -FilePath $FFmpeg -ArgumentList $args -NoNewWindow -PassThru -RedirectStandardError $err
      try { $p.PriorityClass = 'BelowNormal' } catch {}
      $running += @{ proc = $p; err = $err; json = $t.json; rec = $t.rec; start = (Get-Date); name = $t.file.Name; path = $t.file.FullName; size = $t.file.Length }
    }
    Start-Sleep -Milliseconds 500
    $still = @()
    foreach ($job in $running) {
      if ($job.proc.HasExited) { & $finish $job; $done++; Write-Host ("  [{0}/{1}] {2}" -f $done, $todo.Count, $job.name) }
      else { $still += $job }
    }
    $running = $still
  }
}
Write-Host 'Fertig.'
