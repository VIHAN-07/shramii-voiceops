<#
.SYNOPSIS
    Reset fictional Shramii VoiceOps demo data via POST /api/v1/demo/reset.
.DESCRIPTION
    Windows PowerShell 5.1 compatible. Prompts for confirmation unless -Force is passed.
    Only fictional seeded demo records are affected.
#>
[CmdletBinding()]
param(
    [string]$ApiBaseUrl = "http://localhost:8000/api/v1",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$cleanBase = $ApiBaseUrl.TrimEnd("/")
$endpoint = "$cleanBase/demo/reset"

if (-not $Force) {
    Write-Host "This will reset all fictional demo data via $endpoint." -ForegroundColor Yellow
    $reply = Read-Host "Type RESET_DEMO_DATA to confirm"
    if ($reply -ne "RESET_DEMO_DATA") {
        Write-Host "[ABORTED] Confirmation did not match RESET_DEMO_DATA. No changes made." -ForegroundColor Gray
        exit 0
    }
}

$payload = @{ confirm = "RESET_DEMO_DATA" } | ConvertTo-Json -Compress

try {
    Write-Host "Calling POST $endpoint ..." -ForegroundColor Cyan
    $response = Invoke-RestMethod -Method Post -Uri $endpoint -ContentType "application/json" -Body $payload -TimeoutSec 30
    Write-Host "[OK] Demo data reset completed." -ForegroundColor Green
    $response | ConvertTo-Json -Depth 6
} catch {
    Write-Host "[ERROR] Demo reset failed: $($_.Exception.Message)" -ForegroundColor Red
    if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
        Write-Host $_.ErrorDetails.Message -ForegroundColor DarkRed
    }
    exit 1
}
