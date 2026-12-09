@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (echo Lanciare prima install_win.bat & pause & exit /b 1)
start "" .venv\Scripts\pythonw.exe arena_rec_gui.py
