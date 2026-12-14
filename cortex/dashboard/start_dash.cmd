@echo off
rem C:\swarm\dashboard\start_dash.cmd -- starts the JARVIS dashboard on http://127.0.0.1:8490
rem Extra args pass through: --demo  --check  --host 100.x.y.z  --no-open
cd /d "%~dp0"
where python >nul 2>nul && (python dash_server.py %* & goto :eof)
where py >nul 2>nul && (py -3 dash_server.py %* & goto :eof)
echo Python not found. Install Python 3.10+ from python.org.
pause
