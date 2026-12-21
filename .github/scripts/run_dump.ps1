$ErrorActionPreference = "Continue"
$w        = "D:\game\demo\Windows"
$uni      = Join-Path $w "Engine\Binaries\Win64\UnrealGame.exe"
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
            res.Add("WIN cls=" + cn.ToString() + " text=" + sb.ToString());
            EnumChildWindows(h, (ch, l2) => {
                var t = new StringBuilder(2048); GetWindowTextW(ch, t, 2048);
                if (t.Length > 0) res.Add("  CHILD text=" + t.ToString());
                return true;
            }, IntPtr.Zero);
            return true;
        }, IntPtr.Zero);
        return res;
    }
}
"@

function Dump-WindowText($tag, $procId) {
    try {
        $items = [WinEnum]::Texts([uint32]$procId)
        if ($items.Count -eq 0) { Write-Host "[$tag] no windows pid=$procId"; return }
        Write-Host "[$tag] windows pid=$procId"
        $items | Select-Object -First 20 | ForEach-Object { Write-Host "    $_" }
    } catch { Write-Host "[$tag] enum failed: $_" }
}
function Stop-Engine {
    Get-Process -Name UnrealGame, MyProject -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
}
function Newest-Log {
    Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
function Save-Log($tag) {
    $lg = Newest-Log
    if ($lg) { Copy-Item -LiteralPath $lg.FullName -Destination (Join-Path $outDir "MyProject_$tag.log") -Force; return $lg }
    return $null
}
function Show-LogTail($tag, $n) {
    $lg = Newest-Log
    if (-not $lg) { Write-Host "[$tag] no log"; return }
    Write-Host "[$tag] log=$($lg.Name) size=$($lg.Length)"
    Get-Content $lg.FullName -Tail $n | ForEach-Object { Write-Host "  $_" }
}
function Find-Usmap {
    $roots = @("D:\", "C:\Users", "C:\Windows\Temp", $env:TEMP)
    foreach ($r in $roots) {
        if (-not $r) { continue }
        $f = Get-ChildItem -Path $r -Filter "*.usmap" -Recurse -File -ErrorAction SilentlyContinue |
             Where-Object { $_.FullName -notlike "*\dumper\Dumper-7*" } | Select-Object -First 1
        if ($f) { return $f }
    }
    $d = Get-ChildItem -Path "D:\", "C:\Users" -Filter "Dumper-7*" -Recurse -Directory -ErrorAction SilentlyContinue | Select-Object -First 5
    foreach ($x in $d) {
        Write-Host "  dumper-out dir: $($x.FullName)"
        Get-ChildItem $x.FullName -File -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "    file $($_.Name) $($_.Length)" }
    }
    return $null
}

Write-Host "=== 0. runtime prerequisites ==="
Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Select-Object Name | Format-List | Out-String | Write-Host
$choco = Get-Command choco.exe -ErrorAction SilentlyContinue
if ($choco) {
    foreach ($pkg in @("vcredist140","directx")) {
        Write-Host "  choco install $pkg"
        try { & choco install -y --no-progress $pkg 2>&1 | Select-Object -Last 3 | ForEach-Object { Write-Host "    $_" } }
        catch { Write-Host "    choco $pkg failed: $_" }
    }
} else { Write-Host "  choco not available" }
$prereq = Get-ChildItem $w -Recurse -Filter "UEPrereqSetup_x64.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($prereq) {
    Write-Host "  install $($prereq.FullName)"
    try { $pp = Start-Process -FilePath $prereq.FullName -ArgumentList "/quiet /norestart" -Wait -PassThru; Write-Host "  prereq exit=$($pp.ExitCode)" }
    catch { Write-Host "  prereq failed: $_" }
}
foreach ($d in @("XINPUT1_3.dll","d3dcompiler_47.dll","XAudio2_9.dll","vcruntime140.dll")) {
    Write-Host ("  {0} present={1}" -f $d, ((Get-ChildItem "C:\Windows\System32" -Filter $d -ErrorAction SilentlyContinue) -ne $null))
}

