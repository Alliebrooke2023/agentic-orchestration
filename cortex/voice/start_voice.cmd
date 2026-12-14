@echo off
rem %USERPROFILE%\AISuite\jarvis2\start_voice.cmd -- starts the JARVIS voice server (8460). Extra args go through, e.g. start_voice.cmd --check
cd /d "%~dp0"
set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist ".voice-venv\Scripts\python.exe" set "PY=.voice-venv\Scripts\python.exe"
if not defined PY (python --version >nul 2>nul && set "PY=python")
if not defined PY (py -3 --version >nul 2>nul && set "PY=py -3")
if not defined PY (echo No Python found. Run install_voice.ps1 first, it sets one up. & pause & exit /b 1)
if "%PY%"=="py -3" (py -3 voice_server.py %*) else ("%PY%" voice_server.py %*)
