@echo off
setlocal
set "PYTHON=%~dp0runtime\pythonw.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\pythonw.exe"
if exist "%PYTHON%" (
    start "" /D "%~dp0." "%PYTHON%" -B "%~dp0desktop.py"
    exit /b
)
echo Project Python environment not found. See README.md.
pause
exit /b 1

