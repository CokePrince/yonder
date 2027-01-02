param([int]$Port = 8000, [switch]$PrepareOnly)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $projectRoot
$envFile = Join-Path $projectRoot '.env'
if (-not (Test-Path -LiteralPath $envFile)) {
    # Create the one local configuration file without overwriting existing values.
    $initialConfig = @'
# Local development only. Never commit this file.
RESEARCHER_TOKEN=
SESSION_SECRET=
DATA_DIR=./data
LLM_PROVIDER=mock
INTERVIEW_POLICY=legacy
# For INTERVIEW_POLICY=local_policy install requirements-local-policy.txt.
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-flash
VOICE_WORKER_TOKEN=
# LiveKit --dev credentials; replace for production deployment.
LIVEKIT_URL=ws://127.0.0.1:7880
LIVEKIT_API_KEY=devkey
LIVEKIT_API_SECRET=secret
# Alibaba Cloud Model Studio, Beijing workspace.
DASHSCOPE_API_KEY=
DASHSCOPE_WORKSPACE_ID=
DASHSCOPE_ASR_MODEL=fun-asr-realtime-2026-02-28
DASHSCOPE_TTS_MODEL=cosyvoice-v3.5-flash
DASHSCOPE_TTS_VOICE=
DASHSCOPE_VOCABULARY_ID=
POSTGRES_DB=interview
POSTGRES_USER=interview
POSTGRES_PASSWORD=
'@
    [IO.File]::WriteAllText($envFile, $initialConfig + "`n", (New-Object Text.UTF8Encoding $false))
}
$template = [IO.File]::ReadAllText($envFile)
$changed = $false
foreach ($name in @('RESEARCHER_TOKEN', 'SESSION_SECRET', 'POSTGRES_PASSWORD')) {
    $pattern = '(?m)^' + [regex]::Escape($name) + '=([^\r\n]*)'
    $entry = [regex]::Match($template, $pattern)
    $processValue = [Environment]::GetEnvironmentVariable($name, 'Process')
    $entryValue = $entry.Groups[1].Value.Trim().Trim([char[]]@(34, 39))
    if ((-not $entry.Success -or -not $entryValue) -and -not $processValue) {
        $bytes = New-Object byte[] 32
        $random = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $random.GetBytes($bytes) } finally { $random.Dispose() }
        $value = ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
        if ($entry.Success) {
            $template = [regex]::Replace($template, $pattern, "$name=$value")
        } else {
            $template += "`n$name=$value`n"
        }
        $changed = $true
    }
}
if ($changed) {
    [IO.File]::WriteAllText($envFile, $template, (New-Object Text.UTF8Encoding $false))
    Write-Host 'Initialized missing local secrets in .env. Do not share this file.'
}
if ($PrepareOnly) { return }
$python = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements.txt first. See README.md.' }
& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $Port --workers 1 --env-file $envFile
exit $LASTEXITCODE
