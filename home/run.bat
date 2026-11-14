@echo off
rem Keep this process and its dedicated Chrome open. Schedules use Beijing time.
cd /d "%~dp0"
set PYTHONUTF8=1
.venv\Scripts\python -m collector.home serve
