@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" "课程答疑.py"
if errorlevel 1 pause
