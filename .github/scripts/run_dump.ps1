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

Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class Con {
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumProc cb, IntPtr l);
    public static string All(uint wantPid) {
        var sb2 = new StringBuilder();
        EnumWindows((h, l) => {
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (pid != wantPid) return true;
            var cn = new StringBuilder(256); GetClassNameW(h, cn, 256);
            var tx = new StringBuilder(4096); GetWindowTextW(h, tx, 4096);
            sb2.AppendLine("WIN " + cn.ToString() + " [" + tx.ToString() + "]");
            EnumChildWindows(h, (c, l2) => {
                var t2 = new StringBuilder(4096); GetWindowTextW(c, t2, 4096);
                var c2 = new StringBuilder(256); GetClassNameW(c, c2, 256);
                if (t2.Length > 0) sb2.AppendLine("  CH " + c2.ToString() + " [" + t2.ToString() + "]");
                return true;
            }, IntPtr.Zero);
            return true;
        }, IntPtr.Zero);
        return sb2.ToString();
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
    foreach ($root in @("C:\Dumper-7", "D:\game\demo\Windows")) {
        if (Test-Path -LiteralPath $root) {
            $items = Get-ChildItem -LiteralPath $root -Recurse -ErrorAction SilentlyContinue
            Write-Host "  tree $root : $($items.Count) entries"
            $items | Select-Object -First 40 | ForEach-Object {
                Write-Host ("    {0} {1}" -f $_.FullName, $(if($_.PSIsContainer){"<DIR>"}else{$_.Length}))
            }
        }
    }
    $maps = @()
    foreach ($root in @("C:\Dumper-7", "D:\dumper", "D:\game\demo\Windows")) {
        if (Test-Path -LiteralPath $root) {
            $maps += Get-ChildItem -LiteralPath $root -Filter "*.usmap" -File -Recurse -ErrorAction SilentlyContinue
        }
    }
    foreach ($m in $maps) { Write-Host "  USMAP $($m.FullName) $($m.Length)" }
    if ($maps) { return ($maps | Sort-Object Length -Descending | Select-Object -First 1) }
    # 任何非空的新生成文件也视为线索
    $any = Get-ChildItem "C:\Dumper-7" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Length -gt 0 } | Sort-Object Length -Descending
    if ($any) { Write-Host "  clue files in C:\Dumper-7:"; $any | Select-Object -First 15 | ForEach-Object { Write-Host "    $($_.FullName) $($_.Length)" } }
    return $null
}
function Dump-ConsoleText($procId) {
    Write-Host "  -- dumper console text pid=$procId --"
    try {
        Write-Host ([Con]::All([uint32]$procId))
    } catch { Write-Host "  console text failed: $_" }
    $dl = Get-ChildItem "C:\Dumper-7" -Recurse -Include *.log,*.txt,*.ini -File -ErrorAction SilentlyContinue
    foreach ($f in $dl) { Write-Host "  --- $($f.FullName) ---"; Get-Content $f.FullName -Tail 40 | ForEach-Object { Write-Host "    $_" } }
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

Write-Host "=== 1. cleanup hijack artifacts + prepare output dir ==="
foreach ($n in @("version.dll","xinput1_3.dll","dinput8.dll","winmm.dll")) {
    $p0 = Join-Path $bin $n
    if (Test-Path -LiteralPath $p0) {
        $len = (Get-Item $p0).Length
        if ($len -eq (Get-Item $dll).Length) { Remove-Item -LiteralPath $p0 -Force; Write-Host "  removed fake $n ($len B)" }
        else { Write-Host "  kept genuine $n ($len B)" }
    }
}
New-Item -ItemType Directory -Force -Path "C:\Dumper-7" | Out-Null
Write-Host "  prepared C:\Dumper-7 exists=$(Test-Path 'C:\Dumper-7')"
Get-ChildItem $bin -File -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "    bin $($_.Name)" }

Write-Host "=== 2. launch launcher with nullrhi ==="
Stop-Engine
Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
$p = Start-Process -FilePath $launcher -ArgumentList "-nullrhi -nosound -unattended -nosplash -log" -WorkingDirectory $w -PassThru
Write-Host "  spawn pid=$($p.Id)"

$target = $null
for ($i = 1; $i -le 20; $i++) {
    Start-Sleep -Seconds 5
    $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
    $wsmb = if ($ug) { [int]($ug.WorkingSet64 / 1MB) } else { 0 }
    Write-Host ("  warm t={0}s pid={1} ws={2}MB" -f ($i * 5), $(if($ug){$ug.Id}else{"-"}), $wsmb)
    if ($ug -and $wsmb -ge 400) { $target = $ug; break }
}
if (-not $target) { Write-Host "ABORT: engine never reached 400MB"; Stop-Engine; exit 0 }
Write-Host "  engine ready pid=$($target.Id) ws=$([int]($target.WorkingSet64/1MB))MB; settle 90s"
Start-Sleep -Seconds 90
Show-Windows "preinject" $target.Id
Save-Log "preinject"

