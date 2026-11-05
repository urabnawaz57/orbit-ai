# 1. Kill old ports
Get-NetTCPConnection -LocalPort 3000, 8000 -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }

# 2. Start Backend (FastAPI)
$realPython = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd 'E:\orbit'; `C:\Windows\system32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0\;C:\Windows\System32\OpenSSH\;E:\;C:\Users\Umair\AppData\Local\Programs\Python\Python312\Scripts\;C:\Users\Umair\AppData\Local\Programs\Python\Python312\;C:\Users\Umair\AppData\Local\Programs\Python\Launcher\;C:\Users\Umair\AppData\Local\Microsoft\WindowsApps;C:\Users\Umair\AppData\Local\Programs\Ollama;E:\cursor\resources\app\bin;C:\Users\Umair\AppData\Local\GitHubDesktop\bin;C:\Users\Umair\AppData\Roaming\npm += ';E:\orbit\poppler\Library\bin'; Write-Host '--- ORBIT BACKEND RUNNING ---' -ForegroundColor Yellow; & '$realPython' -m uvicorn backend.main:app --reload --port 8000"

# 3. Start Frontend (Next.js)
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd 'E:\orbit\frontend'; `C:\Windows\system32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0\;C:\Windows\System32\OpenSSH\;E:\;C:\Users\Umair\AppData\Local\Programs\Python\Python312\Scripts\;C:\Users\Umair\AppData\Local\Programs\Python\Python312\;C:\Users\Umair\AppData\Local\Programs\Python\Launcher\;C:\Users\Umair\AppData\Local\Microsoft\WindowsApps;C:\Users\Umair\AppData\Local\Programs\Ollama;E:\cursor\resources\app\bin;C:\Users\Umair\AppData\Local\GitHubDesktop\bin;C:\Users\Umair\AppData\Roaming\npm += ';E:\'; Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force; Write-Host '--- ORBIT FRONTEND RUNNING ---' -ForegroundColor Yellow; E:\npm.cmd run dev"

# 4. Open Browser
Start-Sleep -Seconds 6
Start-Process "http://localhost:3000/ai-docs"