$ErrorActionPreference = 'Continue'
$Root = if ($args.Count -gt 0 -and $args[0]) { $args[0] } else { 'D:\game' }
$OutDir = if ($args.Count -gt 1 -and $args[1]) { $args[1] } else { 'D:\out' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
function Log($m) { $s = "[run] $m"; Write-Host $s; Add-Content -Path (Join-Path $OutDir 'run_emilia.log') -Value $s -ErrorAction SilentlyContinue }

$ship = Get-ChildItem $Root -Recurse -Filter 'UnrealGame-Win64-Shipping.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $ship) { Log 'FAILED: UnrealGame-Win64-Shipping.exe not found'; exit 0 }
$bin = $ship.DirectoryName
$root = Split-Path (Split-Path (Split-Path $ship.FullName))
Log "ship=$($ship.FullName)"
Log "root=$root"
Log "files=$((Get-ChildItem $root -Recurse -File -ErrorAction SilentlyContinue).Count)"

$cands = Get-ChildItem $root -Filter '*.exe' -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch 'Shipping|Crash|Prereq|Uninstall|Bootstrap' }
foreach ($c in $cands) { Log "exe-cand $($c.FullName) $([int]($c.Length/1MB))MB" }
$launcher = ($cands | Sort-Object -Property Length -Descending | Select-Object -First 1)
if ($launcher) { $launcher = $launcher.FullName } else { $launcher = $ship.FullName }
Log "launcher=$launcher"

$projDir = Join-Path $root 'EmiliasPLAYROOM'
$saved = Join-Path $projDir 'Saved\Logs'
New-Item -ItemType Directory -Force -Path $saved | Out-Null
$proj = Join-Path $projDir 'EmiliasPLAYROOM.uproject'
'{"FileVersion":3,"EngineAssociation":"5.1","Category":"","Description":""}' | Out-File -Encoding ascii $proj

