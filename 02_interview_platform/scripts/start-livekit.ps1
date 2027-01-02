param([switch]$Install, [switch]$Background)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$toolDirectory = Join-Path $project '.tools/livekit'
$executable = Join-Path $toolDirectory 'livekit-server.exe'
$version = '1.13.11'
if (-not (Test-Path -LiteralPath $executable)) {
    if (-not $Install) { throw 'Run scripts/start-livekit.ps1 -Install to download the pinned official Windows server.' }
    New-Item -ItemType Directory -Force $toolDirectory | Out-Null
    $archive = Join-Path $toolDirectory 'livekit.zip'
    Invoke-WebRequest "https://github.com/livekit/livekit/releases/download/v$version/livekit_${version}_windows_amd64.zip" -OutFile $archive
    Expand-Archive -LiteralPath $archive -DestinationPath $toolDirectory -Force
}
# Development mode uses the documented devkey/secret pair and loopback binding.
# This launcher is for local synthetic testing, not an Internet deployment.
if ($Background) {
    $process = Start-Process -FilePath $executable -ArgumentList @('--dev','--bind','127.0.0.1') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $toolDirectory 'server.stdout.log') -RedirectStandardError (Join-Path $toolDirectory 'server.stderr.log')
    Write-Output "LiveKit local process ID: $($process.Id)"
} else {
    & $executable --dev --bind 127.0.0.1
}
