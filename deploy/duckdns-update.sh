#!/usr/bin/env bash
# DuckDNS 에 현재 공인 IP 를 알린다 (토큰은 파일에서만 읽고 출력하지 않는다)
set -euo pipefail

DOMAIN_NAME="${DUCKDNS_DOMAIN:-deploy-wizard}"
TOKEN_FILE="${DUCKDNS_TOKEN_FILE:-/etc/deploy-wizard/duckdns.token}"

TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
# ip= 를 비우면 DuckDNS 가 요청 보낸 주소를 쓴다. 토큰은 설정 파일(stdin)로 넘겨 명령줄에 남기지 않는다
RESULT="$(printf 'url = "https://www.duckdns.org/update?domains=%s&token=%s&ip="\n' "$DOMAIN_NAME" "$TOKEN" | curl -s -K -)"
if [ "$RESULT" != "OK" ]; then
  echo "DuckDNS update failed" >&2
  exit 1
fi
