@echo off
echo Starting NOVA AI Backend...
setlocal
set "PYTHONPATH=%~dp0"

rem Prefer the repository environment that contains the backend dependencies.
rem A machine-wide DEBUG variable (for example DEBUG=release) must not override
rem the boolean setting loaded from this project's .env file.
if exist "%~dp0venv\Scripts\python.exe" (
    set "BACKEND_PYTHON=%~dp0venv\Scripts\python.exe"
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "BACKEND_PYTHON=%~dp0.venv\Scripts\python.exe"
) else (
    echo ERROR: No Python virtual environment found. Create one and install backend\requirements.txt.
    exit /b 1
)

set "DEBUG=true"
"%BACKEND_PYTHON%" -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
