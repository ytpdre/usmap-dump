param([string]$Root = "D:\game", [string]$OutDir = "D:\out")

$ErrorActionPreference = "SilentlyContinue"
$ProgressPreference = "SilentlyContinue"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$log = Join-Path $OutDir "run_emilia.log"
if (Test-Path $log) { Remove-Item $log -Force }

function Log([string]$m) {
  $s = "[run] $m"
  Write-Host $s
  Add-Content -Path $log -Value $s -Encoding UTF8
}

Log "root=$Root"
$cnDir = Get-ChildItem $Root -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '[^\x00-\x7F]' } | Select-Object -First 1
if ($cnDir) {
  $asciiRoot = "D:\G"
  if (Test-Path $asciiRoot) { Remove-Item $asciiRoot -Recurse -Force -ErrorAction SilentlyContinue }
  try {
    Move-Item $cnDir.FullName $asciiRoot -Force -ErrorAction Stop
    Log ("moved non-ascii dir -> " + $asciiRoot)
    $Root = $asciiRoot
  } catch { Log ("move failed: " + $_.Exception.Message) }
}
Log ("dll=" + (Get-Item "D:\dumper\Dumper-7.dll").Length)

# ---------- 1. 目录结构诊断 ----------
Log "===== DIR TREE ====="
Get-ChildItem $Root -Directory -Recurse -Depth 2 | Select-Object -First 100 | ForEach-Object {
  Log ("DIR " + $_.FullName.Substring($Root.Length))
}
Log "===== EXE LIST ====="
$exes = Get-ChildItem $Root -Recurse -Filter *.exe | Sort-Object Length -Descending
foreach ($e in $exes) { Log ("EXE " + $e.FullName.Substring($Root.Length) + " size=" + $e.Length) }
Log "===== UPROJECT / UCAS ====="
Get-ChildItem $Root -Recurse -Include *.uproject,*.ucas,*.utoc | Select-Object -First 20 | ForEach-Object { Log ("PKG " + $_.FullName.Substring($Root.Length) + " " + $_.Length) }

# ---------- 2. 运行库 ----------
Log "===== PREREQ ====="
$prereq = Get-ChildItem $Root -Recurse -Filter "UEPrereqSetup_x64.exe" | Select-Object -First 1
if ($prereq) {
  Log ("prereq found " + $prereq.FullName)
  Start-Process -FilePath $prereq.FullName -ArgumentList "/quiet", "/norestart" -Wait -ErrorAction SilentlyContinue
  Log "prereq exit done"
} else { Log "prereq NOT found" }
$choco = "C:\ProgramData\chocolatey\bin\choco.exe"
if (Test-Path $choco) {
  Log "choco install vcredist + directx"
  & $choco install -y vcredist140 --no-progress 2>&1 | Out-Null
  & $choco install -y directx --no-progress 2>&1 | Out-Null
  Log "choco done"
} else { Log "choco missing" }

# ---------- 3. 选 launcher ----------
$exclude = 'Shipping', 'Crash', 'Prereq', 'Uninstall', 'Bootstrap', 'Setup', 'UnityCrash'
$cands = $exes | Where-Object { $n = $_.Name; -not ($exclude | Where-Object { $n -like "*$_*" }) }
$launcher = ($cands | Where-Object { $_.Name -like "*PLAYROOM*" } | Select-Object -First 1)
if (-not $launcher) { $launcher = ($cands | Select-Object -First 1) }
$shipping = $exes | Where-Object { $_.Name -like "*Shipping*" -and $_.FullName -notlike "*\VR\*" } | Select-Object -First 1
if (-not $shipping) { $shipping = $exes | Where-Object { $_.Name -like "*Shipping*" } | Select-Object -First 1 }
Log ("launcher=" + $(if ($launcher) { $launcher.FullName } else { "none" }))
Log ("shipping=" + $(if ($shipping) { $shipping.FullName } else { "none" }))

