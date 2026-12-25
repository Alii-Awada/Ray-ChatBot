<#
.SYNOPSIS
    Run the chatbot platform on this Windows PC.

.DESCRIPTION
    One script for the local setup. It checks Docker Desktop and Ollama, creates .env
    (with a random SESSION_SECRET and a chat model sized for this PC), pulls the models,
    starts every service, indexes the demo website and opens it in your browser.

    Commands:
      start     Start everything (default). Safe to run again; it only does what is missing.
      stop      Stop the containers. Data and models are kept.
      status    Show containers, Ollama and API health.
      logs      Follow logs, e.g.:  .\chatbot.ps1 logs chat-api
      reindex   Re-crawl and re-index the demo site (after editing pages or the manifest).
      test      Run lint + the full Python test suite (incl. tenant isolation) in Docker.
      dev       Hot-reload mode: Postgres + demo site in Docker, API and ingestion run
                natively with uv, so Python edits apply without rebuilding images.
      native    No Docker at all: uses Postgres 16 + pgvector, Ollama, uv and Node installed
                on this PC. Prepares the database, builds the widget, serves the demo site,
                indexes it and runs the API in this window (Ctrl+C stops everything).
      reset     Stop and DELETE the database (and container-mode models). Asks first.
      help      Show this help.

.PARAMETER Model
    Chat model to use, e.g. qwen3:4b-q4_K_M or qwen3:8b. Saved to .env.

.PARAMETER ContainerOllama
    Run Ollama inside Docker instead of using the Ollama installed on this PC.

.PARAMETER NoBrowser
    Do not open the browser after start.

.PARAMETER Force
    reset: do not ask for confirmation.

.EXAMPLE
    .\chatbot.ps1 start
.EXAMPLE
    .\chatbot.ps1 start -Model qwen3:4b-q4_K_M
.EXAMPLE
    .\chatbot.ps1 logs chat-api
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'status', 'logs', 'reindex', 'test', 'dev', 'native', 'reset', 'help')]
    [string]$Command = 'start',

    [string]$Model,
    [switch]$ContainerOllama,
    [switch]$NoBrowser,
    [switch]$Force,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

# Native tools (docker, ollama, uv) write progress to stderr. Windows PowerShell 5.1 turns
# that into errors under 'Stop', so exit codes are checked explicitly instead.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'   # makes Invoke-WebRequest much faster on 5.1
Set-Location -LiteralPath $PSScriptRoot

$Root = $PSScriptRoot
$EnvFile = Join-Path $Root '.env'
$EnvExample = Join-Path $Root '.env.example'
$SiteUrl = 'http://localhost:8080'
$ApiUrl = 'http://localhost:8000'
$HostOllamaUrl = 'http://localhost:11434'
$DevComposeArgs = @('-f', 'docker-compose.yml', '-f', 'docker-compose.dev.yml')
$NativeDir = Join-Path $Root '.native'
$NativePidFile = Join-Path $NativeDir 'pids.txt'

# ------------------------------------------------------------------------------- output
function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "    $Text" -ForegroundColor Green }
function Write-Note([string]$Text) { Write-Host "    $Text" -ForegroundColor Yellow }
function Stop-WithError([string]$Text) {
    Write-Host ''
    Write-Host "ERROR: $Text" -ForegroundColor Red
    exit 1
}

# ------------------------------------------------------------------------------- helpers
function Invoke-Checked {
    # Runs a native command and stops the script if it fails.
    param([string]$Exe, [string[]]$Arguments, [string]$What)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { Stop-WithError "$What failed (exit code $LASTEXITCODE)." }
}

function Invoke-Compose {
    param([string[]]$Arguments, [string]$What = 'docker compose', [switch]$Dev)
    $all = @('compose')
    if ($Dev) { $all += $DevComposeArgs }
    Invoke-Checked 'docker' ($all + $Arguments) $What
}

function Test-Url([string]$Url, [int]$TimeoutSec = 3) {
    try {
        $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300)
    } catch {
        return $false
    }
}

function New-Secret([int]$Bytes = 48) {
    $buf = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buf) } finally { $rng.Dispose() }
    # URL-safe base64 without padding: 48 bytes -> 64 characters.
    return [Convert]::ToBase64String($buf).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

# --------------------------------------------------------------------------- .env file
function Read-EnvFile {
    $values = @{}
    if (-not (Test-Path -LiteralPath $EnvFile)) { return $values }
    foreach ($line in [System.IO.File]::ReadAllLines($EnvFile)) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
            $values[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
        }
    }
    return $values
}

