<#
.SYNOPSIS
    Environment bootstrap check for Shramii VoiceOps (Windows PowerShell 5.1+).
.DESCRIPTION
    Checks Docker, Python, Node.js, and npm; creates .env from .env.example if missing;
    optionally creates a local Python .venv and/or installs frontend npm packages.
#>
[CmdletBinding()]
param(
    [switch]$CreateVenv,
    [switch]$InstallFrontend,
    [switch]$Lite
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

function Write-Section {
    param([string]$Text)
    Write-Host ""
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Test-Tool {
    param(
        [string]$Name,
        [string]$Command,
        [string[]]$ArgsList
    )
    $cmdInfo = Get-Command $Command -ErrorAction SilentlyContinue
    if (-not $cmdInfo) {
        Write-Host "[MISSING] $Name ($Command not found in PATH)" -ForegroundColor Yellow
        return $false
    }
    try {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $lines = & $Command @ArgsList 2>&1
            $exitCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEap
        }
        $output = $lines | Select-Object -First 1
        if ($exitCode -ne 0) {
            Write-Host "[WARN]    $Name returned exit code ${exitCode}: $output" -ForegroundColor Yellow
            return $false
        }
        Write-Host "[OK]      $Name - $output" -ForegroundColor Green
        return $true
    } catch {
        Write-Host "[WARN]    $Name check failed: $($_.Exception.Message)" -ForegroundColor Yellow
        return $false
    }
}

try {
    Write-Section "Toolchain Check"
    $hasDocker = Test-Tool -Name "Docker" -Command "docker" -ArgsList @("--version")
    if ($hasDocker) {
        $null = Test-Tool -Name "Docker Compose" -Command "docker" -ArgsList @("compose", "version")
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            & docker info *> $null
            $dockerInfoExit = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEap
        }
        if ($dockerInfoExit -eq 0) {
            Write-Host "[OK]      Docker daemon is running" -ForegroundColor Green
        } else {
            Write-Host "[WARN]    Docker daemon is not running (start Docker Desktop before running start.ps1)" -ForegroundColor Yellow
        }
    }
    $hasPython = Test-Tool -Name "Python" -Command "python" -ArgsList @("--version")
    $hasNode = Test-Tool -Name "Node.js" -Command "node" -ArgsList @("--version")
    $hasNpm = Test-Tool -Name "npm" -Command "npm" -ArgsList @("--version")

    Write-Section "Environment File (.env)"
    $envPath = Join-Path $RepoRoot ".env"
    $envExamplePath = Join-Path $RepoRoot ".env.example"
    if (Test-Path $envPath) {
        Write-Host "[OK]      .env already exists (left untouched)" -ForegroundColor Green
    } elseif (Test-Path $envExamplePath) {
        Copy-Item -Path $envExamplePath -Destination $envPath
        Write-Host "[CREATED] .env created from .env.example (defaults to LLM_MODE=mock)." -ForegroundColor Green
        Write-Host "          Edit .env locally if you want live Gemini/LangSmith keys." -ForegroundColor Gray
    } else {
        Write-Host "[ERROR]   .env.example not found at $envExamplePath" -ForegroundColor Red
        exit 1
    }

    if ($CreateVenv) {
        Write-Section "Python Virtual Environment (.venv)"
        if (-not $hasPython) {
            Write-Host "[ERROR]   Python is required for -CreateVenv." -ForegroundColor Red
            exit 1
        }
        $venvPath = Join-Path $RepoRoot ".venv"
        if (-not (Test-Path $venvPath)) {
            & python -m venv $venvPath
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERROR]   Failed to create .venv" -ForegroundColor Red
                exit $LASTEXITCODE
            }
            Write-Host "[CREATED] .venv created" -ForegroundColor Green
        } else {
            Write-Host "[OK]      .venv already exists" -ForegroundColor Green
        }

        $venvPython = Join-Path $venvPath "Scripts\python.exe"
        & $venvPython -m pip install --upgrade pip
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }

        $reqFile = Join-Path $RepoRoot "backend\requirements.txt"
        if ($Lite) {
            $tmpReq = Join-Path $RepoRoot "backend\requirements-lite.tmp.txt"
            try {
                Get-Content $reqFile | Where-Object { $_ -notmatch '^\s*sentence-transformers' } | Set-Content -Path $tmpReq -Encoding UTF8
                & $venvPython -m pip install -r $tmpReq
                if ($LASTEXITCODE -ne 0) {
                    exit $LASTEXITCODE
                }
                Write-Host "[OK]      Installed lite backend dependencies (without sentence-transformers)" -ForegroundColor Green
            } finally {
                if (Test-Path $tmpReq) {
                    Remove-Item $tmpReq -Force
                }
            }
        } else {
            & $venvPython -m pip install -r $reqFile
            if ($LASTEXITCODE -ne 0) {
                exit $LASTEXITCODE
            }
            Write-Host "[OK]      Installed backend dependencies from backend\requirements.txt" -ForegroundColor Green
        }
    }

    if ($InstallFrontend) {
        Write-Section "Frontend Dependencies"
        if (-not ($hasNode -and $hasNpm)) {
            Write-Host "[ERROR]   Node.js and npm are required for -InstallFrontend." -ForegroundColor Red
            exit 1
        }
        $frontendDir = Join-Path $RepoRoot "frontend"
        if (-not (Test-Path (Join-Path $frontendDir "package.json"))) {
            Write-Host "[WARN]    frontend\package.json not found yet; skipping npm install." -ForegroundColor Yellow
        } else {
            Push-Location $frontendDir
            try {
                if (Test-Path "package-lock.json") {
                    & npm ci
                } else {
                    & npm install
                }
                if ($LASTEXITCODE -ne 0) {
                    exit $LASTEXITCODE
                }
                Write-Host "[OK]      Frontend dependencies installed" -ForegroundColor Green
            } finally {
                Pop-Location
            }
        }
    }

    Write-Section "Next Steps"
    Write-Host "  Start full stack (Docker):  .\scripts\start.ps1"
    Write-Host "  Run tests (local):          .\scripts\test.ps1"
    Write-Host "  Run tests (Docker):         .\scripts\test.ps1 -Docker"
    Write-Host "  Seed demo data:             .\scripts\seed.ps1"
    Write-Host "  Reset demo data:            .\scripts\reset_demo.ps1"
    Write-Host ""
} finally {
    Pop-Location
}
