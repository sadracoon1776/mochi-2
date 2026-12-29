@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" update.py %*
) else (
  where py >nul 2>nul
  if errorlevel 1 (
    python update.py %*
  ) else (
    py -3 update.py %*
  )
)
pause
