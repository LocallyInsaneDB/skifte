@echo off
rem skifte - groups of apps on one screen with a switch hotkey, an activity island, and saved startup layouts.
rem "skifte" opens the window (it then lives in the tray); "skifte <command>" runs skifte.py (try "skifte help").
rem Its Python is %LOCALAPPDATA%\Skifte\venv, made by setup.cmd.
setlocal
set "VENV=%LOCALAPPDATA%\Skifte\venv\Scripts"
if not exist "%VENV%\python.exe" (
  echo Run setup.cmd first.
  endlocal & exit /b 1
)
if "%~1"=="" (
  start "" "%VENV%\pythonw.exe" "%~dp0skifte_app.py"
  endlocal & exit /b 0
)
"%VENV%\python.exe" "%~dp0skifte.py" %*
endlocal & exit /b %ERRORLEVEL%
