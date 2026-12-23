@echo off
rem Double-click me. Installs Rival and Nemesis for Rocket League.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set code=%errorlevel%
if not defined NO_PAUSE pause
exit /b %code%
