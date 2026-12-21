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

function Show-Adapters {
    Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue |
        Select-Object Name, DriverVersion, AdapterRAM | Format-List | Out-String | Write-Host
}

function Clear-Old {
    Get-ChildItem $dumpDir -Filter "*.usmap" -Recurse -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

function Show-LogTail($tag) {
    $lg = Get-ChildItem $saved -Filter "*.log" -ErrorAction SilentlyContinue |
          Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $lg) { Write-Host "[$tag] no log under $saved"; return }
    Write-Host "[$tag] log=$($lg.Name) size=$($lg.Length)"
    Select-String -LiteralPath $lg.FullName -Pattern "D3D11|D3D12|Vulkan|NullRHI|Null RHI|Adapter|Fatal|Error|Exit|Crash|GIs" -ErrorAction SilentlyContinue |
        Select-Object -Last 25 | ForEach-Object { Write-Host "  $($_.Line)" }
}

function Stop-Engine {
    Get-Process -Name UnrealGame -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-Process -Name MyProject -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}

Write-Host "=== 0. environment ==="
Show-Adapters
foreach ($p in @($uni, $launcher, $dll)) {
    $ok = Test-Path -LiteralPath $p
    Write-Host ("  exists={0} size={1} path={2}" -f $ok, $(if($ok){(Get-Item -LiteralPath $p).Length}else{0}), $p)
}

$cands = @(
    @{ n = "launcher_nullrhi";        exe = $launcher; a = "-nullrhi -nosound -unattended -nosplash -log" },
    @{ n = "engine_nullrhi";          exe = $uni;      a = "-nullrhi -nosound -unattended -nosplash -log" },
    @{ n = "launcher_nullrhi_min";    exe = $launcher; a = "-nullrhi -nosound -unattended" },
    @{ n = "launcher_nullrhi_window"; exe = $launcher; a = "-nullrhi -windowed -ResX=320 -ResY=240 -nosound -unattended -nosplash -log" }
)

$hit = $null
foreach ($c in $cands) {
    if (-not (Test-Path -LiteralPath $c.exe)) { Write-Host "skip $($c.n): exe missing"; continue }
    Write-Host "=== try $($c.n) ==="
    Write-Host "  exe=$($c.exe)"
    Write-Host "  args=$($c.a)"
    Stop-Engine
    Clear-Old
    $cwd = Split-Path $c.exe
    try {
        $p = Start-Process -FilePath $c.exe -ArgumentList $c.a -WorkingDirectory $cwd -PassThru
    } catch {
        Write-Host "  start failed: $_"
        continue
    }
    Write-Host "  spawn pid=$($p.Id)"

    $ready = $null
    for ($i = 1; $i -le 24; $i++) {
        Start-Sleep -Seconds 5
        $ug = Get-Process -Name UnrealGame -ErrorAction SilentlyContinue |
              Sort-Object WorkingSet64 -Descending | Select-Object -First 1
        $cand = if ($ug) { $ug } else { Get-Process -Id $p.Id -ErrorAction SilentlyContinue }
        $wsmb = if ($cand) { [int]($cand.WorkingSet64 / 1MB) } else { 0 }
        $ttl  = if ($cand) { $cand.MainWindowTitle } else { "<dead>" }
        $wsid = if ($cand) { $cand.Id } else { "-" }
        Write-Host ("  t={0}s pid={1} ws={2}MB title={3}" -f ($i * 5), $wsid, $wsmb, $ttl)
        if ($cand -and $wsmb -ge 60) { $ready = $cand; break }
    }
    if (-not $ready) {
        Show-LogTail $c.n
        Stop-Engine
        Write-Host "  => $($c.n): engine never warmed up"
        Start-Sleep -Seconds 3
        continue
    }

    Write-Host ("  injecting pid={0} ws={1}MB" -f $ready.Id, [int]($ready.WorkingSet64 / 1MB))
    $injLog = Join-Path $outDir "inject_$($c.n).txt"
    $injErr = Join-Path $outDir "inject_err_$($c.n).txt"
    try {
        $inj = Start-Process -FilePath "python" -ArgumentList @(".github/scripts/inject.py") `
               -WorkingDirectory (Get-Location).Path `
               -RedirectStandardOutput $injLog -RedirectStandardError $injErr -PassThru -NoNewWindow
        Write-Host "  injector pid=$($inj.Id)"
    } catch {
        Write-Host "  injector start failed: $_"
        $inj = $null
    }

    for ($j = 1; $j -le 30; $j++) {
        Start-Sleep -Seconds 5
        $u = Get-ChildItem $dumpDir -Filter "*.usmap" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($u) {
            Write-Host ("  => USMAP PRODUCED {0} size={1}" -f $u.FullName, $u.Length)
            $hit = $u
            break
        }
        $al = Get-Process -Id $ready.Id -ErrorAction SilentlyContinue
        Write-Host ("  wait t={0}s engineAlive={1} usmap=no" -f ($j * 5), ($al -ne $null))
        if (-not $al) { break }
    }

    if ($inj) { Get-Process -Id $inj.Id -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $injLog) {
        Write-Host "  --- injector log ---"
        Get-Content -LiteralPath $injLog -Tail 15 | ForEach-Object { Write-Host "    $_" }
    }
    Show-LogTail $c.n
    if ($hit) { break }
    Stop-Engine
    Start-Sleep -Seconds 3
}

Write-Host "=== result ==="
Get-ChildItem $dumpDir -Recurse -File -ErrorAction SilentlyContinue |
    Select-Object FullName, Length | Format-Table -AutoSize | Out-String | Write-Host
if ($hit) {
    Copy-Item -LiteralPath $hit.FullName -Destination $outDir -Force
    Write-Host "DONE usmap=$($hit.FullName)"
} else {
    Write-Host "FAILED: no usmap produced by any nullrhi variant"
}
Get-ChildItem $outDir -File -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize | Out-String | Write-Host
