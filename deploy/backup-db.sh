#!/usr/bin/env bash
# wizard.db 를 일관된 사본으로 만들어 압축하고 S3 에 올린다 (키 파일은 올리지 않는다 - DB 와 따로 보관한다)
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/deploy-wizard}"
DB_FILE="${DB_FILE:-$APP_DIR/data/wizard.db}"
BUCKET="${BACKUP_BUCKET:?BACKUP_BUCKET 이 필요합니다}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

# 쓰는 중에도 안전한 사본 (SQLite 온라인 백업)
"$APP_DIR/.venv/bin/python" - "$DB_FILE" "$TMP_DIR/wizard.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PY
gzip -9 "$TMP_DIR/wizard.db"
aws s3 cp --only-show-errors "$TMP_DIR/wizard.db.gz" "s3://$BUCKET/db/wizard-$STAMP.db.gz"
echo "backup ok: db/wizard-$STAMP.db.gz"
