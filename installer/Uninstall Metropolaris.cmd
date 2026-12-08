@echo off
rem Double-click to remove Metropolaris (your scenes are not touched).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall %*
