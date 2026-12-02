@echo off
cd /d "%~dp0"
powershell -NoProfile -File "scripts\start-personal-shop-preview.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "http://127.0.0.1:3110/admin?view=personalShop"
