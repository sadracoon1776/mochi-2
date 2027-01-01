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
if errorlevel 1 goto check_background_python
py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 goto check_background_python
py -3 mochi_model\bootstrap.py --first-run
set "MOCHI_EXIT=%errorlevel%"
goto done

:check_background_python
where python >nul 2>nul
if errorlevel 1 goto missing_python
python -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 goto missing_python
python mochi_model\bootstrap.py --first-run
set "MOCHI_EXIT=%errorlevel%"
goto done

:missing_python
if "%MOCHI_OFFLINE_LOCK%"=="1" goto missing_python_offline
if exist ".mochi-background\first-run.json" goto missing_python_offline
if not exist "%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" goto missing_python_offline
echo MOCHI requires Python 3.10 or newer.
echo Install official Python 3.13 for this user using Windows Package Manager?
echo This is an online prerequisite install. You will then choose your MOCHI setup profile.
"%SystemRoot%\System32\choice.exe" /C YN /N /M "Install Python now? [Y/N] "
if not "%errorlevel%"=="1" goto cancelled_python
"%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" install --id Python.Python.3.13 --exact --source winget --scope user --architecture x64
if errorlevel 1 goto missing_python_offline
if not exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" goto missing_python_offline
"%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -c "import sys, struct; raise SystemExit(sys.version_info[:2] != (3, 13) or struct.calcsize('P') != 8)" >nul 2>nul
if errorlevel 1 goto missing_python_offline
"%LOCALAPPDATA%\Programs\Python\Python313\python.exe" mochi_model\bootstrap.py --first-run
set "MOCHI_EXIT=%errorlevel%"
goto done

:missing_python_offline
echo A suitable Python interpreter could not be found or verified.
echo Install Python for this user from https://www.python.org/downloads/ or use the verified offline kit prerequisites.
echo Then reopen MOCHI.bat. No automatic repair download is attempted here.
set "MOCHI_EXIT=2"
goto done

:cancelled_python
echo Setup cancelled.
set "MOCHI_EXIT=0"
goto done

:background_venv
".venv\Scripts\python.exe" mochi_model\bootstrap.py --first-run
set "MOCHI_EXIT=%errorlevel%"

:done
if not "%MOCHI_EXIT%"=="0" (
    echo MOCHI stopped with an error. Check the message above.
    echo If Python is missing, use the verified offline kit prerequisites.
    if not "%MOCHI_NO_PAUSE%"=="1" pause
)
endlocal & exit /b %MOCHI_EXIT%
