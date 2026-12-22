@echo off
setlocal
where ollama >nul 2>&1
if errorlevel 1 (
  echo Install Ollama from https://ollama.com/download and open it first.
  pause
  exit /b 1
)
ollama list >nul 2>&1
if errorlevel 1 (
  echo Open Ollama and retry.
  pause
  exit /b 1
)
ollama pull qwen3.5:2b-q4_K_M
ollama pull bge-m3
if not errorlevel 1 echo Ready. Refresh CampusStudy in 15 seconds.
pause