# ---------- 4. uproject ----------
$up = Get-ChildItem $Root -Recurse -Filter *.uproject | Select-Object -First 1
$upPath = if ($up) { $up.FullName } else { "" }
if (-not $upPath -and $shipping) {
  $gdir = Split-Path (Split-Path (Split-Path (Split-Path $shipping.FullName)))
  $upPath = Join-Path $gdir "EmiliasPLAYROOM.uproject"
  if (-not (Test-Path $upPath)) { '{"FileVersion":3,"EngineAssociation":"5.1","Category":"","Description":""}' | Set-Content -Path $upPath -Encoding ASCII }
}
Log "uproject=$upPath"

# ---------- 5. 输出目录 ----------
$scan = @("C:\Dumper-7", "D:\dumper", (Join-Path $Root "Dumper-7"), (Join-Path $Root "Output"))
foreach ($s in $scan) { New-Item -ItemType Directory -Force -Path $s | Out-Null }

function Find-Usmap {
  $all = @()
  foreach ($base in $scan) {
    try { $all += Get-ChildItem -Path $base -Recurse -Filter *.usmap -ErrorAction SilentlyContinue } catch { }
  }
  try { $all += Get-ChildItem -Path $Root -Recurse -Filter *.usmap -ErrorAction SilentlyContinue } catch { }
  $u = $all | Sort-Object Length -Descending | Select-Object -First 1
  if ($u) { return $u.FullName } else { return $null }
}

function Dump-GameLogs([string]$tag) {
  $logs = @()
  if (Test-Path 'D:\G\game.log') { $logs += Get-Item 'D:\G\game.log' }
  $logs += (Get-ChildItem $Root -Recurse -Filter *.log -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'Prohibit.log' } | Sort-Object LastWriteTime -Descending | Select-Object -First 2)
  $logs = @($logs | Select-Object -First 3)
  foreach ($l in $logs) {
    Log ("GAMELOG " + $l.FullName + " bytes=" + $l.Length)
    Get-Content $l.FullName -Tail 45 -ErrorAction SilentlyContinue | ForEach-Object { Log ("  | " + $_) }
  }
  if (-not $logs) { Log ("GAMELOG none for " + $tag) }
}

function Try-Dump([string]$tag, [string]$exe, [string]$args_) {
  Log ("######## START " + $tag + " exe=" + $exe + " args=" + $args_)
  if (-not $exe) { Log "ABORT: no exe"; return $null }
  Get-Process | Where-Object { $_.ProcessName -like "*Unreal*" -or $_.ProcessName -like "*Emilia*" -or $_.ProcessName -like "*PLAYROOM*" } | Stop-Process -Force
  Start-Sleep -Seconds 10
  $wd = Split-Path $exe
  $p = Start-Process -FilePath $exe -ArgumentList $args_ -WorkingDirectory $wd -PassThru
  Log ("launcher pid=" + $p.Id)
  $ok = $false
  $engName = ""
  $engId = 0
  for ($i = 0; $i -lt 50; $i++) {
    Start-Sleep -Seconds 3
    $eng = Get-Process | Where-Object { ($_.ProcessName -like "*Unreal*" -or $_.ProcessName -like "*PLAYROOM*") -and $_.Id -ne $p.Id }
    $alive = (Get-Process -Id $p.Id -ErrorAction SilentlyContinue)
    if ($eng) {
      $e0 = $eng | Select-Object -First 1
      $mem = [math]::Round($e0.WorkingSet64 / 1MB)
      $wnd = $e0.MainWindowHandle
      $engName = $e0.ProcessName
      $engId = $e0.Id
      Log ("[" + $i + "] engine pid=" + $e0.Id + " name=" + $engName + " mem=" + $mem + "MB window=" + $wnd + " threads=" + $e0.Threads.Count)
      if ($mem -ge 400 -or ($wnd -ne 0 -and $mem -ge 150) -or ($i -ge 40 -and $mem -ge 150)) { $ok = $true; break }
    } elseif (-not $alive) {
      Log ("[" + $i + "] launcher exited no engine")
      break
    } else {
      Log ("[" + $i + "] launcher only mem=" + [math]::Round($p.WorkingSet64 / 1MB) + "MB")
    }
  }
  if (-not $ok) {
    Log ("ABORT: engine not ready (" + $tag + ")")
    Dump-GameLogs $tag
    Get-Process | Where-Object { $_.ProcessName -like "*Unreal*" -or $_.ProcessName -like "*Emilia*" -or $_.ProcessName -like "*PLAYROOM*" } | Stop-Process -Force
    return $null
  }
  Log "engine ready, wait 60s"
  Start-Sleep -Seconds 60
  Dump-GameLogs ($tag + "-pre")

  if (-not $engName) { $engName = Split-Path $exe -Leaf }
  $env:TARGET_EXE = $engName
  Log ("inject target=" + $env:TARGET_EXE)
  & python .github/scripts/inject_emilia.py 2>&1 | ForEach-Object { Log ("  inj| " + $_) }

  for ($r = 0; $r -lt 25; $r++) {
    Start-Sleep -Seconds 12
    $um = Find-Usmap
    if ($um) { Log ("FOUND usmap " + $um); break }
    $mods = Get-Process | Where-Object { $_.ProcessName -like "*Unreal*" } | ForEach-Object { $_.Modules | Where-Object { $_.ModuleName -like "*Dumper*" } | ForEach-Object { $_.ModuleName } }
    Log ("[$r] dumper_mods=" + ($mods -join ',') + " usmap=none")
    try {
      $ws = New-Object -ComObject WScript.Shell
      $null = $ws.AppActivate($engId)
      Start-Sleep -Milliseconds 500
      $ws.SendKeys("{INSERT}")
      Start-Sleep -Milliseconds 800
      $ws.SendKeys("{ENTER}")
    } catch { Log ("hotkey err " + $_.Exception.Message) }
  }
  $um = Find-Usmap
  Dump-GameLogs ($tag + "-post")
  Get-Process | Where-Object { $_.ProcessName -like "*Unreal*" -or $_.ProcessName -like "*Emilia*" -or $_.ProcessName -like "*PLAYROOM*" } | Stop-Process -Force
  return $um
}

