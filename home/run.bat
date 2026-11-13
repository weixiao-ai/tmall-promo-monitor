@echo off
rem Started by Windows Task Scheduler at 00:30, 12:00 and 20:30.
cd /d "%~dp0"
set PYTHONUTF8=1
.venv\Scripts\python -m collector.home run
