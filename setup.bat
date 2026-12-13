@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Process and Thread Management Simulator - setup
echo ============================================================

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3.10+ was not found. Install it from https://www.python.org/downloads/
  echo         and tick "Add python.exe to PATH" in the installer, then run setup.bat again.
  pause & exit /b 1
)

echo.
echo [1/4] Creating the Python environment...
if not exist backend\.venv ( python -m venv backend\.venv || goto :fail )

echo [2/4] Installing backend packages...
backend\.venv\Scripts\python.exe -m pip install --upgrade pip >nul
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt || goto :fail

echo [3/4] Checking the user interface...
if exist frontend\dist\index.html (
  echo       Prebuilt interface found.
) else (
  where npm >nul 2>nul
  if errorlevel 1 ( echo [ERROR] frontend\dist is missing and Node.js is not installed. Install Node.js LTS from https://nodejs.org & pause & exit /b 1 )
  pushd frontend & call npm install & call npm run build & popd
)

echo [4/4] Desktop window (Electron)...
where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install Node.js LTS, then run setup.bat again. & pause & exit /b 1
) else (
  pushd electron & call npm install & popd
)

echo.
echo Checking Ubuntu in WSL...
wsl.exe -l -q >nul 2>nul
if errorlevel 1 (
  echo [NOTE] WSL is not installed. Ubuntu mode needs it. Open PowerShell as administrator, run:
  echo            wsl --install -d Ubuntu
  echo        then restart the computer and open Ubuntu once to create your user.
) else (
  echo       WSL found. Make sure an Ubuntu distribution with python3 is installed:  wsl -d Ubuntu -e python3 --version
)

echo.
echo Setup finished. Start the simulator with run.bat.
pause
exit /b 0
:fail
echo.
echo [ERROR] Setup failed. Read the message above.
pause
exit /b 1
