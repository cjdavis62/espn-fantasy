@echo off
rem Opens the fantasy report control page in your browser. Close this window to stop it.
cd /d "%~dp0"
python -m fantasy_report app
if errorlevel 1 pause
