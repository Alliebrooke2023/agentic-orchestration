@echo off
rem %USERPROFILE%\AISuite\jarvis2\start_voice.cmd -- starts the JARVIS voice server (8460). Extra args go through, e.g. start_voice.cmd --check
cd /d "%~dp0"
set "PY=python"
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" voice_server.py %*
