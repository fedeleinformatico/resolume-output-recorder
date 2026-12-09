@echo off
rem Crea l'ambiente Python locale (.venv) e installa le librerie.
rem Non tocca Resolume ne' il Python di sistema.
cd /d "%~dp0"
py -3 --version >nul 2>&1 || (echo Python 3.11 o successivo non trovato: installarlo da python.org & pause & exit /b 1)
py -3 -m venv .venv || (pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements-win.txt || (pause & exit /b 1)
if exist bin\ffmpeg.exe goto ok
where ffmpeg >nul 2>&1 && goto ok
echo.
echo ATTENZIONE: ffmpeg non trovato. Copiare ffmpeg.exe e ffprobe.exe nella cartella bin\
echo oppure installarlo con: winget install Gyan.FFmpeg
:ok
echo.
echo Fatto. Avviare ArenaRecorder.bat
pause
