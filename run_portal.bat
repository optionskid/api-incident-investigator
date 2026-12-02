@echo off
cd /d "%~dp0"
echo Installing Python packages needed for this local demo...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Check the message above.
  pause
  exit /b 1
)
echo Starting Black Friday API Incident Investigator (synthetic enterprise case)...
python dashboard.py
pause
