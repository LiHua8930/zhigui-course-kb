@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto launch
py -3.12 -m venv .venv || goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
:launch
start "" /b powershell -NoProfile -Command "for($i=0;$i -lt 45;$i++){try{Invoke-RestMethod http://127.0.0.1:8018/api/health -TimeoutSec 1 -ErrorAction Stop | Out-Null; Start-Process http://127.0.0.1:8018/;break}catch{Start-Sleep 1}}"
.venv\Scripts\python.exe run.py serve --host 127.0.0.1 --port 8018
if not errorlevel 1 exit /b
:failed
pause
