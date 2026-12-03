
$ErrorActionPreference = 'Stop'

$port = if ($env:BRIDGE_PORT) { [int]$env:BRIDGE_PORT } else { 18776 }
$sshTarget = if ($env:BRIDGE_SSH_TARGET) { $env:BRIDGE_SSH_TARGET } else { 'my-vps-ssh-alias' }
$forward = "127.0.0.1:${port}:127.0.0.1:${port}"
$bridgeScript = Join-Path $PSScriptRoot 'local_pc_bridge.py'
$python = if ($env:PYTHONW_PATH) { $env:PYTHONW_PATH } else { (Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
if (-not $python) { throw "pythonw.exe not found in PATH; set PYTHONW_PATH." }
$ssh = Join-Path $env:ProgramFiles 'OpenSSH\ssh.exe'
if (-not (Test-Path $ssh)) { $ssh = (Get-Command ssh.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
$mutex = [System.Threading.Mutex]::new($false, 'Local\FeishuMuseBridge18776')
$ownsMutex = $false

try {
    try {
        $ownsMutex = $mutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $ownsMutex = $true
    }

    if (-not $ownsMutex) {
        return
    }

    $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -eq 0) {
        $bridge = Start-Process -FilePath $python -ArgumentList ('"{0}"' -f $bridgeScript) -WindowStyle Hidden -PassThru
        $wait = [System.Diagnostics.Stopwatch]::StartNew()
        while ($wait.ElapsedMilliseconds -lt 7000) {
            Start-Sleep -Milliseconds 250
            $bridge.Refresh()
            if ($bridge.HasExited) {
                throw "Windows file bridge exited with code $($bridge.ExitCode)."
            }
            $ports = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
            if ($ports | Where-Object { $_.Port -eq $port }) {
                break
            }
        }
        $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    }

    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') {
        throw "Expected the Windows file bridge on loopback port $port."
    }

    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listeners[0].OwningProcess)"
    if ($owner.Name -ne 'pythonw.exe' -or -not $owner.CommandLine -or
        $owner.CommandLine.IndexOf($bridgeScript, [System.StringComparison]::OrdinalIgnoreCase) -lt 0) {
        throw "Port $port is held by an unexpected process."
    }

    $existingTunnel = Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" |
        Where-Object {
            $_.CommandLine -match '(?:^|\s)-R\s+(?:127\.0\.0\.1:)?\d+:127\.0\.0\.1:\d+(?=\s|$)' -and
            $_.CommandLine -match [regex]::Escape($sshTarget)
        } | Select-Object -First 1
    if ($existingTunnel) {
        return
    }

    $sshLog = Join-Path $PSScriptRoot 'local-bridge-ssh.log'
    $log = Get-Item -LiteralPath $sshLog -ErrorAction SilentlyContinue
    if ($log -and $log.Length -ge 65536) {
        Move-Item -LiteralPath $sshLog -Destination "$sshLog.previous" -Force
    }

    $sshArgs = @(
        '-nNT', '-E', ('"{0}"' -f $sshLog), '-o', 'LogLevel=ERROR',
        '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ExitOnForwardFailure=yes', '-o', 'ConnectTimeout=8',
        '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
        '-R', $forward, $sshTarget
    )
    $tunnel = Start-Process -FilePath $ssh -ArgumentList $sshArgs -WindowStyle Hidden -PassThru
    if ($tunnel.WaitForExit(1500)) {
        throw "Reverse SSH tunnel exited with code $($tunnel.ExitCode)."
    }
} finally {
    if ($ownsMutex) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
}
