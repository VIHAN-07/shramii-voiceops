<#
.SYNOPSIS
    Seed fictional demo records (10 visits, 3 technicians, 4 waiting-list entries).
.DESCRIPTION
    Windows PowerShell 5.1 compatible. Runs inside the running backend container
    when available (or when -Docker is passed), otherwise runs locally using .venv/python.
#>
[CmdletBinding()]
param(
    [switch]$Docker,
    [switch]$Local
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

try {
    if ($Docker -and $Local) {
        Write-Host "[ERROR] Specify either -Docker or -Local, not both." -ForegroundColor Red
        exit 1
    }

    $useDocker = $false
    if ($Docker) {
        $useDocker = $true
    } elseif (-not $Local) {
        if (Get-Command docker -ErrorAction SilentlyContinue) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $running = & docker compose ps --status running --services 2>$null
                $psExit = $LASTEXITCODE
            } finally {
                $ErrorActionPreference = $prevEap
            }
            if ($psExit -eq 0 -and ($running -match "^backend$")) {
                $useDocker = $true
            }
        }
    }

    if ($useDocker) {
        Write-Host "Seeding demo data inside Docker backend container..." -ForegroundColor Cyan
        & docker compose exec -T backend python -m app.database.seed
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Seed failed inside backend container (exit $LASTEXITCODE)." -ForegroundColor Red
            exit $LASTEXITCODE
        }
    } else {
        Write-Host "Seeding demo data using local Python environment..." -ForegroundColor Cyan
        $venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
        if (Test-Path $venvPython) {
            $pyExe = $venvPython
        } else {
            $pyExe = "python"
        }

        $prevPythonPath = $env:PYTHONPATH
        try {
            $env:PYTHONPATH = Join-Path $RepoRoot "backend"
            & $pyExe -m app.database.seed
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERROR] Local seed failed (exit $LASTEXITCODE)." -ForegroundColor Red
                exit $LASTEXITCODE
            }
        } finally {
            if ($null -eq $prevPythonPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { $env:PYTHONPATH = $prevPythonPath }
        }
    }

    Write-Host "[OK] Fictional demo data seed completed." -ForegroundColor Green
} finally {
    Pop-Location
}