function Write-TextNoBom([string]$Path, [string[]]$Lines) {
    # Docker Compose and pydantic read .env as UTF-8; avoid the BOM 5.1 adds by default.
    $text = ($Lines -join "`r`n") + "`r`n"
    [System.IO.File]::WriteAllText($Path, $text, (New-Object System.Text.UTF8Encoding $false))
}

function Set-EnvValue([string]$Key, [string]$Value) {
    # Replaces an active KEY=... line, or appends one. Commented lines are left alone.
    $lines = New-Object System.Collections.Generic.List[string]
    if (Test-Path -LiteralPath $EnvFile) {
        foreach ($l in [System.IO.File]::ReadAllLines($EnvFile)) { $lines.Add($l) }
    }
    $pattern = '^\s*' + [regex]::Escape($Key) + '\s*='
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match $pattern) { $lines[$i] = "$Key=$Value"; $found = $true }
    }
    if (-not $found) { $lines.Add("$Key=$Value") }
    Write-TextNoBom $EnvFile $lines.ToArray()
}

function Get-SuggestedChatModel {
    # qwen3:8b needs ~6 GB of GPU memory to be pleasant; on CPU or small GPUs qwen3:4b-q4_K_M
    # answers several times faster with acceptable quality for site Q&A.
    # qwen3:4b-q4_K_M is the original hybrid Qwen3-4B, which honours think=false. Not plain
    # qwen3:4b: that tag is the Thinking-2507 model, which ignores think=false and writes its
    # reasoning (including the system prompt's rules) into the visible answer. Not
    # qwen3:4b-instruct either: it rarely calls tools. On a 6 GB GPU the chat model must stay
    # around 3 GB so bge-m3 fits beside it; otherwise Ollama swaps them on every question.
    $vramMb = 0
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $out = & nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>$null
        foreach ($l in @($out)) {
            $v = 0
            if ([int]::TryParse(("$l").Trim(), [ref]$v) -and $v -gt $vramMb) { $vramMb = $v }
        }
    }
    $ramGb = 0
    try {
        $ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).TotalPhysicalMemory / 1GB)
    } catch { }
    if ($vramMb -ge 7500) {
        Write-Ok "NVIDIA GPU with $([math]::Round($vramMb / 1024)) GB found: using qwen3:8b."
        return 'qwen3:8b'
    }
    if ($vramMb -gt 0) {
        # qwen3:8b (~5.5 GB loaded) + bge-m3 (~1.2 GB) would spill onto the CPU.
        Write-Ok ("NVIDIA GPU with $([math]::Round($vramMb / 1024)) GB found: using qwen3:4b-q4_K_M, " +
            'which fits on the GPU next to the embedding model.')
        return 'qwen3:4b-q4_K_M'
    }
    Write-Note 'No NVIDIA GPU found: using the faster qwen3:4b-q4_K_M.'
    Write-Note 'Change it any time with:  .\chatbot.ps1 start -Model qwen3:8b'
    if ($ramGb -gt 0 -and $ramGb -lt 12) {
        Write-Note 'This PC has under 12 GB of RAM; the models plus Docker may be tight.'
    }
    return 'qwen3:4b-q4_K_M'
}

function Initialize-EnvFile {
    param([bool]$UseContainerOllama)
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        Write-Step 'Creating .env'
        if (-not (Test-Path -LiteralPath $EnvExample)) { Stop-WithError '.env.example is missing.' }
        Write-TextNoBom $EnvFile ([System.IO.File]::ReadAllLines($EnvExample))
        if (-not $Model) { Set-EnvValue 'OLLAMA_CHAT_MODEL' (Get-SuggestedChatModel) }
        if ($UseContainerOllama) {
            Set-EnvValue 'COMPOSE_PROFILES' 'ollama'
            Set-EnvValue 'OLLAMA_BASE_URL' 'http://ollama:11434'
            Write-Ok 'Ollama will run inside Docker.'
        }
    }
    $envValues = Read-EnvFile
    if (-not $envValues['SESSION_SECRET'] -or $envValues['SESSION_SECRET'].Length -lt 48) {
        Set-EnvValue 'SESSION_SECRET' (New-Secret)
        Write-Ok 'Generated a random SESSION_SECRET.'
    }
    if ($Model) {
        Set-EnvValue 'OLLAMA_CHAT_MODEL' $Model
        Write-Ok "Chat model set to $Model."
    }
    if ($ContainerOllama -and (Read-EnvFile)['COMPOSE_PROFILES'] -ne 'ollama') {
        Set-EnvValue 'COMPOSE_PROFILES' 'ollama'
        Set-EnvValue 'OLLAMA_BASE_URL' 'http://ollama:11434'
        Write-Ok 'Switched to Ollama inside Docker.'
    }
    if (Test-ContainerOllamaMode (Read-EnvFile)) { Set-ContainerGpu }
    return Read-EnvFile
}

