# File: scripts/backup.ps1
# Purpose: Daily DB backup to local folder (keeps last 30)
param(
    [string]$OutDir = "E:\orbit-backups"
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
$file = Join-Path $OutDir "orbit_$stamp.sql"

$env = Get-Content "E:\orbit\.env" | ConvertFrom-StringData
$dbUrl = $env.SUPABASE_URL
$svc = $env.SUPABASE_SERVICE_KEY
Write-Host "Backup target: $file"
Write-Host "NOTE: Full pg_dump requires direct Postgres connection string."
Write-Host "Use Supabase Dashboard -> Database -> Backups for automated daily backups (free tier)."
Write-Host ""
Write-Host "Local export of critical tables (via REST):"

$tables = @("users","transactions","escrows","audit","contracts","fees","transaction_invitations","kyc_documents","messages","dispute_evidence","security_log","login_attempts")
foreach ($t in $tables) {
    try {
        $uri = "$dbUrl/rest/v1/$t?select=*"
        $r = Invoke-RestMethod -Uri $uri -Headers @{
            apikey = $svc
            Authorization = "Bearer $svc"
        } -Method GET
        $out = Join-Path $OutDir "${stamp}_$t.json"
        $r | ConvertTo-Json -Depth 10 | Set-Content $out
        Write-Host "  OK: $t -> $out"
    } catch {
        Write-Host "  FAIL: $t — $($_.Exception.Message)"
    }
}

# Cleanup old backups (keep last 30)
$all = Get-ChildItem $OutDir | Sort-Object LastWriteTime -Descending
$all | Select-Object -Skip 90 | Remove-Item -Force -ErrorAction SilentlyContinue
Write-Host "Backup complete."