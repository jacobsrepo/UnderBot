param(
    [int]$Port = 8767,
    [string]$RuleName = 'UnderBot Foxglove over Tailscale',
    [string]$RosPrefix = 'D:\Robotics\rviz2-jazzy\.pixi\envs\default'
)

$ErrorActionPreference = 'Stop'
$tailscaleCandidates = @(
    'D:\Tailscale\tailscale.exe',
    (Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe')
)
$tailscaleExe = $tailscaleCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $tailscaleExe) { throw 'Tailscale CLI was not found. Install or start Tailscale first.' }

$tailscaleAddress = @(& $tailscaleExe ip -4 | Where-Object { $_ -match '^100\.' } | Select-Object -First 1)[0]
if (-not $tailscaleAddress) { throw 'This workstation does not currently have a Tailscale IPv4 address.' }

$bridgeProgram = Join-Path $RosPrefix 'Library\lib\foxglove_bridge\foxglove_bridge.exe'
if (-not (Test-Path -LiteralPath $bridgeProgram)) { throw "Foxglove Bridge was not found: $bridgeProgram" }

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $arguments = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'),
        '-Port', $Port, '-RuleName', ('"' + $RuleName + '"'), '-RosPrefix', ('"' + $RosPrefix + '"')
    )
    Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments
    return
}

Remove-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
New-NetFirewallRule `
    -DisplayName $RuleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalAddress $tailscaleAddress `
    -LocalPort $Port `
    -RemoteAddress '100.64.0.0/10' `
    -Program $bridgeProgram | Out-Null

$link = "foxglove://open?ds=foxglove-websocket&ds.url=ws://${tailscaleAddress}:$Port"
Write-Host "Team dashboard firewall rule is ready."
Write-Host $link