function Test-ContainerOllamaMode($EnvValues) {
    return (("" + $EnvValues['COMPOSE_PROFILES']) -split ',' | ForEach-Object { $_.Trim() }) -contains 'ollama'
}

function Test-NvidiaGpu {
    if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { return $false }
    & nvidia-smi -L *> $null
    return ($LASTEXITCODE -eq 0)
}

function Set-ContainerGpu {
    # Ollama inside Docker only sees the GPU through docker-compose.gpu.yml. COMPOSE_FILE in
    # .env makes every docker compose command (start, stop, logs...) include it.
    if (Test-NvidiaGpu) {
        if ((Read-EnvFile)['COMPOSE_FILE'] -ne 'docker-compose.yml;docker-compose.gpu.yml') {
            Set-EnvValue 'COMPOSE_FILE' 'docker-compose.yml;docker-compose.gpu.yml'
        }
        Write-Ok 'NVIDIA GPU found: Ollama in Docker will use it.'
    } else {
        Write-Note 'No NVIDIA GPU found: Ollama in Docker runs on the CPU (slower).'
    }
}

# ------------------------------------------------------------------------------ Docker
function Assert-Docker {
    Write-Step 'Checking Docker'
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Stop-WithError ("Docker is not installed. Install Docker Desktop from " +
            "https://www.docker.com/products/docker-desktop/ , start it once, then run this again.")
    }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        # Machine-wide install, or the per-user install newer Docker Desktop versions offer.
        $desktop = @(
            (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if ($desktop) {
            Write-Note 'Docker Desktop is not running; starting it (this can take a minute)...'
            Start-Process -FilePath $desktop | Out-Null
        } else {
            Write-Note 'Docker is installed but not running. Start Docker Desktop.'
        }
        $deadline = (Get-Date).AddSeconds(180)
        do {
            Start-Sleep -Seconds 3
            & docker info *> $null
        } while ($LASTEXITCODE -ne 0 -and (Get-Date) -lt $deadline)
        if ($LASTEXITCODE -ne 0) { Stop-WithError 'Docker did not become ready. Open Docker Desktop and retry.' }
    }
    $ver = ("" + (& docker compose version --short 2>$null)).Trim().TrimStart('v')
    if (-not $ver) { Stop-WithError 'Docker Compose v2 is missing. Update Docker Desktop.' }
    $parts = $ver.Split('.')
    $major = [int]$parts[0]
    $minor = 0
    if ($parts.Count -gt 1) { [void][int]::TryParse(($parts[1] -replace '[^0-9].*$', ''), [ref]$minor) }
    if ($major -lt 2 -or ($major -eq 2 -and $minor -lt 20)) {
        Stop-WithError "Docker Compose $ver is too old (need 2.20+). Update Docker Desktop."
    }
    Write-Ok "Docker is running (Compose $ver)."
}

function Test-PortsFree([int[]]$Ports, [switch]$Native) {
    if (-not (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) { return }
    foreach ($p in $Ports) {
        $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
        foreach ($c in @($conns)) {
            if (-not $c) { continue }
            $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
            $name = if ($proc) { $proc.ProcessName } else { "PID $($c.OwningProcess)" }
            if ($Native) {
                # Native mode needs the ports itself, even if our containers hold them.
                Stop-WithError ("Port $p is already used by '$name'. If that is this project " +
                    "running in Docker, run  .\chatbot.ps1 stop  first; otherwise close it.")
            }
            # Our own containers are published by Docker Desktop's processes.
            if ($name -match 'docker|wslrelay|vpnkit|wsl') { continue }
            Stop-WithError ("Port $p is already used by '$name'. Close that program (or " +
                "change the port in docker-compose.yml) and run again.")
        }
    }
}

# ------------------------------------------------------------------------------ Ollama
function Assert-HostOllama {
    Write-Step "Checking Ollama on this PC ($HostOllamaUrl)"
    if (Test-Url "$HostOllamaUrl/api/version") { Write-Ok 'Ollama is running.'; return }
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Write-Note 'Ollama is installed but not running; starting it...'
        Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
        $deadline = (Get-Date).AddSeconds(45)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 2
            if (Test-Url "$HostOllamaUrl/api/version") { Write-Ok 'Ollama is running.'; return }
        }
        Stop-WithError 'Ollama did not start. Open the Ollama app from the Start menu and retry.'
    }
    Stop-WithError ("Ollama is not installed. Install it from https://ollama.com/download " +
        "and run this again, or run Ollama inside Docker:  .\chatbot.ps1 start -ContainerOllama")
}

