@echo off
chcp 65001 >nul
title WinOpt · 系统优化与游戏加速
cd /d "%~dp0"

where pythonw >nul 2>nul
if errorlevel 1 goto NOPY

start "" pythonw "%~dp0app.py"
exit /b 0

:NOPY
where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo   [WinOpt] 未检测到 Python
  echo   请安装 Python 3.9+ ^(https://www.python.org^)
  echo   安装时务必勾选 "Add python.exe to PATH"
  echo.
  pause
  exit /b 1
)
python "%~dp0app.py"
if errorlevel 1 pause
