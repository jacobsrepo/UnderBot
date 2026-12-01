# Start the complete local dashboard; microphone capture remains operator-controlled.
param(
    [string]$RosPrefix = 'D:\Robotics\rviz2-jazzy\.pixi\envs\default',
    [string]$FoxglovePath = 'D:\Foxglove\Foxglove.exe',
    [string]$BridgeAddress = '',
    [string]$ListenAddress = '127.0.0.1',
    [string]$AiUrl = 'http://100.91.10.61:1234/v1',
    [string]$AiModel = 'qwen/qwen3.5-9b',
    [string]$WhisperUrl = 'http://100.91.10.61:8081/inference',
    [string]$KokoroUrl = 'http://100.91.10.61:8082/tts',
    [int]$Port = 8767,
    [switch]$NoOpen
)
$ErrorActionPreference = 'Stop'
$stationRoot = $PSScriptRoot
$perceptionRoot = Join-Path (Split-Path $stationRoot -Parent) 'perception'
$perceptionPrefix = Join-Path $perceptionRoot '.pixi\envs\default'
$perceptionPython = Join-Path $perceptionPrefix 'python.exe'
$stationPython = Join-Path $stationRoot '.pixi\envs\default\python.exe'
$edgeConfig = Join-Path $perceptionRoot '.private\edge-test.json'
$pgData = Join-Path $perceptionRoot '.private\pgdata'
$pgCtl = 'C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe'
$tailscaleExe = 'D:\Tailscale\tailscale.exe'
if (-not $BridgeAddress) {
    if (Test-Path -LiteralPath $tailscaleExe) {
        $BridgeAddress = @(& $tailscaleExe ip -4 2>$null | Where-Object { $_ -match '^100\.' } | Select-Object -First 1)[0]
    }
    if (-not $BridgeAddress) { $BridgeAddress = '127.0.0.1' }
}
foreach ($required in @($perceptionPython, $pgCtl)) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Existing live setup missing: $required" }
}
if (-not (Test-Path -LiteralPath $stationPython)) { throw "Station voice proxy environment missing: $stationPython" }
# The ignored database configs contain an absolute pgpass path. Re-running the
# idempotent bootstrap keeps that path valid when this D-drive checkout moves.
Push-Location $perceptionRoot
try {
    & $perceptionPython -m memory.bootstrap_windows
    if ($LASTEXITCODE -ne 0) { throw 'Recognition database bootstrap failed.' }
} finally {
    Pop-Location
}
foreach ($required in @($edgeConfig, (Join-Path $pgData 'PG_VERSION'))) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Existing live setup missing: $required" }
}
$env:ROS_LOG_DIR = Join-Path $env:TEMP 'underbot-fleet-ros-logs'
$env:RMW_IMPLEMENTATION = 'rmw_cyclonedds_cpp'
$env:CYCLONEDDS_URI = '<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="127.0.0.1"/></Interfaces><AllowMulticast>false</AllowMulticast></General></Domain></CycloneDDS>'
$env:PATH = "$perceptionPrefix\Library\bin;$perceptionPrefix\Library\lib;$perceptionPrefix;$env:PATH"
$env:AMENT_PREFIX_PATH = "$perceptionPrefix\Library"
$running = @(Get-CimInstance Win32_Process -Filter "name='python.exe'")
function Start-PerceptionService($script, $arguments, $logName) {
    $scriptPath = Join-Path $perceptionRoot $script
    $existing = @($running | Where-Object { $_.CommandLine -like "*$scriptPath*" })
    if ($existing.Count) {
        if ($script -in @('start.py', 'pi_comms.py') -and ($existing | Where-Object { $_.CommandLine -notmatch '--domain\s+75\b' })) {
            throw "$script is already running on another ROS domain. Stop that pipeline before starting fleet live."
        }
        return
    }
    Start-Process -WindowStyle Hidden $perceptionPython -ArgumentList (@('-u', ('"'+$scriptPath+'"')) + $arguments) -WorkingDirectory $perceptionRoot -RedirectStandardOutput "$perceptionRoot\$logName.log" -RedirectStandardError "$perceptionRoot\$logName-errors.log"
}
Start-PerceptionService 'memory\base_link.py' @() 'fleet-link'
Start-PerceptionService 'start.py' @('--domain','75','--tracking','--memory-config',('"'+$edgeConfig+'"')) 'fleet-live'
Start-PerceptionService 'pi_comms.py' @('--domain','75') 'fleet-comms'
$voiceProxyScript = Join-Path $stationRoot 'voice_proxy.py'
$voiceProxy = @(Get-CimInstance Win32_Process -Filter "name='python.exe'" | Where-Object { $_.CommandLine -like "*$voiceProxyScript*" })
if (-not $voiceProxy.Count) {
    Start-Process -WindowStyle Hidden $stationPython -ArgumentList @('-u', ('"'+$voiceProxyScript+'"'), '--whisper-url', $WhisperUrl, '--kokoro-url', $KokoroUrl) -WorkingDirectory $stationRoot -RedirectStandardOutput "$stationRoot\voice-proxy.log" -RedirectStandardError "$stationRoot\voice-proxy-errors.log"
}
if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
    Start-Process -WindowStyle Hidden powershell.exe -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+$stationRoot+'\open-fleet.ps1"'),'-RosPrefix',('"'+$RosPrefix+'"'),'-Address',$ListenAddress,'-Port',$Port,'-AiUrl',$AiUrl,'-AiModel',$AiModel) -WorkingDirectory $stationRoot -RedirectStandardOutput "$stationRoot\fleet.log" -RedirectStandardError "$stationRoot\fleet-errors.log"
}
$deadline = (Get-Date).AddSeconds(30)
while (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
    if ((Get-Date) -gt $deadline) { throw 'Fleet bridge did not start; inspect robot_station/fleet-errors.log.' }
    Start-Sleep -Milliseconds 500
}
if (-not $NoOpen) {
    Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
    Start-Process $FoxglovePath -ArgumentList "foxglove://open?ds=foxglove-websocket&ds.url=ws://127.0.0.1:$Port"
}
Write-Host "Fleet + live camera/recognition listening on ws://${ListenAddress}:$Port (ROS domain 75)."
Write-Host "Local Foxglove link: ws://127.0.0.1:$Port"
if ($BridgeAddress -like '100.*' -and ($ListenAddress -eq '0.0.0.0' -or $ListenAddress -eq $BridgeAddress)) {
    Write-Host "Authenticated tailnet link: foxglove://open?ds=foxglove-websocket&ds.url=ws://${BridgeAddress}:$Port"
}
Write-Host "Foxglove chat uses LM Studio at $AiUrl with model $AiModel."
Write-Host "Foxglove voice uses Whisper at $WhisperUrl and Kokoro at $KokoroUrl."
Write-Host 'The desktop AI services must be online in Tailscale. Microphone capture remains operator-controlled.'
