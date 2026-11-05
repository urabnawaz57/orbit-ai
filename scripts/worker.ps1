# File: scripts/worker.ps1
# Purpose: Start Celery worker + beat (Windows)
# Usage: .\scripts\worker.ps1
# Version: 1.0.0

param(
    [string]$Pool = "solo",       # solo (Windows), prefork (Linux)
    [int]$Concurrency = 4,
    [switch]$Beat,                 # run beat scheduler
    [switch]$Info                  # log level info
)

$ErrorActionPreference = "Stop"
$py = "C:\Users\New\AppData\Local\Programs\Python\Python313\python.exe"

Set-Location "E:\orbit"

if ($Beat) {
    Write-Host "[1/2] Starting Celery BEAT (scheduler)..."
    Start-Process -FilePath $py -ArgumentList @(
        "-m", "celery", "-A", "backend.celery_app.celery_app",
        "beat", "--loglevel=info"
    ) -NoNewWindow
}

Write-Host "[2/2] Starting Celery WORKER (pool=$Pool, concurrency=$Concurrency)..."
$logLevel = if ($Info) { "info" } else { "warning" }
& $py -m celery -A backend.celery_app.celery_app worker `
    --loglevel=$logLevel --pool=$Pool --concurrency=$Concurrency