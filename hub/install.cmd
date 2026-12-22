@echo off
rem Digonto Sync hub - Windows installer: double-click this file.
rem To remove the hub: install.cmd remove
powershell -NoProfile -ExecutionPolicy Bypass -Command "& ([scriptblock]::Create((Invoke-WebRequest -UseBasicParsing 'https://github.com/digontodev/digonto-sync/releases/latest/download/install.ps1').Content)) %1"
echo.
pause
