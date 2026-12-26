@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\voice-ai-automation\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" start.py --text
if errorlevel 1 pause
