@echo off
rem Crea dist\ArenaRecorder\ con ArenaRecorder.exe (GUI), arena_rec.exe e
rem transcode_wave.exe: la cartella si copia cosi' com'e' sul PC dello show,
rem dove non serve installare Python. Va lanciato su Windows.
cd /d "%~dp0"
py -3 --version >nul 2>&1 || (echo Python 3.11 o successivo non trovato & exit /b 1)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv || exit /b 1
.venv\Scripts\python -m pip install -q --upgrade pip
.venv\Scripts\python -m pip install -q -r requirements-win.txt pyinstaller || exit /b 1
set PI=.venv\Scripts\python -m PyInstaller --noconfirm --clean --log-level WARN --workpath build
%PI% --onedir --windowed --name ArenaRecorder --collect-all SpoutGL --collect-all cyndilib arena_rec_gui.py || exit /b 1
rem I due strumenti da riga di comando come exe singoli nella stessa cartella,
rem cosi' trovano bin\ e i preset accanto a se'.
%PI% --onefile --console --name arena_rec --collect-all SpoutGL --collect-all cyndilib --distpath dist\ArenaRecorder arena_rec.py || exit /b 1
%PI% --onefile --console --name transcode_wave --distpath dist\ArenaRecorder transcode_wave.py || exit /b 1
copy /y wave_player.json dist\ArenaRecorder\ >nul
copy /y wave_player_hevc.json dist\ArenaRecorder\ >nul
copy /y README.md dist\ArenaRecorder\ >nul
if not exist dist\ArenaRecorder\bin mkdir dist\ArenaRecorder\bin
if exist bin\ffmpeg.exe copy /y bin\ff*.exe dist\ArenaRecorder\bin\ >nul
rem Se non c'e' una copia in bin\, FFmpeg si prende dal PATH: la cartella deve
rem funzionare da sola sul PC dello show.
for %%X in (ffmpeg.exe ffprobe.exe) do if not exist dist\ArenaRecorder\bin\%%X if not "%%~$PATH:X"=="" copy /y "%%~$PATH:X" dist\ArenaRecorder\bin\ >nul
echo.
echo Fatto: dist\ArenaRecorder\
if not exist dist\ArenaRecorder\bin\ffmpeg.exe echo NOTA: copiare ffmpeg.exe e ffprobe.exe in dist\ArenaRecorder\bin\
