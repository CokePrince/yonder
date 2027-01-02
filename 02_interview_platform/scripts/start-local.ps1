param(
    [ValidateSet('api', 'web', 'admin-web', 'ops-web', 'livekit')][string]$Service = 'api',
    [switch]$RealModel,
    [switch]$Voice
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
switch ($Service) {
    'api' {
        $python = Join-Path $root '.venv/Scripts/python.exe'
        if (!(Test-Path $python)) { throw 'Prepare .venv and install dependencies as described in README.md.' }
        $shared = Join-Path (Split-Path $root -Parent) 'shared'
        if (Test-Path (Join-Path $shared 'api-keys.env')) { . (Join-Path $shared 'load-api-keys.ps1') }
        $env:INTERVIEW_POLICY = 'local_policy'
        $env:LLM_PROVIDER = if ($RealModel) { 'deepseek' } else { 'mock' }
        $env:VOICE_ENABLED = if ($Voice) { 'true' } else { 'false' }
        Write-Host 'API: http://127.0.0.1:8000/ (Ctrl+C to stop)'
        & (Join-Path $PSScriptRoot 'start-api.ps1')
    }
    'web' {
        $vite = Join-Path $root 'node_modules/vite/bin/vite.js'
        if (!(Get-Command node -ErrorAction SilentlyContinue) -or !(Test-Path $vite)) { throw 'Install Node.js and run npm install in 02_interview_platform.' }
        Set-Location -LiteralPath (Join-Path $root 'frontend')
        Write-Host 'Participant UI: http://127.0.0.1:5173/start (Ctrl+C to stop)'
        & node $vite --host 127.0.0.1 --port 5173 --strictPort
        exit $LASTEXITCODE
    }
    'admin-web' {
        $vite = Join-Path $root 'node_modules/vite/bin/vite.js'
        if (!(Get-Command node -ErrorAction SilentlyContinue) -or !(Test-Path $vite)) { throw 'Install Node.js and run npm install in 02_interview_platform.' }
        Set-Location -LiteralPath (Join-Path $root 'admin-frontend')
        Write-Host 'Admin UI: http://127.0.0.1:5186/ (Ctrl+C to stop)'
        & node $vite --mode platform --host 127.0.0.1 --port 5186 --strictPort
        exit $LASTEXITCODE
    }
    'ops-web' {
        $vite = Join-Path $root 'node_modules/vite/bin/vite.js'
        if (!(Get-Command node -ErrorAction SilentlyContinue) -or !(Test-Path $vite)) { throw 'Install Node.js and run npm install in 02_interview_platform.' }
        Set-Location -LiteralPath (Join-Path $root 'ops-frontend')
        Write-Host 'Ops UI: http://127.0.0.1:5188/ (Ctrl+C to stop)'
        & node $vite --host 127.0.0.1 --port 5188 --strictPort
        exit $LASTEXITCODE
    }
    'livekit' { & (Join-Path $PSScriptRoot 'start-livekit.ps1') }
}
