@echo off
cd /d "%~dp0"
if "%~1"=="" if exist "offline-kit\requirements.lock" (
  where py >nul 2>nul
  if errorlevel 1 (
    python mochi_model\bootstrap.py --offline-kit "%~dp0offline-kit"
  ) else (
    py -3.13 mochi_model\bootstrap.py --offline-kit "%~dp0offline-kit"
  )
  if errorlevel 1 echo MOCHI offline setup stopped. Check the prerequisites and message above.
  pause
  exit /b
)
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 mochi_model\bootstrap.py %*
) else (
  python mochi_model\bootstrap.py %*
)
if errorlevel 1 echo MOCHI stopped with an error. See the message above.
pause
