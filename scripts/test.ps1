<#
.SYNOPSIS
    Run backend pytest and frontend TypeScript / Vitest / build checks.
.DESCRIPTION
    Windows PowerShell 5.1 compatible. Supports -Docker or local .venv/system Python.
#>
[CmdletBinding()]
param(
    [switch]$Docker,
    [switch]$SkipBackend,
    [switch]$SkipFrontend,
    [string]$PytestArgs = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

$results = @()
$overallExit = 0

function Add-Result {
    param([string]$Step, [bool]$Passed, [string]$Note = "")
    $script:results += [PSCustomObject]@{
        Step   = $Step
        Status = $(if ($Passed) { "PASS" } else { "FAIL" })
        Note   = $Note
    }
    if (-not $Passed) {
        $script:overallExit = 1
    }
}

try {
    if (-not $SkipBackend) {
        Write-Host ""
        Write-Host "=== Backend Tests (pytest) ===" -ForegroundColor Cyan
        $testsDir = Join-Path $RepoRoot "backend\tests"
        if (-not (Test-Path $testsDir)) {
            Write-Host "[SKIP] backend\tests directory not found." -ForegroundColor Yellow
            Add-Result -Step "Backend pytest" -Passed $true -Note "Skipped (no tests dir)"
        } elseif ($Docker) {
            $cmdArgs = @("compose", "exec", "-T", "-e", "LLM_MODE=mock", "backend", "pytest", "tests", "-v", "--tb=short")
            if ($PytestArgs.Trim().Length -gt 0) {
                $cmdArgs += ($PytestArgs -split "\s+")
            }
            & docker @cmdArgs
            if ($LASTEXITCODE -eq 0) {
                Add-Result -Step "Backend pytest (Docker)" -Passed $true
            } else {
                Add-Result -Step "Backend pytest (Docker)" -Passed $false -Note "Exit $LASTEXITCODE"
            }
        } else {
            $venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
            if (Test-Path $venvPython) {
                $pyExe = $venvPython
            } else {
                $pyExe = "python"
            }

            $prevLlmMode = $env:LLM_MODE
            $prevLangSmith = $env:LANGSMITH_TRACING
            $prevPythonPath = $env:PYTHONPATH
            try {
                $env:LLM_MODE = "mock"
                $env:LANGSMITH_TRACING = "false"
                $env:PYTHONPATH = Join-Path $RepoRoot "backend"

                $pyArgs = @("-m", "pytest", "backend/tests", "-v", "--tb=short")
                if ($PytestArgs.Trim().Length -gt 0) {
                    $pyArgs += ($PytestArgs -split "\s+")
                }
                & $pyExe @pyArgs
                if ($LASTEXITCODE -eq 0) {
                    Add-Result -Step "Backend pytest (local)" -Passed $true
                } else {
                    Add-Result -Step "Backend pytest (local)" -Passed $false -Note "Exit $LASTEXITCODE"
                }
            } finally {
                if ($null -eq $prevLlmMode) { Remove-Item Env:LLM_MODE -ErrorAction SilentlyContinue } else { $env:LLM_MODE = $prevLlmMode }
                if ($null -eq $prevLangSmith) { Remove-Item Env:LANGSMITH_TRACING -ErrorAction SilentlyContinue } else { $env:LANGSMITH_TRACING = $prevLangSmith }
                if ($null -eq $prevPythonPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { $env:PYTHONPATH = $prevPythonPath }
            }
        }
    }

    if (-not $SkipFrontend) {
        Write-Host ""
        Write-Host "=== Frontend Checks (tsc, vitest, build) ===" -ForegroundColor Cyan
        $frontendDir = Join-Path $RepoRoot "frontend"
        $pkgJsonPath = Join-Path $frontendDir "package.json"
        if (-not (Test-Path $pkgJsonPath)) {
            Write-Host "[SKIP] frontend\package.json not found." -ForegroundColor Yellow
            Add-Result -Step "Frontend checks" -Passed $true -Note "Skipped (no package.json)"
        } else {
            Push-Location $frontendDir
            try {
                $pkgJson = Get-Content $pkgJsonPath -Raw | ConvertFrom-Json

                Write-Host "-> Running npx tsc --noEmit" -ForegroundColor Gray
                & npx tsc --noEmit
                if ($LASTEXITCODE -eq 0) {
                    Add-Result -Step "Frontend tsc --noEmit" -Passed $true
                } else {
                    Add-Result -Step "Frontend tsc --noEmit" -Passed $false -Note "Exit $LASTEXITCODE"
                }

                $hasVitest = $false
                if ($pkgJson.devDependencies -and ($pkgJson.devDependencies.PSObject.Properties.Name -contains "vitest")) {
                    $hasVitest = $true
                } elseif ($pkgJson.dependencies -and ($pkgJson.dependencies.PSObject.Properties.Name -contains "vitest")) {
                    $hasVitest = $true
                }

                if ($hasVitest) {
                    Write-Host "-> Running npx vitest run" -ForegroundColor Gray
                    & npx vitest run
                    if ($LASTEXITCODE -eq 0) {
                        Add-Result -Step "Frontend vitest run" -Passed $true
                    } else {
                        Add-Result -Step "Frontend vitest run" -Passed $false -Note "Exit $LASTEXITCODE"
                    }
                } else {
                    Write-Host "[SKIP] vitest not listed in frontend\package.json" -ForegroundColor Yellow
                    Add-Result -Step "Frontend vitest run" -Passed $true -Note "Skipped (not installed)"
                }

                Write-Host "-> Running npm run build" -ForegroundColor Gray
                & npm run build
                if ($LASTEXITCODE -eq 0) {
                    Add-Result -Step "Frontend npm run build" -Passed $true
                } else {
                    Add-Result -Step "Frontend npm run build" -Passed $false -Note "Exit $LASTEXITCODE"
                }
            } finally {
                Pop-Location
            }
        }
    }

    Write-Host ""
    Write-Host "=== Test Summary ===" -ForegroundColor Cyan
    $results | Format-Table -AutoSize
    exit $overallExit
} finally {
    Pop-Location
}
