@echo off
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
set "APP=%ROOT%src\main.py"

if not exist "%PY%" (
  echo Python virtual environment was not found:
  echo %PY%
  pause
  exit /b 1
)

"%PY%" "%APP%"

if errorlevel 1 (
  echo.
  echo App failed to start. Please send the error above to the developer.
  pause
)

