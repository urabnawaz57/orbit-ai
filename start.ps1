# File: E:\orbit\start.ps1
# Purpose: One-command startup for ORBIT (backend + frontend + status checks)

$ErrorActionPreference = "Stop"
$ROOT = "E:\orbit"
$PY = "C:\Users\New\AppData\Local\Programs\Python\Python313\python.exe"

Write-Host ""
Write-Host "═══════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host "  ORBIT Trust Core - Startup" -ForegroundColor Cyan
Write-Host "═══════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""

# 1. Kill stale processes on ports 8000 and 3000
Write-Host "[1/5] Cleaning stale processes..." -ForegroundColor Yellow
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1

# 2. Start Backend in new window
Write-Host "[2/5] Starting Backend on port 8000..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$ROOT'; & '$PY' -m uvicorn backend.main:app --port 8000 --reload"
)

# 3. Wait for backend
Write-Host "[3/5] Waiting for backend..." -ForegroundColor Yellow
$backendReady = $false
for ($i = 1; $i -le 20; $i++) {
    Start-Sleep -Milliseconds 800
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        if ($r.StatusCode -eq 200) { $backendReady = $true; break }
    } catch { }
}
if ($backendReady) {
    Write-Host "      Backend READY" -ForegroundColor Green
} else {
    Write-Host "      Backend did not respond - check the new window for errors" -ForegroundColor Red
}

# 4. Start Frontend in new window
Write-Host "[4/5] Starting Frontend on port 3000..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$ROOT\frontend'; npm run dev"
)

# 5. Wait for frontend
Write-Host "[5/5] Waiting for frontend..." -ForegroundColor Yellow
$frontendReady = $false
for ($i = 1; $i -le 30; $i++) {
    Start-Sleep -Milliseconds 800
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        if ($r.StatusCode -eq 200) { $frontendReady = $true; break }
    } catch { }
}
if ($frontendReady) {
    Write-Host "      Frontend READY" -ForegroundColor Green
} else {
    Write-Host "      Frontend did not respond - check the new window for errors" -ForegroundColor Red
}

Write-Host ""
Write-Host "═══════════════════════════════════════════════════" -ForegroundColor Green
Write-Host "  ORBIT is running!" -ForegroundColor Green
Write-Host "═══════════════════════════════════════════════════" -ForegroundColor Green
Write-Host ""
Write-Host "  Open in browser:" -ForegroundColor Cyan
Write-Host "    http://localhost:3000" -ForegroundColor White
Write-Host ""
Write-Host "  API docs:" -ForegroundColor Cyan
Write-Host "    http://127.0.0.1:8000/docs" -ForegroundColor White
Write-Host ""
if ($backendReady -and $frontendReady) {
    Start-Process "http://localhost:3000"
} else {
    Write-Host "  Some services did not start - scroll up for details" -ForegroundColor Yellow
}