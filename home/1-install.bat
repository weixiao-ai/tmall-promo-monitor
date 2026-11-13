@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
if not exist .venv\Scripts\python.exe (
  echo Python was not found. Install Python 3.12 from python.org first, and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ -r requirements-home.txt
if errorlevel 1 (
  echo Installing packages failed. Check the network and run this file again.
  pause
  exit /b 1
)
.venv\Scripts\python -m collector.home setup
pause