Write-Host "=== 1. plan ==="
foreach ($p in @($launcher, $uni)) { Write-Host "  exists=$(Test-Path -LiteralPath $p) $p" }
Write-Host "  MyProject\Binaries exists=$(Test-Path -LiteralPath (Join-Path $w 'MyProject\Binaries'))"

$hit = $null
$label = "launcher_nullrhi"
Write-Host "=== start $label ==="
Stop-Engine
Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

$p = Start-Process -FilePath $launcher -ArgumentList "-nullrhi -nosound -unattended -nosplash -log" -WorkingDirectory $w -PassThru
Write-Host "  spawn pid=$($p.Id)"

$target = $null
for ($i = 1; $i -le 24; $i++) {
    Start-Sleep -Seconds 5
    $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
    $wsmb = if ($ug) { [int]($ug.WorkingSet64 / 1MB) } else { 0 }
    Write-Host ("  warm t={0}s pid={1} ws={2}MB" -f ($i * 5), $(if($ug){$ug.Id}else{"-"}), $wsmb)
    if ($i -eq 2 -and $ug) { Dump-WindowText $label $ug.Id }
    if ($ug -and $wsmb -ge 400) { $target = $ug; break }
}
if (-not $target) { Write-Host "  engine never reached 400MB"; Show-LogTail $label 40; Stop-Engine; }
if ($target) {
    Write-Host "  settled, waiting 90s for GObjects before inject"
    for ($i = 1; $i -le 18; $i++) {
        Start-Sleep -Seconds 5
        $al = Get-Process -Id $target.Id -ErrorAction SilentlyContinue
        if (-not $al) { Write-Host "  died at +$($i*5)s"; break }
        if ($i % 3 -eq 0) { Write-Host ("  post t=+{0}s ws={1}MB" -f ($i*5), [int]($al.WorkingSet64/1MB)) }
    }
    $pre = Save-Log "$($label)_preinject"
    Show-LogTail $label 25

    $injLog = Join-Path $outDir "inject_$label.txt"
    $inj = Start-Process -FilePath "python" -ArgumentList @(".github/scripts/inject.py") -WorkingDirectory (Get-Location).Path `
           -RedirectStandardOutput $injLog -RedirectStandardError (Join-Path $outDir "inject_err_$label.txt") -PassThru -NoNewWindow
    Write-Host "  injector pid=$($inj.Id)"
    Start-Sleep -Seconds 6
    if (Test-Path $injLog) { Get-Content $injLog | ForEach-Object { Write-Host "    $_" } }

    for ($j = 1; $j -le 72; $j++) {
        Start-Sleep -Seconds 5
        $u = Find-Usmap
        if ($u) { Write-Host ("  => USMAP {0} size={1}" -f $u.FullName, $u.Length); $hit = $u; break }
        $al = Get-Process -Id $target.Id -ErrorAction SilentlyContinue
        if ($j % 3 -eq 0) {
            $mods = @()
            if ($al) { try { $mods = $al.Modules | Where-Object { $_.ModuleName -like "Dumper*" } | ForEach-Object { $_.ModuleName } } catch {} }
            Write-Host ("  hunt t=+{0}s alive={1} dumpermod={2}" -f ($j*5), ($al -ne $null), ($(if($mods){$mods -join ","}else{"none"})))
        }
        if (-not $al -and $j -gt 6) { Write-Host "  engine exited"; break }
    }
    if (Test-Path $injLog) { Write-Host "  --- injector ---"; Get-Content $injLog -Tail 20 | ForEach-Object { Write-Host "    $_" } }
    Save-Log "$($label)_postinject" | Out-Null
    Show-LogTail $label 40
    if (-not $hit) { Stop-Engine }
}

Write-Host "=== result ==="
if ($hit) {
    Copy-Item -LiteralPath $hit.FullName -Destination (Join-Path $outDir "Mappings.usmap") -Force
    Write-Host "DONE $($hit.FullName)"
} else { Write-Host "FAILED: no usmap" }
Get-ChildItem $outDir -File -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize | Out-String | Write-Host