$scanDirs = @('C:\Dumper-7', 'D:\dumper', (Join-Path $root 'Dumper-7'), (Join-Path $bin 'Dumper-7'), (Join-Path $root 'Dumper-7\Output'), (Join-Path $root 'Output') )
foreach ($d in $scanDirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

$prereq = Get-ChildItem $root -Recurse -Filter 'UEPrereqSetup_x64.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($prereq) { Log "prereq=$($prereq.FullName)"; try { Start-Process -FilePath $prereq.FullName -ArgumentList '/quiet','/norestart' -Wait -ErrorAction SilentlyContinue } catch { Log "prereq fail $_" } }

Get-Process -Name 'UnrealGame-Win64-Shipping','EmiliasPLAYROOM' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3

function Find-Usmap {
  $hits = @()
  foreach ($d in $scanDirs) {
    if (Test-Path $d) {
      $hits += Get-ChildItem $d -Recurse -Filter '*.usmap' -ErrorAction SilentlyContinue
    }
  }
  $hits += Get-ChildItem $root -Recurse -Filter '*.usmap' -ErrorAction SilentlyContinue
  return ($hits | Sort-Object -Property Length -Descending | Select-Object -First 1)
}

function Try-Dump([string]$label, [string]$exe, [string[]]$eargs, [int]$maxWait, [string]$targetExe) {
  Log "######## START $label exe=$exe args=$($eargs -join ' ')"
  Get-ChildItem $saved -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
  $lp = $null
  try { $lp = Start-Process -FilePath $exe -ArgumentList $eargs -WorkingDirectory (Split-Path $exe) -PassThru } catch { Log "start-fail $_"; return $null }
  Log "launcher pid=$($lp.Id)"
  $enginePid = 0
  for ($i = 0; $i -lt $maxWait; $i += 5) {
    Start-Sleep -Seconds 5
    $q = Get-CimInstance Win32_Process -Filter "Name='$targetExe'" -ErrorAction SilentlyContinue
    if ($q) {
      $p = Get-Process -Id ($q | Select-Object -First 1).ProcessId -ErrorAction SilentlyContinue
      if ($p) {
        $ws = [int]($p.WorkingSet64/1MB)
        Log "[$i] engine pid=$($p.Id) ws=${ws}MB"
        if ($ws -ge 400) { $enginePid = $p.Id; break }
      }
    } else {
      if (-not (Get-Process -Id $lp.Id -ErrorAction SilentlyContinue)) { Log "[$i] launcher+engine gone"; break }
      if ($i % 20 -eq 0) { Log "[$i] waiting engine" }
    }
  }
  if ($enginePid -eq 0) {
    Log "ABORT: engine never reached 400MB ($label)"
    $lg = Get-ChildItem $saved -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($lg) { Log "LOG $($lg.Name) $($lg.Length)"; Get-Content $lg.FullName -Tail 40 | ForEach-Object { Log "  $_" } }
    Get-CimInstance Win32_Process -Filter "ParentProcessId=$($lp.Id)" -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Stop-Process -Id $lp.Id -Force -ErrorAction SilentlyContinue
    Get-Process -Name 'UnrealGame-Win64-Shipping' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    return $null
  }
  Log "engine ready pid=$enginePid, settle 60s"
  Start-Sleep -Seconds 60

  $env:TARGET_EXE = $targetExe
  Log "injecting into $targetExe"
  try {
    python .github/scripts/inject_emilia.py *>&1 | ForEach-Object { Log "  inject: $_" }
  } catch { Log "inject-ex $($_.Exception.Message)" }

  $ws2 = New-Object -ComObject WScript.Shell
  $found = $null
  for ($r = 0; $r -lt 25; $r++) {
    Start-Sleep -Seconds 12
    $p = Get-Process -Id $enginePid -ErrorAction SilentlyContinue
    if (-not $p) { Log "[$r] engine exited -> dump phase"; }
    $found = Find-Usmap
    if ($found) { Log "[$r] USMAP FOUND $($found.FullName) $($found.Length)"; break }
    $mods = @()
    if ($p) { try { $mods = @($p.Modules | ForEach-Object { $_.ModuleName }) } catch {} }
    Log "[$r] alive=$([bool]$p) dumperLoaded=$([bool]($mods | Where-Object { $_ -like 'Dumper*' })) ws=$([int](($p.WorkingSet64)/1MB))MB"
    $keys = @('{INSERT}', '{F2}', '{END}', '{HOME}', '{ENTER}', ' ', '{F1}', '{F11}')
    $key = $keys[$r % $keys.Count]
    foreach ($tk in @('EmiliasPLAYROOM','UnrealGame','Dumper')) {
      try { if ($ws2.AppActivate($tk)) { break } } catch {}
    }
    try { $ws2.SendKeys($key) } catch { Log "sendkeys fail $_" }
    Log "  sent $key"
    foreach ($d in $scanDirs) { if (Test-Path $d) { Get-ChildItem $d -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 3 | ForEach-Object { Log "  outcand $($_.FullName) $($_.Length)" } } }
  }
  if (-not $found) { $found = Find-Usmap }
  $lg2 = Get-ChildItem $saved -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if ($lg2) { Log "LOG2 $($lg2.Name) $($lg2.Length)"; Get-Content $lg2.FullName -Tail 30 | ForEach-Object { Log "  $_" } }
  try { Stop-Process -Id $enginePid -Force -ErrorAction SilentlyContinue } catch {}
  Get-Process -Name 'UnrealGame-Win64-Shipping' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
  Stop-Process -Id $lp.Id -Force -ErrorAction SilentlyContinue
  return $found
}

$target = 'UnrealGame-Win64-Shipping.exe'
$res = Try-Dump 'nullrhi-launcher' $launcher @('-unattended','-nosound','-nosplash','-nullrhi','-log') 90 $target
if (-not $res) { $res = Try-Dump 'windowed-launcher' $launcher @('-unattended','-nosound','-nosplash','-windowed','-d3d11','-ResX=640','-ResY=480','-log') 90 $target }
if (-not $res) { $res = Try-Dump 'shipping-direct' $ship.FullName @($proj,'-unattended','-nosound','-nosplash','-windowed','-d3d11','-ResX=640','-ResY=480','-log') 90 $target }

if ($res) {
  Log "RESULT usmap=$($res.FullName) size=$($res.Length)"
  Copy-Item $res.FullName (Join-Path $OutDir ("Mappings_" + $res.Name)) -Force
  $all = Get-ChildItem $scanDirs -Recurse -File -ErrorAction SilentlyContinue
  Log "output-files=$($all.Count) usmap=$(($all | Where-Object { $_.Extension -eq '.usmap' }).Count) hpp=$(($all | Where-Object { $_.Extension -eq '.hpp' }).Count)"
  $stage = 'D:\stage'
  New-Item -ItemType Directory -Force -Path $stage | Out-Null
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $zip = Join-Path $stage 'Dumper7_Output.zip'
  if (Test-Path $zip) { Remove-Item $zip -Force }
  $tmp = Join-Path $stage 'd7'
  New-Item -ItemType Directory -Force -Path $tmp | Out-Null
  foreach ($d in $scanDirs) { if (Test-Path $d) { Copy-Item (Join-Path $d '*') $tmp -Recurse -Force -ErrorAction SilentlyContinue } }
  [System.IO.Compression.ZipFile]::CreateFromDirectory($tmp, $zip)
  Log "zip=$zip size=$((Get-Item $zip).Length)"
} else {
  Log 'FAILED: no usmap produced'
  $all = Get-ChildItem $scanDirs -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 60
  foreach ($f in $all) { Log "leftover $($f.FullName) $($f.Length)" }
}
Log 'DONE'
