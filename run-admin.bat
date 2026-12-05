@echo off
chcp 65001 >nul
title WinOpt · 管理员模式
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo   [WinOpt] 未检测到 Python，请先安装 Python 3.9+ 并加入 PATH
  echo.
  pause
  exit /b 1
)

echo 正在请求管理员权限（请在 UAC 弹窗中点击"是"）...
python "%~dp0app.py" --admin
if errorlevel 1 pause
