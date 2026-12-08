#!/bin/bash
"$@" &
# -e 는 nginx 1.19.5 부터 있다 - 모르는 버전에 넘기면 바로 끝나므로 먼저 물어본다
opt=""
nginx -v -e /dev/stderr >/dev/null 2>&1 && opt="-e /dev/stderr"
nginx $opt -c /dw/nginx.conf -g 'daemon off;' &
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT
wait -n
code=$?
kill $(jobs -p) 2>/dev/null
wait
exit $(( code == 0 ? 1 : code ))
