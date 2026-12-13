@echo off
cd /d "%~dp0"

echo Starting TCP Chat Server...
start "TCP Chat Server" cmd /k python server.py

timeout /t 1 /nobreak >nul

echo Launching Client 1 (Admin/User) and Client 2...
start "" pythonw client_gui.py
start "" pythonw client_gui.py