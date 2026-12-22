@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0runtime\python.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo Project Python environment not found. Extract all files first.
    pause
    exit /b 1
)
"%PYTHON%" -B "%~dp0desktop.py" --browser
if errorlevel 1 pause

