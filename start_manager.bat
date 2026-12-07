@echo off
rem Starts the NDeck Manager so the deck can open programs on this PC.
rem It listens on the network (port 8000), but only /api/launch/ and /api/board/ answer other devices,
rem and those calls need the deck's API key.
rem The first time, Windows asks whether Python may use the network: allow "Private networks".
rem To start it with Windows: press Win+R, type  shell:startup  and put a shortcut to this file there.
cd /d "%~dp0server"
set PY=%~dp0env\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" manage.py migrate --noinput >nul
start "" http://127.0.0.1:8000
"%PY%" manage.py runserver 0.0.0.0:8000
