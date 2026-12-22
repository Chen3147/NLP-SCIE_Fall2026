@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  where python >nul 2>&1
  if errorlevel 1 (
    py -3.14 -m venv .venv || goto fail
  ) else (
    python -m venv .venv || goto fail
  )
)
".venv\Scripts\python.exe" -c "import smolagents, openai, pypinyin, pypdf" 2>nul
if not errorlevel 1 goto launch
if exist "wheels\*.whl" (
  echo Installing local packages for Windows x64 and CPython 3.14...
  ".venv\Scripts\python.exe" -m pip install --no-index --find-links wheels -r requirements.txt
  if not errorlevel 1 goto launch
  echo Local packages did not match this environment. Trying the online package index...
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
:launch
".venv\Scripts\python.exe" web_server.py --browser %*
if not errorlevel 1 exit /b 0
:fail
pause
exit /b 1
