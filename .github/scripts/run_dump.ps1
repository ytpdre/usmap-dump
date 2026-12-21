$ErrorActionPreference = "Continue"
$w        = "D:\game\demo\Windows"
$bin      = Join-Path $w "Engine\Binaries\Win64"
$uni      = Join-Path $bin "UnrealGame.exe"
$launcher = Join-Path $w "MyProject.exe"
$saved    = Join-Path $w "MyProject\Saved\Logs"
$dumpDir  = "D:\dumper"
$dll      = Join-Path $dumpDir "Dumper-7.dll"
$outDir   = "D:\out"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

Add-Type @"
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class WinEnum {
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumProc cb, IntPtr l);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    public static List<string> Texts(uint wantPid) {
        var res = new List<string>();
        EnumWindows((h, l) => {
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (pid != wantPid) return true;
            var sb = new StringBuilder(1024); GetWindowTextW(h, sb, 1024);
            var cn = new StringBuilder(128);  GetClassNameW(h, cn, 128);
            res.Add("WIN cls=" + cn.ToString() + " text=[" + sb.ToString() + "]");
            EnumChildWindows(h, (ch, l2) => {
                var t = new StringBuilder(2048); GetWindowTextW(ch, t, 2048);
                if (t.Length > 0) res.Add("  CHILD text=[" + t.ToString() + "]");
                return true;
            }, IntPtr.Zero);
            return true;
        }, IntPtr.Zero);
        return res;
    }
}
"@

