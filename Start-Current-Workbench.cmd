@echo off
cd /d "%~dp0"
title Creator Workbench
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch_workbench.py" %*
  goto finished
)
py -3 -c "import sys" >nul 2>nul
if %errorlevel% equ 0 (
  py -3 launch_workbench.py %*
) else (
  python launch_workbench.py %*
)
:finished
if errorlevel 1 (
  echo.
  echo Startup failed. Please keep this window and report the error above.
  pause
  exit /b 1
)
