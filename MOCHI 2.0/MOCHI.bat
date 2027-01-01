@echo off
setlocal
cd /d "%~dp0" || exit /b 2
if "%~1"=="" if exist "offline-kit\requirements.lock" goto offline_kit
if "%~1"=="" goto background_native
if exist ".venv\Scripts\python.exe" goto launch_venv
where py >nul 2>nul
if errorlevel 1 goto launch_python
py -3 mochi_model\bootstrap.py %*
set "MOCHI_EXIT=%errorlevel%"
goto done

:launch_python
python mochi_model\bootstrap.py %*
set "MOCHI_EXIT=%errorlevel%"
goto done

:launch_venv
".venv\Scripts\python.exe" mochi_model\bootstrap.py %*
set "MOCHI_EXIT=%errorlevel%"
goto done

:offline_kit
if exist ".venv\Scripts\python.exe" goto offline_venv
where py >nul 2>nul
if errorlevel 1 goto offline_python
py -3.13 mochi_model\bootstrap.py --offline-kit "%~dp0offline-kit" --background
set "MOCHI_EXIT=%errorlevel%"
goto done

:offline_python
python mochi_model\bootstrap.py --offline-kit "%~dp0offline-kit" --background
set "MOCHI_EXIT=%errorlevel%"
goto done

:offline_venv
".venv\Scripts\python.exe" mochi_model\bootstrap.py --offline-kit "%~dp0offline-kit" --background
set "MOCHI_EXIT=%errorlevel%"
goto done

:background_native
if exist ".venv\Scripts\python.exe" goto background_venv
where py >nul 2>nul
if errorlevel 1 goto background_python
py -3 mochi_model\bootstrap.py --offline --background
set "MOCHI_EXIT=%errorlevel%"
goto done

:background_python
python mochi_model\bootstrap.py --offline --background
set "MOCHI_EXIT=%errorlevel%"
goto done

:background_venv
".venv\Scripts\python.exe" mochi_model\bootstrap.py --offline --background
set "MOCHI_EXIT=%errorlevel%"

:done
if not "%MOCHI_EXIT%"=="0" (
    echo MOCHI stopped with an error. Check the message above.
    echo If Python is missing, use the verified offline kit prerequisites.
    if not "%MOCHI_NO_PAUSE%"=="1" pause
)
endlocal & exit /b %MOCHI_EXIT%
