@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m uvicorn retail_agent.v2.api:create_app --factory --host 127.0.0.1 --port 8766 --no-access-log