function Get-OllamaModelName([string]$Name) {
    if ($Name -notmatch ':') { return "${Name}:latest" }
    return $Name
}

function Install-HostModels($EnvValues) {
    # Pull through the native CLI: it shows a progress bar, unlike the in-Docker pull.
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        Write-Note 'ollama CLI not on PATH; the models will be pulled by Docker instead.'
        return
    }
    $installed = @()
    try {
        $tags = Invoke-RestMethod -Uri "$HostOllamaUrl/api/tags" -TimeoutSec 10 -ErrorAction Stop
        $installed = @($tags.models | ForEach-Object { Get-OllamaModelName $_.name })
    } catch { }
    $wanted = @($EnvValues['OLLAMA_CHAT_MODEL'], $EnvValues['OLLAMA_EMBED_MODEL'])
    $fallback = $EnvValues['OLLAMA_FALLBACK_MODEL']
    if ($fallback -and $fallback -ne 'none') { $wanted += $fallback }
    foreach ($m in $wanted) {
        if (-not $m) { continue }
        if ($installed -contains (Get-OllamaModelName $m)) { Write-Ok "Model $m is present."; continue }
        Write-Step "Downloading model $m (first time only)"
        Invoke-Checked 'ollama' @('pull', $m) "ollama pull $m"
    }
}

function Initialize-ChatModel([string]$ModelName, [string]$EmbedModel) {
    # Loads both models now, so the first question doesn't wait for them (a cold embedding
    # model can exceed the 10 s search timeout) and the GPU report below is meaningful.
    # An empty /api/generate request only loads the model.
    if (-not $ModelName) { return }
    if (-not $EmbedModel) { $EmbedModel = 'bge-m3' }
    Write-Step "Loading $ModelName and $EmbedModel into memory"
    try {
        $body = @{ model = $EmbedModel; input = 'warm up'; keep_alive = '30m' } | ConvertTo-Json
        Invoke-RestMethod -Method Post -Uri "$HostOllamaUrl/api/embed" -Body $body `
            -ContentType 'application/json' -TimeoutSec 300 -ErrorAction Stop | Out-Null
        $body = @{ model = $ModelName; keep_alive = '30m' } | ConvertTo-Json
        Invoke-RestMethod -Method Post -Uri "$HostOllamaUrl/api/generate" -Body $body `
            -ContentType 'application/json' -TimeoutSec 300 -ErrorAction Stop | Out-Null
        Write-Ok 'Loaded.'
    } catch {
        Write-Note "Could not preload the models: $($_.Exception.Message)"
    }
}

function Show-OllamaGpu($EnvValues) {
    # How much of each loaded model sits in GPU memory (Ollama's /api/ps: size vs size_vram).
    if (Test-ContainerOllamaMode $EnvValues) {
        & docker compose exec -T ollama ollama ps
        return
    }
    try {
        $ps = Invoke-RestMethod -Uri "$HostOllamaUrl/api/ps" -TimeoutSec 5 -ErrorAction Stop
    } catch {
        Write-Note "Cannot read the loaded models from $HostOllamaUrl/api/ps."
        return
    }
    $models = @($ps.models | Where-Object { $_ })
    if (-not $models) { Write-Note 'No model is loaded right now (they load on the first question).'; return }
    foreach ($m in $models) {
        $gb = [math]::Round($m.size / 1GB, 1)
        $pct = if ($m.size -gt 0) { [math]::Floor(100 * $m.size_vram / $m.size) } else { 0 }
        if ($pct -ge 100) {
            Write-Ok "$($m.name): $gb GB, 100% on the GPU."
        } elseif ($pct -gt 0) {
            Write-Note ("$($m.name): $gb GB, only $pct% on the GPU (the rest runs on the CPU, " +
                'slower). A smaller model fits: .\chatbot.ps1 start -Model qwen3:4b-q4_K_M')
        } else {
            Write-Note "$($m.name): $gb GB, running on the CPU."
        }
    }
}

# ------------------------------------------------------------------------------- waits
function Get-ServiceState([string]$Service) {
    $line = & docker compose ps -a --format '{{.State}}|{{.ExitCode}}' $Service 2>$null |
        Select-Object -First 1
    if (-not $line) { return $null }
    $state, $codeText = ("" + $line).Trim().Split('|')
    $code = -1
    [void][int]::TryParse(("" + $codeText), [ref]$code)
    return [pscustomobject]@{ State = $state; ExitCode = $code }
}

