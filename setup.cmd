@echo off
rem Makes Skifte's own Python environment in %LOCALAPPDATA%\Skifte\venv and installs requirements.txt into it.
setlocal
set "DATA=%LOCALAPPDATA%\Skifte"
set "PY=%DATA%\venv\Scripts\python.exe"
if not exist "%PY%" (
  py -3 -m venv "%DATA%\venv" || python -m venv "%DATA%\venv" || goto failed
)
"%PY%" -c "import sys; sys.exit(sys.version_info < (3, 11))" || (
  echo Skifte needs Python 3.11 or newer.
  goto failed
)
"%PY%" -m pip install -r "%~dp0requirements.txt" || goto failed
"%PY%" "%~dp0skifte_app.py" --write-icon "%DATA%\skifte.ico" || goto failed
echo.
echo Done. Start Skifte with skifte.cmd
endlocal & exit /b 0
:failed
echo.
echo Setup did not finish - see the message above.
endlocal & exit /b 1
