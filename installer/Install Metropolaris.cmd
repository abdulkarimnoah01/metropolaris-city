@echo off
rem Double-click to install or update Metropolaris for every Houdini 22 on this PC.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
