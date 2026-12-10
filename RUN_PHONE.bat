@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run setup.bat to install required packages.
  pause
  exit /b 1
)
call ".venv\Scripts\activate.bat"
python -m pip install -q flask requests cryptography
set PHONE=1
echo Starting Silent Signal in PHONE mode ...
echo Open the PHONE link printed below on your phone (same Wi-Fi).
python web_app.py
if errorlevel 1 pause
