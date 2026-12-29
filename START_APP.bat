@echo off
title Fib 0.382 / 0.618 Trading Studio
cd /d "%~dp0"
echo Starting your Fib Trading Web App at http://127.0.0.1:8000 ...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000"
.\.venv\Scripts\python.exe -m uvicorn api.server:app --reload --port 8000
pause
