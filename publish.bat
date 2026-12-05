@echo off
chcp 65001 >nul
title WinOpt · 发布到 GitHub
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo   [WinOpt] 未检测到 Python，无法运行发布脚本
  echo   请安装 Python 3.9+ 后重试
  echo.
  pause
  exit /b 1
)

echo ============================================================
echo   WinOpt 一键发布到 GitHub
echo ------------------------------------------------------------
echo   1. 自动准备 GitHub CLI（未安装会自动装，无需管理员）
echo   2. 浏览器里完成一次授权（复制验证码 -> 授权）
echo   3. 自动创建公开仓库并推送当前代码
echo ============================================================
echo.

python "%~dp0tools\publish.py" %*
set RC=%ERRORLEVEL%

echo.
if "%RC%"=="0" (
  echo   发布完成，窗口 10 秒后关闭
  timeout /t 10 >nul
) else (
  echo   发布未完成（退出码 %RC%），请查看上方提示
  pause
)
exit /b %RC%
