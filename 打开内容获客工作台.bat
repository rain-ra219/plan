@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-acquisition-preview.ps1"
if errorlevel 1 (
  echo.
  echo 启动未完成，请查看上方错误和 test_outputs\acquisition-preview-logs 日志。
  pause
  exit /b 1
)
start "" "http://127.0.0.1:3112/admin?view=acquisition"
