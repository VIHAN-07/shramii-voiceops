<#
.SYNOPSIS
    Start the Shramii VoiceOps Docker Compose stack and wait for healthchecks.
.DESCRIPTION
    Windows PowerShell 5.1 compatible. Works with or without a .env file (falls back to mock mode).
#>
[CmdletBinding()]
param(
    [switch]$NoBuild,
    [int]$TimeoutSeconds = 180
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

function Get-DotEnvPort {
    param(
        [string]$Key,
        [int]$DefaultPort
    )
    $envPath = Join-Path $RepoRoot ".env"
    if (-not (Test-Path $envPath)) {
        return $DefaultPort
    }
    $pattern = "^\s*" + [regex]::Escape($Key) + "\s*=\s*(\d+)\s*$"
    foreach ($line in (Get-Content $envPath)) {
        if ($line -match $pattern) {
            return [int]$Matches[1]
        }
    }
    return $DefaultPort
}

function Wait-HttpOk {
    param(
        [string]$Name,
        [string]$Url,
        [int]$DeadlineSeconds
    )
    $deadline = (Get-Date).AddSeconds($DeadlineSeconds)
    Write-Host "Waiting for $Name at $Url ..." -ForegroundColor Gray
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300) {
                Write-Host "[HEALTHY] $Name ($($resp.StatusCode))" -ForegroundColor Green
                return $true
            }
        } catch {
            # Keep polling until deadline
        }
        Start-Sleep -Seconds 3
    }
    Write-Host "[TIMEOUT] $Name did not become healthy within ${DeadlineSeconds}s" -ForegroundColor Red
    return $false
}

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host "[ERROR] Docker CLI not found in PATH." -ForegroundColor Red
        exit 1
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker info *> $null
        $dockerInfoExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($dockerInfoExit -ne 0) {
        Write-Host "[ERROR] Docker daemon is not running. Start Docker Desktop and try again." -ForegroundColor Red
        exit 1
    }

    if (-not (Test-Path (Join-Path $RepoRoot ".env"))) {
        Write-Host "[INFO] No .env file found; starting with Compose defaults (LLM_MODE=mock)." -ForegroundColor Yellow
    }

    $ApiPort = Get-DotEnvPort -Key "API_PORT" -DefaultPort 8000
    $FrontendPort = Get-DotEnvPort -Key "FRONTEND_PORT" -DefaultPort 5173

    Write-Host "Starting Shramii VoiceOps stack..." -ForegroundColor Cyan
    if ($NoBuild) {
        & docker compose up -d
    } else {
        & docker compose up --build -d
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] docker compose up failed with exit code $LASTEXITCODE" -ForegroundColor Red
        exit $LASTEXITCODE
    }

    $backendOk = Wait-HttpOk -Name "Backend API" -Url "http://localhost:$ApiPort/api/v1/health" -DeadlineSeconds $TimeoutSeconds
    $frontendOk = Wait-HttpOk -Name "Frontend UI" -Url "http://localhost:$FrontendPort/nginx-health" -DeadlineSeconds 60

    Write-Host ""
    & docker compose ps
    Write-Host ""

    if (-not ($backendOk -and $frontendOk)) {
        Write-Host "[ERROR] One or more services failed healthcheck. Inspect logs with:" -ForegroundColor Red
        Write-Host "        docker compose logs --tail=100 backend frontend" -ForegroundColor Yellow
        exit 1
    }

    Write-Host "=== Shramii VoiceOps Ready ===" -ForegroundColor Green
    Write-Host "  Frontend UI:   http://localhost:$FrontendPort"
    Write-Host "  Backend API:   http://localhost:$ApiPort/api/v1"
    Write-Host "  Health Check:  http://localhost:$ApiPort/api/v1/health"
    Write-Host "  Swagger Docs:  http://localhost:$ApiPort/docs"
    Write-Host ""
    Write-Host "  View logs:     docker compose logs -f backend"
    Write-Host "  Stop stack:    docker compose down"
} finally {
    Pop-Location
}
