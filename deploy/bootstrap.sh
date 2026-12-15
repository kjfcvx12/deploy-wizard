#!/usr/bin/env bash
# EC2(Amazon Linux 2023, x86)에서 루트로 한 번 실행한다. 비밀값은 인자·로그에 쓰지 않는다
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/kjfcvx12/deploy-wizard.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
APP_DIR=/opt/deploy-wizard
CONF_DIR=/etc/deploy-wizard

if [ "$(id -u)" -ne 0 ]; then
  echo "root 로 실행하세요 (sudo)" >&2
  exit 1
fi

# 기본 패키지 (Docker, git, Node 22 - Vite 가 Node 20.19 이상을 요구, Python)
dnf install -y docker git nodejs22 nodejs22-npm python3.12 python3.12-pip
# 기본 node 를 22 로 (alternatives 가 18 을 가리킨다)
alternatives --set node /usr/bin/node-22
systemctl enable --now docker

# 전용 사용자 (docker 그룹)
id dwizard >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/dwizard --shell /sbin/nologin dwizard
usermod -aG docker dwizard

# Caddy (공식 정적 바이너리)
if ! command -v caddy >/dev/null 2>&1; then
  curl -fsSL "https://caddyserver.com/api/download?os=linux&arch=amd64" -o /usr/local/bin/caddy
  chmod 755 /usr/local/bin/caddy
fi
id caddy >/dev/null 2>&1 || useradd --system --home-dir /var/lib/caddy --create-home --shell /sbin/nologin caddy
mkdir -p /etc/caddy
cat > /etc/systemd/system/caddy.service <<'UNIT'
[Unit]
Description=Caddy
After=network-online.target
Wants=network-online.target

[Service]
User=caddy
Group=caddy
ExecStart=/usr/local/bin/caddy run --environ --config /etc/caddy/Caddyfile
ExecReload=/usr/local/bin/caddy reload --config /etc/caddy/Caddyfile
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=always

[Install]
WantedBy=multi-user.target
UNIT

# 레포 (이미 있으면 갱신)
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch origin "$REPO_BRANCH"
  git -C "$APP_DIR" checkout "$REPO_BRANCH"
  git -C "$APP_DIR" pull --ff-only origin "$REPO_BRANCH"
else
  git clone --branch "$REPO_BRANCH" "$REPO_URL" "$APP_DIR"
fi

# 파이썬 환경과 화면 빌드
python3.12 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"
(cd "$APP_DIR" && npm ci && npm run build)

# 데이터 폴더, 토큰 폴더 (토큰 파일은 사람이 직접 둔다: 0600)
mkdir -p "$APP_DIR/data" "$CONF_DIR"
chmod 700 "$CONF_DIR"
chown -R dwizard:dwizard "$APP_DIR"

# 설정 파일 설치
cp "$APP_DIR/deploy/Caddyfile" /etc/caddy/Caddyfile
cp "$APP_DIR/deploy/deploy-wizard.service" /etc/systemd/system/deploy-wizard.service
install -m 755 "$APP_DIR/deploy/duckdns-update.sh" /usr/local/bin/duckdns-update.sh
install -m 755 "$APP_DIR/deploy/backup-db.sh" /usr/local/bin/backup-db.sh
cp "$APP_DIR/deploy/deploy-wizard-backup.service" "$APP_DIR/deploy/deploy-wizard-backup.timer" /etc/systemd/system/

cat > /etc/systemd/system/duckdns-update.service <<'UNIT'
[Unit]
Description=DuckDNS update

[Service]
Type=oneshot
ExecStart=/usr/local/bin/duckdns-update.sh
UNIT
cat > /etc/systemd/system/duckdns-update.timer <<'UNIT'
[Unit]
Description=DuckDNS update every 5 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable caddy deploy-wizard
# DuckDNS 타이머는 토큰 파일이 있을 때만 켠다
if [ -f "$CONF_DIR/duckdns.token" ]; then
  chmod 600 "$CONF_DIR/duckdns.token"
  systemctl enable --now duckdns-update.timer
else
  echo "토큰 파일($CONF_DIR/duckdns.token, 0600)을 둔 뒤 'systemctl enable --now duckdns-update.timer' 를 실행하세요"
fi
# DB 백업 타이머는 버킷 이름 파일(BACKUP_BUCKET=...)이 있을 때만 켠다 (스택 출력 BackupBucketName)
if [ -f "$CONF_DIR/backup.env" ]; then
  chmod 600 "$CONF_DIR/backup.env"
  systemctl enable --now deploy-wizard-backup.timer
else
  echo "$CONF_DIR/backup.env 에 BACKUP_BUCKET=<스택 출력 BackupBucketName> 을 적은 뒤 'systemctl enable --now deploy-wizard-backup.timer' 를 실행하세요"
fi
echo "다음: $APP_DIR/.env 를 작성하고 check_prod_ready.py 통과 후 'systemctl start caddy deploy-wizard'"
