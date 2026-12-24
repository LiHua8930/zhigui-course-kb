@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "ts=%ProgramFiles%\Tailscale\tailscale.exe"
if not exist "%ts%" (
  echo 请先安装 Tailscale，再双击本脚本。
  start "" https://tailscale.com/download/windows
  goto done
)
"%ts%" status >nul 2>&1 || "%ts%" up
"%ts%" status >nul 2>&1 || goto done
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8018 -State Listen -ErrorAction SilentlyContinue) {exit 0}; exit 1" || start "Course API" ".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8018 --no-access-log
curl.exe --noproxy "*" --retry 4 --retry-connrefused --retry-delay 1 --max-time 5 -fsS http://127.0.0.1:8018/api/health || goto failed
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8019 -State Listen -ErrorAction SilentlyContinue) {exit 0}; exit 1" || start "Phone login" ".venv\Scripts\python.exe" mobile_access.py
curl.exe --noproxy "*" --retry 4 --retry-connrefused --retry-delay 1 --max-time 5 -sSI http://127.0.0.1:8019/ | findstr /I "Study" >nul || goto failed
echo 手机登录同一 Tailscale 网络，打开下方 HTTPS 网址。请保持窗口开启，按 Ctrl+C 停止共享。
"%ts%" serve --https=8443 http://127.0.0.1:8019
goto done
:failed
echo 服务未响应。请在两个服务窗口分别按 Esc；仍失败请关闭旧服务窗口后重试。
:done
pause
