#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y python3-venv curl ca-certificates
id zhigui >/dev/null 2>&1 || useradd --system --home-dir /var/lib/zhigui --shell /usr/sbin/nologin zhigui
base=/opt/zhigui
install -d "$base/data"
install -d -o zhigui -g zhigui -m 700 /var/lib/zhigui
cp -R app web "$base/"
cp -R data/seed "$base/data/"
cat > "$base/config.yaml" <<'YAML'
paths:
  data_dir: /var/lib/zhigui
  db_file: /var/lib/zhigui/app.db
  seed_dir: data/seed
YAML
python3 -m venv "$base/venv"
grep -v '^pywebview' requirements.txt > "$base/requirements-server.txt"
"$base/venv/bin/python" -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ --only-binary=:all: -r "$base/requirements-server.txt"
cat > /etc/systemd/system/zhigui.service <<'UNIT'
[Unit]
Description=Zhigui course knowledge base
After=network.target
[Service]
User=zhigui
Group=zhigui
WorkingDirectory=/opt/zhigui
Environment=CKB_LLM_PROVIDER=extractive CKB_EMBED_PROVIDER=hash OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/zhigui/venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8018 --no-access-log
Restart=on-failure
RestartSec=5
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/zhigui
ProtectHome=true
NoNewPrivileges=true
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable zhigui.service
systemctl restart zhigui.service
for i in {1..30}; do
  if curl -fs --max-time 3 http://127.0.0.1:8018/api/health; then
    echo
    curl -fsS --max-time 5 http://127.0.0.1:8018/api/stats
    echo
    echo 'ZHIGUI_OK'
    exit 0
  fi
  sleep 1
done
journalctl -u zhigui -n 20 --no-pager
exit 1
