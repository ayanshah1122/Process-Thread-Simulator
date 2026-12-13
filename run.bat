@echo off
setlocal
cd /d "%~dp0"
if not exist backend\.venv\Scripts\python.exe ( echo Run setup.bat first. & pause & exit /b 1 )
if not exist electron\node_modules\electron ( echo The desktop window is not installed. Run setup.bat first. & pause & exit /b 1 )
cd electron
call npm start