$found = $null
$attempts = @()
if ($launcher) {
  $attempts += @{ tag = "launcher-nullrhi"; exe = $launcher.FullName; a = "-unattended -nosound -nosplash -nullrhi -nohmd -log -abslog=D:\G\game.log" }
}
if ($shipping) {
  $attempts += @{ tag = "shipping-windowed"; exe = $shipping.FullName; a = "-unattended -nosound -nosplash -windowed -d3d11 -ResX=640 -ResY=480 -log" }
  if ($upPath) { $attempts += @{ tag = "shipping-project"; exe = $shipping.FullName; a = ("`"$upPath`" -unattended -nosound -nosplash -windowed -d3d11 -ResX=640 -ResY=480 -log") } }
}

foreach ($at in $attempts) {
  $found = Try-Dump $at.tag $at.exe $at.a
  if ($found) { break }
}

if ($found) {
  $dest = Join-Path $OutDir ("Mappings_" + (Split-Path $found -Leaf))
  Copy-Item $found $dest -Force
  Log ("OK usmap=" + $found + " -> " + $dest + " size=" + (Get-Item $dest).Length)
  $stage = "D:\stage\d7"
  New-Item -ItemType Directory -Force -Path $stage | Out-Null
  foreach ($s2 in $scan) { if (Test-Path $s2) { Copy-Item (Join-Path $s2 '*') $stage -Recurse -Force -ErrorAction SilentlyContinue } }
  $dm = Get-ChildItem $stage -Recurse -Filter *.usmap -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 1
  if ($dm) { Log ("stage_usmap=" + $dm.FullName + " size=" + $dm.Length) }
  Copy-Item $found (Join-Path $OutDir "usmap_latest.usmap") -Force
  Log ("outdir usmap_latest size=" + (Get-Item (Join-Path $OutDir "usmap_latest.usmap")).Length)
  Compress-Archive -Path "$stage\*" -DestinationPath "D:\stage\Dumper7_Output.zip" -Force
  Log ("zip=" + (Get-Item "D:\stage\Dumper7_Output.zip").Length)
} else {
  Log "FAILED: no usmap produced"
  Get-ChildItem $scan, $Root -Recurse -Filter *.usmap | Select-Object -First 10 | ForEach-Object { Log ("leftover " + $_.FullName + " " + $_.Length) }
}