function Show-Windows($tag, $procId) {
    try {
        $items = [WinEnum]::Texts([uint32]$procId)
        if ($items.Count -eq 0) { Write-Host "[$tag] no windows pid=$procId"; return }
        Write-Host "[$tag] windows pid=$procId"
        $items | Select-Object -First 25 | ForEach-Object { Write-Host "    $_" }
    } catch { Write-Host "[$tag] enum failed: $_" }
}
function Stop-Engine {
    Get-Process -Name UnrealGame, MyProject -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
}
function Newest-Log { Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1 }
function Save-Log($tag) {
    $lg = Newest-Log
    if ($lg) { Copy-Item -LiteralPath $lg.FullName -Destination (Join-Path $outDir "MyProject_$tag.log") -Force }
}
function Show-LogTail($tag, $n) {
    $lg = Newest-Log
    if (-not $lg) { Write-Host "[$tag] no log"; return }
    Write-Host "[$tag] log=$($lg.Name) size=$($lg.Length)"
    Get-Content $lg.FullName -Tail $n | ForEach-Object { Write-Host "  $_" }
}
function Find-Output {
    Write-Host "  -- searching dumper output --"
    $dirs = @()
    foreach ($root in @("C:\", "D:\")) {
        $dirs += Get-ChildItem -Path $root -Filter "Dumper-7*" -Directory -Recurse -Depth 3 -ErrorAction SilentlyContinue
    }
    foreach ($d in $dirs) {
        Write-Host "  dir $($d.FullName)"
        Get-ChildItem $d.FullName -File -ErrorAction SilentlyContinue | Select-Object -First 12 | ForEach-Object { Write-Host "    file $($_.Name) $($_.Length)" }
    }
    $maps = @()
    foreach ($root in @("D:\", "C:\Users", $bin)) {
        $maps += Get-ChildItem -Path $root -Filter "*.usmap" -File -Recurse -ErrorAction SilentlyContinue
    }
    foreach ($m in $maps) { Write-Host "  usmap $($m.FullName) $($m.Length)" }
    return ($maps | Select-Object -First 1)
}

Write-Host "=== 0. runtime prerequisites ==="
$choco = Get-Command choco.exe -ErrorAction SilentlyContinue
if ($choco) {
    foreach ($pkg in @("vcredist140","directx")) {
        try { & choco install -y --no-progress $pkg 2>&1 | Select-Object -Last 2 | ForEach-Object { Write-Host "    $_" } } catch {}
    }
}
$prereq = Get-ChildItem $w -Recurse -Filter "UEPrereqSetup_x64.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($prereq) { $pp = Start-Process -FilePath $prereq.FullName -ArgumentList "/quiet /norestart" -Wait -PassThru; Write-Host "  prereq exit=$($pp.ExitCode)" }

Write-Host "=== 1. DLL side-load setup ==="
$targets_dll = @("version.dll")
foreach ($n in $targets_dll) {
    $dst = Join-Path $bin $n
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue }
    Copy-Item -LiteralPath $dll -Destination $dst -Force
    Write-Host "  copied Dumper-7.dll -> $dst size=$((Get-Item $dst).Length)"
}
if (Test-Path -LiteralPath $bin) { Get-ChildItem $bin -File | Select-Object -First 15 | ForEach-Object { Write-Host "    bin $($_.Name)" } }

Write-Host "=== 2. launch launcher with nullrhi ==="
Stop-Engine
Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
$p = Start-Process -FilePath $launcher -ArgumentList "-nullrhi -nosound -unattended -nosplash -log" -WorkingDirectory $w -PassThru
Write-Host "  spawn pid=$($p.Id)"

$target = $null
for ($i = 1; $i -le 24; $i++) {
    Start-Sleep -Seconds 5
    $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
    $wsmb = if ($ug) { [int]($ug.WorkingSet64 / 1MB) } else { 0 }
    $mods = @()
    if ($ug) { try { $mods = $ug.Modules | Where-Object { $_.ModuleName -like "Dumper*" -or $_.ModuleName -like "version*" } | ForEach-Object { $_.ModuleName } } catch {} }
    Write-Host ("  warm t={0}s pid={1} ws={2}MB dlls={3}" -f ($i * 5), $(if($ug){$ug.Id}else{"-"}), $wsmb, ($(if($mods){$mods -join "|"}else{"none"})))
    if ($i -le 4 -and $ug) { Show-Windows "t$($i*5)" $ug.Id }
    if ($ug -and $wsmb -ge 400) { $target = $ug; break }
}
$hit = $null
if ($target) {
    Write-Host "  engine up pid=$($target.Id); holding and polling for dump output"
    for ($j = 1; $j -le 60; $j++) {
        Start-Sleep -Seconds 5
        $al = Get-Process -Id $target.Id -ErrorAction SilentlyContinue
        if ($j % 3 -eq 0) {
            $mods = @()
            if ($al) { try { $mods = $al.Modules | Where-Object { $_.ModuleName -like "Dumper*" -or $_.ModuleName -like "version*" } | ForEach-Object { $_.ModuleName } } catch {} }
            Write-Host ("  hold t=+{0}s alive={1} dlls={2}" -f ($j*5), ($al -ne $null), ($(if($mods){$mods -join "|"}else{"none"})))
        }
        if ($j -eq 6 -and $al) { Show-Windows "post" $target.Id }
        if ($j % 6 -eq 0) {
            $f = Find-Output
            if ($f) { $hit = $f; break }
        }
        if (-not $al) { Write-Host "  engine exited at +$($j*5)s"; break }
    }
    Save-Log "sidelaod_after"
    Show-LogTail "sidelaod" 30
}

Write-Host "=== 3. fallback: remote inject if still nothing ==="
if (-not $hit) {
    Stop-Engine
    Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    $p2 = Start-Process -FilePath $launcher -ArgumentList "-nullrhi -nosound -unattended -nosplash -log" -WorkingDirectory $w -PassThru
    for ($i = 1; $i -le 24; $i++) {
        Start-Sleep -Seconds 5
        $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
        if ($ug -and [int]($ug.WorkingSet64/1MB) -ge 400) { Write-Host "  warm pid=$($ug.Id) ws=$([int]($ug.WorkingSet64/1MB))MB"; break }
    }
    $injLog = Join-Path $outDir "inject_dll.txt"
    $inj = Start-Process -FilePath "python" -ArgumentList @(".github/scripts/inject.py") -WorkingDirectory (Get-Location).Path `
           -RedirectStandardOutput $injLog -RedirectStandardError (Join-Path $outDir "inject_err.txt") -PassThru -NoNewWindow
    Write-Host "  injector pid=$($inj.Id)"
    for ($j = 1; $j -le 48; $j++) {
        Start-Sleep -Seconds 5
        $f = Find-Output
        if ($f) { $hit = $f; break }
        if ($j % 4 -eq 0) { Write-Host ("  injhold t=+{0}s" -f ($j*5)) }
    }
    if (Test-Path $injLog) { Write-Host "  --- injector ---"; Get-Content $injLog -Tail 30 | ForEach-Object { Write-Host "    $_" } }
    Save-Log "inject_after"
    Show-LogTail "inject" 30
}

Write-Host "=== result ==="
if ($hit) { Copy-Item -LiteralPath $hit.FullName -Destination (Join-Path $outDir "Mappings.usmap") -Force; Write-Host "DONE $($hit.FullName)" }
else { Write-Host "FAILED: no usmap" }
Get-ChildItem $outDir -File -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize | Out-String | Write-Host
