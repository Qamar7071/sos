@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run setup.bat to install required packages.
  pause
  exit /b 1
)
call ".venv\Scripts\activate.bat"
python -m pip install -q flask requests
echo Starting Silent Signal dashboard at http://127.0.0.1:5000 ...
python web_app.py
if errorlevel 1 pause