function Wait-Ingest {
    Write-Step 'Indexing the demo website (crawl + embeddings)'
    $deadline = (Get-Date).AddMinutes(20)
    while ((Get-Date) -lt $deadline) {
        $s = Get-ServiceState 'ingest'
        if ($s -and $s.State -eq 'exited') {
            if ($s.ExitCode -eq 0) { Write-Ok 'Demo website indexed.'; return }
            & docker compose logs --no-log-prefix --tail 30 ingest
            Write-Note 'Indexing failed (log above). The chat starts, but cannot answer from the site.'
            Write-Note 'Fix the cause, then run:  .\chatbot.ps1 reindex'
            return
        }
        Start-Sleep -Seconds 3
    }
    Write-Note 'Indexing is still running; check with:  .\chatbot.ps1 logs ingest'
}

function Wait-Api {
    Write-Step "Waiting for the chat API ($ApiUrl)"
    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline) {
        if (Test-Url "$ApiUrl/readyz") { Write-Ok 'Chat API is ready (database + LLM reachable).'; return $true }
        Start-Sleep -Seconds 3
    }
    & docker compose logs --no-log-prefix --tail 30 chat-api
    Write-Note "Chat API is not ready yet. Details: $ApiUrl/readyz and  .\chatbot.ps1 logs chat-api"
    return $false
}

# ------------------------------------------------------------------- native (no Docker)
function Wait-Url([string]$Url, [int]$Seconds, $Process = $null) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Url $Url) { return $true }
        if ($Process -and $Process.HasExited) { return $false }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Get-NativePgSettings {
    # Postgres on this PC. Host/port/user default to a standard install; the superuser
    # password is asked once and kept in .env (which is git-ignored).
    $v = Read-EnvFile
    $pgHost = if ($v['NATIVE_PG_HOST']) { $v['NATIVE_PG_HOST'] } else { 'localhost' }
    $pgPort = if ($v['NATIVE_PG_PORT']) { $v['NATIVE_PG_PORT'] } else { '5432' }
    $pgUser = if ($v['NATIVE_PG_USER']) { $v['NATIVE_PG_USER'] } else { 'postgres' }
    $pgPw = $v['NATIVE_PG_PASSWORD']
    if (-not $pgPw) {
        Write-Note "The password of the Postgres superuser '$pgUser' on ${pgHost}:$pgPort is needed once."
        Write-Note 'It is saved in .env as NATIVE_PG_PASSWORD (NATIVE_PG_HOST/PORT/USER can be set there too).'
        $secure = Read-Host "Password for $pgUser" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $pgPw = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        if (-not $pgPw) { Stop-WithError 'No password entered.' }
        Set-EnvValue 'NATIVE_PG_PASSWORD' $pgPw
    }
    $appPw = if ($v['APP_DB_PASSWORD']) { $v['APP_DB_PASSWORD'] } else { 'chatbot_app_dev_only' }
    $server = "${pgHost}:$pgPort"
    $admin = [uri]::EscapeDataString($pgUser) + ':' + [uri]::EscapeDataString($pgPw)
    $app = 'chatbot_app:' + [uri]::EscapeDataString($appPw)
    return [pscustomobject]@{
        Display     = "$pgUser@$server"
        AdminUrl    = "postgresql://$admin@$server/postgres"
        OwnerUrl    = "postgresql://$admin@$server/chatbot"
        AppUrl      = "postgresql://$app@$server/chatbot"
        AppPassword = $appPw
    }
}

