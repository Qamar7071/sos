@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo Silent Signal - First time setup
 echo Python 3.11 (64-bit) is required.
echo ==============================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher not found. Install Python 3.11 from python.org and enable Add Python to PATH.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv
  if errorlevel 1 (
    echo Could not create environment. Confirm Python 3.11 is installed.
    pause
    exit /b 1
  )
)
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Package installation failed. Check internet connection and Python version.
  pause
  exit /b 1
)
echo.
echo Setup complete. Now double-click RUN.bat
pause
