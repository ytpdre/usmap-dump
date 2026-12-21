$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"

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
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    public static List<string> Texts(uint wantPid) {
        var res = new List<string>();
        EnumWindows((h, l) => {
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (pid != wantPid) return true;
            var sb = new StringBuilder(1024); GetWindowTextW(h, sb, 1024);
            var cn = new StringBuilder(128);  GetClassNameW(h, cn, 128);
            res.Add("WIN cls=" + cn.ToString() + " vis=" + IsWindowVisible(h) + " text=" + sb.ToString());
            EnumChildWindows(h, (ch, l2) => {
                var t = new StringBuilder(2048); GetWindowTextW(ch, t, 2048);
                var c2 = new StringBuilder(128); GetClassNameW(ch, c2, 128);
                if (t.Length > 0) res.Add("  CHILD cls=" + c2.ToString() + " text=" + t.ToString());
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
        Write-Host "[$tag] windows pid=$procId count=$($items.Count)"
        $items | Select-Object -First 30 | ForEach-Object { Write-Host "    $_" }
    } catch { Write-Host "[$tag] enum failed: $_" }
}
function Stop-Engine {
    Get-Process -Name UnrealGame, MyProject -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
function Clear-Old {
    Get-ChildItem $dumpDir -Filter "*.usmap" -Recurse -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
}
function Show-LogTail($tag) {
    $lg = Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $lg) { Write-Host "[$tag] no log under $saved"; return }
    Write-Host "[$tag] log=$($lg.Name) size=$($lg.Length)"
    Select-String -LiteralPath $lg.FullName -Pattern "D3D11|D3D12|Vulkan|NullRHI|Adapter|Fatal|Error|Exit|Crash" -ErrorAction SilentlyContinue |
        Select-Object -Last 20 | ForEach-Object { Write-Host "  $($_.Line)" }
}

Write-Host "=== 0. adapters ==="
Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Select-Object Name, DriverVersion | Format-List | Out-String | Write-Host

Write-Host "=== 1. runtime prerequisites ==="
$choco = Get-Command choco.exe -ErrorAction SilentlyContinue
if ($choco) {
    foreach ($pkg in @("vcredist140","directx")) {
        Write-Host "  choco install $pkg"
        try { & choco install -y --no-progress $pkg 2>&1 | Select-Object -Last 4 | ForEach-Object { Write-Host "    $_" } }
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
    $hit = Get-ChildItem "C:\Windows\System32" -Filter $d -ErrorAction SilentlyContinue
    Write-Host ("  {0} present={1}" -f $d, ($hit -ne $null))
}

Write-Host "=== 2. enumerate executables ==="
$exes = Get-ChildItem $w -Recurse -Filter *.exe -ErrorAction SilentlyContinue |
        Sort-Object Length -Descending
foreach ($e in $exes) { Write-Host ("  {0} {1}" -f $e.Length, $e.FullName) }
Write-Host "  MyProject\Binaries exists=$(Test-Path -LiteralPath (Join-Path $w 'MyProject\Binaries'))"

$targets = @()
if (Test-Path -LiteralPath $uni) { $targets += @{ exe = $uni; tag = "engine" } }
foreach ($e in $exes) {
    if ($e.Name -match "Shipping" -or $e.FullName -match "\\Binaries\\Win64\\") {
        if (-not ($targets | Where-Object { $_.exe -eq $e.FullName })) { $targets += @{ exe = $e.FullName; tag = "binaries" } }
    }
}
if (Test-Path -LiteralPath $launcher) { $targets += @{ exe = $launcher; tag = "launcher" } }
Write-Host "  targets=$($targets.Count)"
$targets | ForEach-Object { Write-Host "    $($_.tag) -> $($_.exe)" }

$argSets = @(
    @{ n = "nullrhi"; a = "-nullrhi -nosound -unattended -nosplash -log" },
    @{ n = "d3d11warp"; a = "-d3d11 -warp -windowed -ResX=320 -ResY=240 -nosound -unattended -nosplash -log" }
)

$hit = $null
foreach ($t in $targets) {
    foreach ($as in $argSets) {
        $label = "$($t.tag)_$($as.n)"
        Write-Host "=== try $label ==="
        Write-Host "  exe=$($t.exe)"
        Write-Host "  args=$($as.a)"
        Stop-Engine
        Clear-Old
        $dir = Split-Path $t.exe
        try { $p = Start-Process -FilePath $t.exe -ArgumentList $as.a -WorkingDirectory $dir -PassThru }
        catch { Write-Host "  start failed: $_"; continue }
        Write-Host "  spawn pid=$($p.Id)"

        $ready = $null
        for ($i = 1; $i -le 18; $i++) {
            Start-Sleep -Seconds 5
            $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
            $cand = if ($ug -and $t.tag -ne "engine") { $ug } elseif ($t.tag -eq "engine") { Get-Process -Id $p.Id -ErrorAction SilentlyContinue } else { Get-Process -Id $p.Id -ErrorAction SilentlyContinue }
            if ($ug -and $ug.Id -ne $p.Id -and $t.tag -ne "engine") { $cand = $ug }
            $wsmb = if ($cand) { [int]($cand.WorkingSet64 / 1MB) } else { 0 }
            $ttl  = if ($cand) { $cand.MainWindowTitle } else { "<dead>" }
            Write-Host ("  t={0}s pid={1} ws={2}MB title={3}" -f ($i * 5), $(if($cand){$cand.Id}else{"-"}), $wsmb, $ttl)
            if ($i -eq 2) {
                if ($cand) { Dump-WindowText $label $cand.Id }
                Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | ForEach-Object {
                    if ($_.Id -ne $p.Id) { Dump-WindowText ($label + "_child") $_.Id }
                }
            }
            if ($cand -and $wsmb -ge 150) { $ready = $cand; Write-Host "  engine warmed up (ws>=150MB)"; break }
            if (-not $cand) { break }
        }
        if (-not $ready) {
            Show-LogTail $label
            Stop-Engine
            Write-Host "  => $label failed"
            continue
        }

        $injLog = Join-Path $outDir "inject_$label.txt"
        try {
            $inj = Start-Process -FilePath "python" -ArgumentList @(".github/scripts/inject.py") `
                   -WorkingDirectory (Get-Location).Path `
                   -RedirectStandardOutput $injLog -RedirectStandardError (Join-Path $outDir "inject_err_$label.txt") -PassThru -NoNewWindow
            Write-Host "  injector pid=$($inj.Id)"
        } catch { Write-Host "  injector failed: $_"; $inj = $null }

        for ($j = 1; $j -le 36; $j++) {
            Start-Sleep -Seconds 5
            $u = Get-ChildItem $dumpDir -Filter "*.usmap" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($u) { Write-Host ("  => USMAP {0} size={1}" -f $u.FullName, $u.Length); $hit = $u; break }
            $al = Get-Process -Id $ready.Id -ErrorAction SilentlyContinue
            Write-Host ("  wait t={0}s alive={1}" -f ($j * 5), ($al -ne $null))
            if (-not $al) { break }
        }
        if ($inj) { Get-Process -Id $inj.Id -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue }
        if (Test-Path -LiteralPath $injLog) { Write-Host "  --- injector ---"; Get-Content $injLog -Tail 12 | ForEach-Object { Write-Host "    $_" } }
        Show-LogTail $label
        if ($hit) { break }
        Stop-Engine
    }
    if ($hit) { break }
}

Write-Host "=== result ==="
Get-ChildItem $dumpDir -Recurse -File -ErrorAction SilentlyContinue | Select-Object FullName, Length | Format-Table -AutoSize | Out-String | Write-Host
if ($hit) { Copy-Item -LiteralPath $hit.FullName -Destination $outDir -Force; Write-Host "DONE $($hit.FullName)" }
else { Write-Host "FAILED: no usmap" }