function Start-NativeProcess([string]$Exe, [string[]]$Arguments) {
    # Windows PowerShell 5.1 joins -ArgumentList with spaces, so quote what needs it.
    $quoted = @($Arguments | ForEach-Object {
            if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
        })
    $p = Start-Process -FilePath $Exe -ArgumentList $quoted -WorkingDirectory $Root `
        -NoNewWindow -PassThru
    New-Item -ItemType Directory -Force -Path $NativeDir | Out-Null
    Add-Content -LiteralPath $NativePidFile -Value $p.Id
    return $p
}

function Stop-NativeProcesses {
    # Returns $true if a native run was recorded. taskkill /T also ends the child
    # interpreter that a venv's python.exe launcher starts.
    if (-not (Test-Path -LiteralPath $NativePidFile)) { return $false }
    foreach ($line in [System.IO.File]::ReadAllLines($NativePidFile)) {
        $id = 0
        if (-not [int]::TryParse($line.Trim(), [ref]$id)) { continue }
        $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') { & taskkill /PID $id /T /F *> $null }
    }
    Remove-Item -LiteralPath $NativePidFile -Force -ErrorAction SilentlyContinue
    return $true
}

# ---------------------------------------------------------------------------- commands
function Invoke-Start {
    Assert-Docker
    $useContainer = [bool]$ContainerOllama
    if (-not (Test-Path -LiteralPath $EnvFile) -and -not $useContainer -and
        -not (Get-Command ollama -ErrorAction SilentlyContinue) -and
        -not (Test-Url "$HostOllamaUrl/api/version")) {
        Write-Note 'Ollama is not installed on this PC, so it will run inside Docker.'
        Write-Note 'Tip: a native install (https://ollama.com/download) uses your GPU and is faster.'
        $useContainer = $true
    }
    $envValues = Initialize-EnvFile -UseContainerOllama $useContainer
    $containerMode = Test-ContainerOllamaMode $envValues
    if ($containerMode) {
        Write-Note ("Ollama runs in Docker. The first start downloads the models (several GB) " +
            "without a progress bar; follow it with:  .\chatbot.ps1 logs ollama-pull")
    } else {
        Assert-HostOllama
        Install-HostModels $envValues
    }
    Test-PortsFree @(8000, 8080)

    Write-Step 'Building and starting the containers (first build takes a few minutes)'
    Invoke-Compose @('up', '-d', '--build', '--remove-orphans') 'Starting the containers'

    Wait-Ingest
    $ready = Wait-Api
    if (-not $containerMode) {
        Initialize-ChatModel $envValues['OLLAMA_CHAT_MODEL'] $envValues['OLLAMA_EMBED_MODEL']
        Write-Step 'GPU check'
        Show-OllamaGpu $envValues
    }
    Write-Host ''
    Write-Host 'The chatbot platform is running.' -ForegroundColor Green
    Write-Host "  Demo website with the chat bubble:  $SiteUrl"
    Write-Host "  API docs:                           $ApiUrl/docs"
    Write-Host "  Chat model:                         $($envValues['OLLAMA_CHAT_MODEL'])"
    Write-Host '  Stop:                               .\chatbot.ps1 stop'
    Write-Host ''
    Write-Host 'The first answer can take a while: Ollama loads the model into memory.' -ForegroundColor DarkGray
    if ($ready -and -not $NoBrowser) { Start-Process $SiteUrl | Out-Null }
}

function Invoke-Stop {
    if (Stop-NativeProcesses) { Write-Ok 'Stopped the native API and demo site.' }
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { return }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) { Write-Note 'Docker is not running; no containers to stop.'; return }
    Write-Step 'Stopping the containers (data and models are kept)'
    Invoke-Compose @('down') 'Stopping the containers'
    Write-Ok 'Stopped. Start again with:  .\chatbot.ps1 start'
}

function Invoke-Status {
    Write-Step 'Containers'
    & docker compose ps -a
    $envValues = Read-EnvFile
    Write-Step 'Ollama'
    if (Test-ContainerOllamaMode $envValues) {
        Write-Ok 'Runs inside Docker (see the ollama container above).'
    } elseif (Test-Url "$HostOllamaUrl/api/version") {
        Write-Ok "Running on this PC at $HostOllamaUrl."
    } else {
        Write-Note "Not reachable at $HostOllamaUrl."
    }
    Write-Step 'Models in memory (GPU check)'
    Show-OllamaGpu $envValues
    Write-Step 'Chat API'
    try {
        $r = Invoke-WebRequest -Uri "$ApiUrl/readyz" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
        Write-Ok "Ready: $($r.Content)"
    } catch {
        Write-Note "Not ready: $($_.Exception.Message)"
    }
}

function Invoke-Dev {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Stop-WithError ("dev mode needs uv. Install it with:`n  " +
            'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"' +
            "`nthen open a new terminal and run this again.")
    }
    Assert-Docker
    $envValues = Initialize-EnvFile -UseContainerOllama $false
    if (Test-ContainerOllamaMode $envValues) {
        Stop-WithError 'dev mode uses the Ollama installed on this PC. Remove COMPOSE_PROFILES=ollama from .env.'
    }
    Assert-HostOllama
    Install-HostModels $envValues

    Write-Step 'Starting Postgres (127.0.0.1:5433) and the demo website in Docker'
    & docker compose stop chat-api *> $null   # frees port 8000 for the native API
    Test-PortsFree @(8000)
    # The site's nginx forwards /v1/ to the API, which runs on the host in dev mode.
    $env:API_UPSTREAM = 'host.docker.internal:8000'
    try {
        Invoke-Compose -Dev @('up', '-d', '--build', 'postgres', 'migrate', 'demo-site') 'Starting Postgres'
    } finally {
        Remove-Item Env:API_UPSTREAM -ErrorAction SilentlyContinue
    }
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 2
        $m = Get-ServiceState 'migrate'
    } while (-not ($m -and $m.State -eq 'exited') -and (Get-Date) -lt $deadline)
    if (-not $m -or $m.ExitCode -ne 0) {
        & docker compose logs --no-log-prefix --tail 30 migrate
        Stop-WithError 'Database migration failed (log above).'
    }

    # Process environment wins over .env, so the Docker-only hostnames are replaced here.
    $appPw = $envValues['APP_DB_PASSWORD']
    if (-not $appPw) { $appPw = 'chatbot_app_dev_only' }
    $env:DATABASE_URL = "postgresql://chatbot_app:$appPw@localhost:5433/chatbot"
    $env:OLLAMA_BASE_URL = $HostOllamaUrl
    $env:TENANT_MANIFEST_DIR = Join-Path $Root 'tenants'

    Write-Step 'Installing Python dependencies (uv sync)'
    Invoke-Checked 'uv' @('sync', '--frozen') 'uv sync'
    Write-Step 'Indexing the demo website'
    & uv run python -m ingestion crawl (Join-Path $Root 'tenants\demo-store.yaml')
    if ($LASTEXITCODE -ne 0) { Write-Note 'Indexing reported failures (see above); continuing.' }

    Write-Host ''
    Write-Host "Dev mode: API on $ApiUrl with auto-reload, demo site on $SiteUrl." -ForegroundColor Green
    Write-Host 'Widget hot reload (optional, second terminal):  cd apps\widget; npm install; npm run dev'
    Write-Host 'Press Ctrl+C to stop the API. Then  .\chatbot.ps1 stop  stops Postgres and the site.'
    Write-Host ''
    if (-not $NoBrowser) { Start-Process $SiteUrl | Out-Null }
    & uv run uvicorn --factory app.main:app_factory --host 127.0.0.1 --port 8000 `
        --reload --reload-dir services --reload-dir presentation --reload-dir application --reload-dir domain --reload-dir infrastructure
}

function Invoke-Native {
    $needs = [ordered]@{
        'uv'  = 'Install it with:  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
        'npm' = 'Install Node.js 22 from https://nodejs.org'
    }
    foreach ($tool in $needs.Keys) {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            Stop-WithError "native mode needs $tool. $($needs[$tool])`nThen open a new terminal and run this again."
        }
    }
    $envValues = Initialize-EnvFile -UseContainerOllama $false
    if (Test-ContainerOllamaMode $envValues) {
        Stop-WithError 'native mode uses the Ollama installed on this PC. Remove COMPOSE_PROFILES=ollama from .env.'
    }
    Assert-HostOllama
    Install-HostModels $envValues

    if (Stop-NativeProcesses) { Write-Note 'Stopped a previous native run.' }
    Test-PortsFree @(8000, 8080) -Native
    $pg = Get-NativePgSettings

    # Process environment wins over .env, so the Docker-only hostnames are replaced here.
    $env:DATABASE_URL = $pg.AppUrl
    $env:OLLAMA_BASE_URL = $HostOllamaUrl
    $env:TENANT_MANIFEST_DIR = Join-Path $Root 'tenants'

    Write-Step 'Installing Python dependencies (uv sync)'
    Invoke-Checked 'uv' @('sync', '--frozen') 'uv sync'
    $py = Join-Path $Root '.venv\Scripts\python.exe'

    Write-Step "Preparing Postgres ($($pg.Display))"
    # Superuser credentials only for these two steps, never for the long-running processes.
    $env:PG_ADMIN_URL = $pg.AdminUrl
    $env:APP_DB_PASSWORD = $pg.AppPassword
    $env:DATABASE_OWNER_URL = $pg.OwnerUrl
    $env:DB_APP_ROLE = 'chatbot_app'
    try {
        Invoke-Checked $py @((Join-Path $Root 'infra\native\bootstrap_db.py')) 'Postgres setup'
        Invoke-Checked $py @('-m', 'ingestion', 'init-db') 'Database migration'
    } finally {
        Remove-Item Env:PG_ADMIN_URL, Env:DATABASE_OWNER_URL -ErrorAction SilentlyContinue
    }

    Write-Step 'Building the chat widget'
    $widgetDir = Join-Path $Root 'apps\widget'
    Push-Location -LiteralPath $widgetDir
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $widgetDir 'node_modules'))) {
            Invoke-Checked 'npm' @('ci', '--no-audit', '--no-fund') 'npm ci'
        }
        Invoke-Checked 'npm' @('run', 'build') 'Widget build'
    } finally {
        Pop-Location
    }
    Write-Step 'Building the demo website (React, prerendered)'
    $siteDir = Join-Path $Root 'apps\demo-site'
    Push-Location -LiteralPath $siteDir
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $siteDir 'node_modules'))) {
            Invoke-Checked 'npm' @('ci', '--no-audit', '--no-fund') 'npm ci'
        }
        Invoke-Checked 'npm' @('run', 'build') 'Demo website build'
    } finally {
        Pop-Location
    }

    Write-Step "Starting the demo website ($SiteUrl)"
    $site = Start-NativeProcess $py @(
        (Join-Path $Root 'infra\native\serve_site.py'),
        '--site', (Join-Path $siteDir 'dist'),
        '--widget', (Join-Path $widgetDir 'dist'),
        '--port', '8080')
    try {
        if (-not (Wait-Url "$SiteUrl/sitemap.xml" 30 $site)) { Stop-WithError 'The demo website did not start.' }

        Write-Step 'Indexing the demo website (only changed pages are re-embedded)'
        & $py -m ingestion crawl (Join-Path $Root 'tenants\demo-store.yaml')
        if ($LASTEXITCODE -ne 0) { Write-Note 'Indexing reported failures (see above); continuing.' }

        Write-Step "Starting the chat API ($ApiUrl)"
        $api = Start-NativeProcess $py @(
            '-m', 'uvicorn', '--factory', 'app.main:app_factory', '--host', '127.0.0.1', '--port', '8000')
        $ready = Wait-Url "$ApiUrl/readyz" 120 $api
        Write-Host ''
        if ($ready) {
            Write-Host 'The chatbot platform is running without Docker.' -ForegroundColor Green
        } elseif ($api.HasExited) {
            Stop-WithError 'The chat API exited (log above).'
        } else {
            Write-Note "The chat API is not ready yet; check $ApiUrl/readyz."
        }
        Write-Host "  Demo website with the chat bubble:  $SiteUrl"
        Write-Host "  API docs:                           $ApiUrl/docs"
        Write-Host "  Chat model:                         $($envValues['OLLAMA_CHAT_MODEL'])"
        Write-Host '  Stop:                               Ctrl+C (or .\chatbot.ps1 stop from another window)'
        Write-Host ''
        if ($ready) {
            Initialize-ChatModel $envValues['OLLAMA_CHAT_MODEL'] $envValues['OLLAMA_EMBED_MODEL']
            Write-Step 'GPU check'
            Show-OllamaGpu $envValues
        }
        if ($ready -and -not $NoBrowser) { Start-Process $SiteUrl | Out-Null }
        Wait-Process -Id $api.Id
    } finally {
        if (Stop-NativeProcesses) { Write-Ok 'Stopped the native API and demo site.' }
    }
}