Write-Host "=== 2. remote inject (v23 fixed) ==="
$injLog = Join-Path $outDir "inject_dll.txt"
$injErr = Join-Path $outDir "inject_err.txt"
$inj = Start-Process -FilePath "python" -ArgumentList @(".github/scripts/inject.py") -WorkingDirectory (Get-Location).Path `
       -RedirectStandardOutput $injLog -RedirectStandardError $injErr -PassThru -NoNewWindow
$inj.WaitForExit(180000) | Out-Null
Write-Host "  injector exit=$($inj.ExitCode)"
Write-Host "  --- injector stdout ---"
if (Test-Path $injLog) { Get-Content $injLog | ForEach-Object { Write-Host "    $_" } }
Write-Host "  --- injector stderr ---"
if (Test-Path $injErr) { Get-Content $injErr | ForEach-Object { Write-Host "    $_" } }

Write-Host "=== 3. post-inject: hotkeys + windows + output hunt ==="
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Keys {
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    public static void Tap(byte vk) {
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(60);
        keybd_event(vk, 0, 2, UIntPtr.Zero);
    }
}
"@ -ErrorAction SilentlyContinue
$hit = $null
for ($j = 1; $j -le 60; $j++) {
    Start-Sleep -Seconds 5
    $al = Get-Process -Id $target.Id -ErrorAction SilentlyContinue
    $mods = @()
    if ($al) { try { $mods = $al.Modules | Where-Object { $_.ModuleName -like "Dumper*" } | ForEach-Object { $_.ModuleName } } catch {} }
    if ($j % 2 -eq 0) { Write-Host ("  hold t=+{0}s alive={1} ws={2}MB dumpermod={3}" -f ($j*5), ($al -ne $null), $(if($al){[int]($al.WorkingSet64/1MB)}else{0}), ($(if($mods){$mods -join "|"}else{"none"}))) }
    if ($j -eq 3 -or $j -eq 12) { Show-Windows "post" $target.Id; Dump-ConsoleText $target.Id }
    # 模拟热键：Insert / F2 / End / Home / Delete / ScrollLock
    if ($j % 4 -eq 0 -and $al) {
        foreach ($vk in @(0x2D, 0x71, 0x23, 0x24, 0x0D, 0x20, 0x70)) { try { [Keys]::Tap([byte]$vk) } catch {} }
        Write-Host "  sent hotkeys Insert/F2/End/Home/Enter/Space/F1"
    }
    if ($j % 3 -eq 0) { $f = Find-Output; if ($f) { $hit = $f; break } }
    if (-not $al) { Write-Host "  engine exited at +$($j*5)s"; break }
}
Save-Log "postinject"
Show-LogTail "postinject" 40

Write-Host "=== 4. wait for dumper output to settle ==="
$waitDeadline = (Get-Date).AddMinutes(20)
$lastSum = -1
while ((Get-Date) -lt $waitDeadline) {
    $mNow = @(Get-ChildItem "C:\Dumper-7" -Filter "*.usmap" -File -Recurse -ErrorAction SilentlyContinue)
    $hNow = @(Get-ChildItem "C:\Dumper-7" -Filter "*.hpp" -File -Recurse -ErrorAction SilentlyContinue)
    $jNow = @(Get-ChildItem "C:\Dumper-7" -Filter "*.json" -File -Recurse -ErrorAction SilentlyContinue)
    $sum = 0
    if ($mNow.Count -gt 0) { $sum = [int](($mNow | Measure-Object Length -Sum).Sum) }
    $total = 0
    $allNow = @(Get-ChildItem "C:\Dumper-7" -File -Recurse -ErrorAction SilentlyContinue)
    if ($allNow.Count -gt 0) { $total = [int](($allNow | Measure-Object Length -Sum).Sum) }
    Write-Host ("  wait usmap={0} usmapsz={1} hpp={2} json={3} files={4} totalmb={5}" -f $mNow.Count, $sum, $hNow.Count, $jNow.Count, $allNow.Count, [int]($total/1MB))
    if ($mNow.Count -gt 0 -and $hNow.Count -gt 20 -and $sum -eq $lastSum) { Write-Host "  output stable"; break }
    if (-not $hit -and $mNow.Count -gt 0) { $hit = $mNow | Sort-Object Length -Descending | Select-Object -First 1 }
    $lastSum = $sum
    Start-Sleep -Seconds 15
}
if (-not $hit) { $f = Find-Output; if ($f) { $hit = $f } }

Write-Host "=== 5. result ==="
if ($hit) { Copy-Item -LiteralPath $hit.FullName -Destination (Join-Path $outDir "Mappings_$($hit.Name)") -Force; Write-Host "DONE $($hit.FullName) $($hit.Length)" }
else { Write-Host "FAILED: no usmap"
Get-ChildItem "C:\Dumper-7" -Recurse -ErrorAction SilentlyContinue | Select-Object FullName, Length | Format-Table -AutoSize | Out-String | Write-Host }

Write-Host "=== 6. zip whole C:\Dumper-7 for artifact ==="
New-Item -ItemType Directory -Force -Path "D:\upload_stage" | Out-Null
$zip = "D:\upload_stage\Dumper7_Full_Output.zip"
if (Test-Path "C:\Dumper-7") {
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
    Compress-Archive -Path "C:\Dumper-7\*" -DestinationPath $zip -CompressionLevel Optimal -Force
    $z = Get-Item -LiteralPath $zip
    Write-Host "Zipped C:\Dumper-7 successfully! bytes=$($z.Length)"
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $za = [System.IO.Compression.ZipFile]::OpenRead($zip)
        $us = @($za.Entries | Where-Object { $_.FullName -like "*.usmap" })
        Write-Host "  zip entries=$($za.Entries.Count) usmapEntries=$($us.Count)"
        foreach ($e in $us) { Write-Host "    ZIPUSMAP $($e.FullName) $($e.Length)" }
        $za.Dispose()
    } catch { Write-Host "  zip verify failed: $_" }
} else { Write-Host "WARN: C:\Dumper-7 missing, nothing to zip" }
Get-ChildItem $outDir -File -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize | Out-String | Write-Host
Get-ChildItem "D:\upload_stage" -File -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize | Out-String | Write-Host
