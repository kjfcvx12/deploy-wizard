#!/bin/bash
"$@" &
nginx -e /dev/stderr -c /dw/nginx.conf -g 'daemon off;' &
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT
wait -n
code=$?
kill $(jobs -p) 2>/dev/null
wait
exit $(( code == 0 ? 1 : code ))