function Invoke-Reset {
    if (-not $Force) {
        Write-Host 'This stops everything and DELETES the database volume (indexed content,'
        Write-Host 'conversations, feedback) and models downloaded by the Docker Ollama.'
        Write-Host 'Models in the Ollama installed on this PC are not touched.'
        $answer = Read-Host 'Type yes to continue'
        if ($answer -ne 'yes') { Write-Note 'Cancelled.'; return }
    }
    Invoke-Compose @('down', '-v', '--remove-orphans') 'Reset'
    Write-Ok 'Reset done. Start fresh with:  .\chatbot.ps1 start'
}

switch ($Command) {
    'start' { Invoke-Start }
    'stop' { Invoke-Stop }
    'status' { Invoke-Status }
    'logs' {
        $logArgs = @('compose', 'logs', '-f', '--tail', '100')
        if ($Rest) { $logArgs += $Rest }
        & docker @logArgs
    }
    'reindex' {
        Write-Step 'Re-indexing the demo website (only changed pages are re-embedded)'
        Invoke-Compose @('run', '--rm', 'ingest') 'Re-indexing'
    }
    'test' {
        Write-Step 'Running lint and the test suite in Docker'
        Invoke-Compose @('--profile', 'test', 'run', '--rm', '--build', 'tests') 'Tests'
    }
    'dev' { Invoke-Dev }
    'native' { Invoke-Native }
    'reset' { Invoke-Reset }
    'help' { Get-Help -Detailed $PSCommandPath }
}
