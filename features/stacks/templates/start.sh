#!/bin/bash
# 앱은 자기 프로세스 그룹으로 띄운다 - 'sh -c ...' 와 npm 은 멈춤 신호를 자식에게 넘기지 않아 그룹 전체에 보내야 앱이 받는다
set -m
"$@" &
app=$!
set +m
# -e 는 nginx 1.19.5 부터 있다 - 모르는 버전에 넘기면 바로 끝나므로 먼저 물어본다
opt=""
nginx -v -e /dev/stderr >/dev/null 2>&1 && opt="-e /dev/stderr"
nginx $opt -c /dw/nginx.conf -g 'daemon off;' &
web=$!
# 둘 다 끝내고 모두 끝날 때까지 기다린다. 신호를 무시해도 20초 뒤에는 컨테이너를 끝낸다 (ECS 의 강제 종료는 30초)
stop_all() {
  kill -TERM -- -$app $web 2>/dev/null
  for ((i=0; i<200; i++)); do
    kill -0 -- -$app 2>/dev/null || kill -0 $web 2>/dev/null || return 0
    sleep 0.1
  done
}
trap 'stop_all; exit 0' TERM INT
wait -n
code=$?
stop_all
exit $(( code == 0 ? 1 : code ))
