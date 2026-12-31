@echo off
setlocal
cd /d "%~dp0" || exit /b 2
if exist ".venv\Scripts\python.exe" goto update_venv
where py >nul 2>nul
if errorlevel 1 goto update_python
py -3 update.py %*
set "MOCHI_EXIT=%errorlevel%"
goto done

:update_python
python update.py %*
set "MOCHI_EXIT=%errorlevel%"
goto done

:update_venv
".venv\Scripts\python.exe" update.py %*
set "MOCHI_EXIT=%errorlevel%"

:done
if not "%MOCHI_EXIT%"=="0" echo MOCHI update stopped with an error. Check the message above.
if not "%MOCHI_NO_PAUSE%"=="1" pause
endlocal & exit /b %MOCHI_EXIT%
