@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please install the project with scripts\setup.ps1 first.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8765 in your browser. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn retail_agent.api:app --host 127.0.0.1 --port 8765 --workers 1
