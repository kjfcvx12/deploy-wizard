import json
import re
import shutil
import subprocess

import pytest

import features.stacks.render as render_module
from features.stacks.render import Stack_Render_Service, STACK_PORT, STACK_HEALTH_PATH
from features.stacks.scheme import Stack_Front, Stack_Proxy, Stack_Rewrite


REWRITE=Stack_Rewrite(path="src/api.js", line=1, before="http://localhost:8081")
CONFIG={"User": "app", "Cmd": ["sh", "-c", "uvicorn main:app"], "Entrypoint": None}
# start.sh 를 실제로 돌려 볼 bash - 윈도의 System32 bash 는 WSL 이라 쓰지 않는다
BASH=shutil.which("bash")
NO_BASH=BASH is None or "system32" in BASH.lower()
# 가짜 nginx - 신호를 받을 준비를 끝낸 뒤에 번호를 적는다
FAKE_NGINX="""#!/bin/bash
[ "$1" = -v ] && exit 0
trap 'kill $nap 2>/dev/null; exit 0' TERM
sleep 8 >/dev/null 2>&1 &
nap=$!
echo $$ > nginx.pid
wait $nap
"""
# start.sh 띄우기 - 앱은 이미지의 CMD 처럼 sh -c 아래에서 돈다. 둘 다 뜬 뒤 start.sh 가 trap 을 걸 틈을 둔다
DRIVE_HEAD="""PATH="$PWD:$PATH"
bash start.sh sh -c 'bash app.sh; :' &
start=$!
for ((n=0; n<100; n++)); do [ -f ready ] && [ -f nginx.pid ] && break; sleep 0.1; done
sleep 0.5
"""
DRIVE_TAIL="""
wait $start
echo "code=$? app=$(cat result 2>/dev/null)"
"""
# 멈춤 신호에 정리하고 끝나는 앱 - 정리에 시간이 걸린다. 남는 프로세스가 없게 스스로도 끝난다
POLITE_APP="""trap 'sleep 0.5; echo cleaned > result; exit 0' TERM
: > ready
for ((n=0; n<80; n++)); do sleep 0.1; done
"""
STUBBORN_APP="""trap '' TERM
: > ready
for ((n=0; n<40; n++)); do sleep 0.1; done
echo survived > result
"""


# 화면 읽기 결과 하나
def front_read(**kwargs) -> Stack_Front:
    return Stack_Front(**{"framework": "vite", **kwargs})


# 화면 폴더 만들기 - package.json 과 잠금 파일
def make_front(path, package:dict|None=None, *files:str):
    path.mkdir(parents=True, exist_ok=True)
    (path / "package.json").write_text(json.dumps(package or {}), encoding="utf-8")
    for name in files:
        (path / name).write_text("", encoding="utf-8")
    return path


# 설정에 있는 location 머리말 목록 - ^~ 는 일반 접두사와 같은 것으로 본다 (nginx 의 중복 기준)
def locations(conf:str) -> list[str]:
    return [found.replace("^~ ", "") for found in re.findall(r"location ((?:\S+ )?\S+) \{", conf)]


# location 블록 안의 줄들 (여러 줄짜리 블록)
def block(conf:str, header:str) -> list[str]:
    lines=conf.splitlines()
    start=lines.index(f"    location {header} {{") + 1
    return [line.strip() for line in lines[start:lines.index("    }", start)]]


# 접두사를 뗀 블록이 이동 주소와 쿠키 경로에 접두사를 다시 붙이는 줄
def restore(prefix:str) -> list[str]:
    return [f"proxy_redirect http://$http_host/ {prefix}/;",
            f"proxy_redirect https://$http_host/ {prefix}/;",
            f"proxy_redirect ~^/(?!/)(.*)$ {prefix}/$1;",
            f"proxy_cookie_path ~^/(.+)$ {prefix}/$1;"]


# 잠금 파일에 맞는 설치 명령을 쓴다
@pytest.mark.parametrize("files, expected", [
    (("package-lock.json",), ["RUN npm ci --include=dev", "RUN npm run build"]),
    (("yarn.lock",), ["RUN corepack enable", "RUN yarn install --frozen-lockfile", "RUN yarn run build"]),
    (("pnpm-lock.yaml",), ["RUN corepack enable", "RUN pnpm install --frozen-lockfile", "RUN pnpm run build"]),
    ((), ["RUN npm install --include=dev", "RUN npm run build"]),
])
def test_stack_front_dockerfile_install(tmp_path, files, expected):
    make_front(tmp_path, None, *files)
    lines=Stack_Render_Service.services_stack_front_dockerfile(tmp_path, front_read()).splitlines()

    positions=[lines.index(line) for line in expected]
    assert positions == sorted(positions)
    assert ("RUN corepack enable" in lines) == ("RUN corepack enable" in expected)
    assert "RUN mkdir -p /dw-out && cp -r dist/. /dw-out/" in lines


# 빌드 변수는 빌드 줄 앞에 들어간다
def test_stack_front_dockerfile_build_vars_before_build(tmp_path):
    make_front(tmp_path)
    text=Stack_Render_Service.services_stack_front_dockerfile(tmp_path, front_read(build_vars=["VITE_API_URL"]))

    assert text.index("ENV VITE_API_URL=/api\n") < text.index("RUN npm run build")


# "N 이상"은 22 까지 올리고, 고정한 버전은 그 버전을 쓴다
@pytest.mark.parametrize("node, version", [
    (">=18", "22"),
    (">=20", "22"),
    (">= 18.17.0", "22"),
    (">20", "22"),
    (">=24", "24"),
    (">=8", "22"),
    ("18.x", "18"),
    ("^18", "18"),
    ("~20.1", "20"),
    ("20", "20"),
    ("v20.11.1", "20"),
    (">=18 <23", "22"),
    (">=18 <=22", "22"),
    (">=18 <21", "18"),
    (">=18.0.0 <22.0.0", "18"),
    (">=18 <=20", "18"),
    ("18.x || 20.x", "20"),
    ("^20.19.0 || >=22.12.0", "22"),
    ("^18.17 || >=20", "22"),
])
def test_stack_node_version_range(tmp_path, node, version):
    make_front(tmp_path, {"engines": {"node": node}})

    assert Stack_Render_Service.services_stack_node_version(tmp_path) == version


# engines.node 가 없거나 이상하면 22 - 값의 다른 글자는 Dockerfile 에 들어가지 않는다
@pytest.mark.parametrize("package, version", [
    ({"engines": {"node": "18.x"}}, "18"),
    ({}, "22"),
    ({"engines": "20"}, "22"),
    ({"engines": {"node": "lts/*"}}, "22"),
    ({"engines": {"node": "18\nRUN evil"}}, "18"),
    ({"engines": {"node": "١٨"}}, "22"),
])
def test_stack_front_dockerfile_node_version(tmp_path, package, version):
    make_front(tmp_path, package)
    text=Stack_Render_Service.services_stack_front_dockerfile(tmp_path, front_read())

    assert f"FROM node:{version}-slim\n" in text
    assert "evil" not in text


# 이름에 다른 글자가 있는 빌드 변수는 Dockerfile 에 넣지 않는다
@pytest.mark.parametrize("name", ["", "A B", "VITE_API\nRUN evil", "VITE_API\n", "VITE_API=x", "VITE_API$X", "VITE_한글"])
def test_stack_front_dockerfile_rejects_bad_var(tmp_path, name):
    make_front(tmp_path)

    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_front_dockerfile(tmp_path, front_read(build_vars=[name]))


# 화면 폴더 밖을 가리키거나 다른 글자가 있는 결과 폴더는 거절한다
@pytest.mark.parametrize("out_dir", ["", ".", "..", "../x", "/etc", "dist\nRUN evil", "dist;rm", "dist $(id)", "-r"])
def test_stack_front_dockerfile_rejects_bad_out_dir(tmp_path, out_dir):
    make_front(tmp_path)

    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_front_dockerfile(tmp_path, front_read(out_dir=out_dir))


# 상태 확인 경로는 허용 글자만, 아니면 "/"
@pytest.mark.parametrize("path, expected", [
    ("/health", "/health"),
    ("/api/v1/health-check_1.json", "/api/v1/health-check_1.json"),
    ("/", "/"),
    ("health", "/"),
    ("", "/"),
    ("/x; } server {", "/"),
    ("/health\n", "/"),
    ("/health$host", "/"),
    ("/a b", "/"),
    ("/a#b", "/"),
    (None, "/"),
])
def test_stack_health_path(path, expected):
    assert Stack_Render_Service.services_stack_health_path(path) == expected


# 기본 설정 - 공개 포트, 상태 확인, /api 전달, 화면 파일
def test_stack_nginx_conf_default():
    conf=Stack_Render_Service.services_stack_nginx_conf(front_read(rewrites=[REWRITE]), 8000, "/health")

    assert STACK_PORT == 18080 and STACK_HEALTH_PATH == "/__dw_health"
    assert "listen 18080;" in conf
    assert "location = /__dw_health { proxy_pass http://127.0.0.1:8000/health; }" in conf
    assert block(conf, "/api/") == ["proxy_pass http://127.0.0.1:8000/;", *restore("/api")]
    assert block(conf, "= /api") == ["proxy_pass http://127.0.0.1:8000/;", *restore("/api")]
    # //다른호스트 로 가는 이동은 건드리지 않는다
    assert "~^/(.*)$" not in conf
    assert "location = / " not in conf
    assert "location / { try_files $uri $uri/index.html /index.html; }" in conf
    assert "map " not in conf
    assert conf.count("{") == conf.count("}")


# 이상한 상태 확인 경로는 설정에 들어가지 않는다
def test_stack_nginx_conf_health_injection():
    conf=Stack_Render_Service.services_stack_nginx_conf(front_read(build_vars=["VITE_API_URL"]), 8000, "/x; } server {")

    assert conf.count("server {") == 1
    assert "location = /__dw_health { proxy_pass http://127.0.0.1:8000/; }" in conf


# 중계만 있으면 /api 블록을 넣지 않고 같은 접두사를 넘긴다
def test_stack_nginx_conf_proxy_only():
    read=front_read(proxy=[Stack_Proxy(prefix="/users")])
    conf=Stack_Render_Service.services_stack_nginx_conf(read, 8000, "/")

    assert "location /api/" not in conf
    assert "location = /api " not in conf
    assert "location ^~ /users {" in conf
    assert block(conf, "^~ /users") == ["proxy_pass http://127.0.0.1:8000;"]
    assert "rewrite" not in conf


# strip 이면 접두사를 떼고 넘긴다
def test_stack_nginx_conf_proxy_strip():
    read=front_read(proxy=[Stack_Proxy(prefix="/api", strip=True), Stack_Proxy(prefix="/v1.0", strip=True)])
    conf=Stack_Render_Service.services_stack_nginx_conf(read, 8000, "/")

    assert "rewrite ^/api/?(.*)$ /$1 break;" in conf
    assert r"rewrite ^/v1\.0/?(.*)$ /$1 break;" in conf


# 중계만 있는 앱의 /api 떼기도 이동 주소와 쿠키 경로에 접두사를 다시 붙인다
@pytest.mark.parametrize("prefix, shown", [("/api", "/api"), ("/api/", "/api"), ("/svc/v1/", "/svc/v1")])
def test_stack_nginx_conf_proxy_strip_restores_prefix(prefix, shown):
    conf=Stack_Render_Service.services_stack_nginx_conf(front_read(proxy=[Stack_Proxy(prefix=prefix, strip=True)]),
                                                        8000, "/")

    lines=block(conf, f"^~ {prefix}")
    assert lines[0].startswith("rewrite ^") and lines[1] == "proxy_pass http://127.0.0.1:8000;"
    assert lines[2:] == restore(shown)


# Vite 는 먼저 맞은 규칙을 쓰므로, 앞 접두사로 시작하는 뒤 규칙은 넣지 않는다
def test_stack_nginx_conf_drops_dead_rules():
    read=front_read(proxy=[Stack_Proxy(prefix="/a/b"), Stack_Proxy(prefix="/a"), Stack_Proxy(prefix="/a/c", strip=True),
                           Stack_Proxy(prefix="/abc"), Stack_Proxy(prefix="/z"), Stack_Proxy(prefix="/z")])
    conf=Stack_Render_Service.services_stack_nginx_conf(read, 8000, "/")

    assert locations(conf) == ["= /__dw_health", "/a/b", "/a", "/z", "/"]


# /api 를 넣는 배포에서 /api 를 떼는 중계는 기본 블록과 같으니 뺀다 - 뒤의 죽은 규칙도 살아나지 않는다
@pytest.mark.parametrize("prefix", ["/api", "/api/"])
def test_stack_nginx_conf_api_strip_is_not_duplicated(prefix):
    read=front_read(build_vars=["VITE_API_URL"],
                    proxy=[Stack_Proxy(prefix=prefix, strip=True), Stack_Proxy(prefix="/api/v1", strip=True),
                           Stack_Proxy(prefix="/auth")])
    conf=Stack_Render_Service.services_stack_nginx_conf(read, 8000, "/")

    found=locations(conf)
    assert found == ["= /__dw_health", "/api/", "= /api", "/auth", "/"]
    assert len(found) == len(set(found))


# /api 를 넣는데 /api/ 를 그대로 넘기는 중계가 있으면 만들지 않는다
def test_stack_nginx_conf_api_pass_collision():
    read=front_read(rewrites=[REWRITE], proxy=[Stack_Proxy(prefix="/api/")])

    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_nginx_conf(read, 8000, "/")


# 접두사는 렌더러에서도 검사한다
@pytest.mark.parametrize("prefix", ["", "/", "api", "/a b", "/a;", "/a {", "/a\n", "/a$x", "/a/../b", "//a"])
def test_stack_nginx_conf_rejects_bad_prefix(prefix):
    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_nginx_conf(front_read(proxy=[Stack_Proxy(prefix=prefix)]), 8000, "/")


# CRA 의 proxy 는 화면 요청(text/html)이 아니면 백엔드로 넘긴다
def test_stack_nginx_conf_cra_proxy():
    conf=Stack_Render_Service.services_stack_nginx_conf(front_read(framework="cra", cra_proxy=True), 5000, "/")

    assert 'map "$request_method:$http_accept" $dw_spa { default 0; "~^(GET|HEAD):.*text/html" 1; }' in conf
    assert conf.index("map ") < conf.index("server {")
    assert "location = /index.html { }" in conf
    assert "location / { try_files $uri @dw_other; }" in conf
    assert "location @dw_other { if ($dw_spa) { rewrite ^ /index.html last; } proxy_pass http://127.0.0.1:5000; }" in conf
    assert "$uri/index.html" not in conf
    assert "location /api/" not in conf
    # "/" 는 Accept 와 상관없이 화면 - GET·HEAD 가 아니면(405) 백엔드로
    assert block(conf, "= /") == ["error_page 405 = @dw_other;", "try_files /index.html =404;"]
    assert len(locations(conf)) == len(set(locations(conf)))


# 백엔드 포트가 공개 포트와 같으면 함께 배포할 수 없다
def test_stack_nginx_conf_port_taken():
    with pytest.raises(ValueError, match="백엔드가 18080 포트를 써서 함께 배포할 수 없어요"):
        Stack_Render_Service.services_stack_nginx_conf(front_read(), 18080, "/")


# 포트가 아닌 값은 설정에 넣지 않는다
@pytest.mark.parametrize("port", [0, 70000, None, "8000; }", True])
def test_stack_nginx_conf_rejects_bad_port(port):
    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_nginx_conf(front_read(), port, "/")


# 합치기 - 백엔드 이미지의 사용자와 시작 명령을 이어받는다
def test_stack_final_dockerfile():
    lines=Stack_Render_Service.services_stack_final_dockerfile("back", "front", CONFIG).splitlines()

    expected=["FROM back", "USER root",
              "RUN (command -v apt-get >/dev/null && apt-get update && apt-get install -y --no-install-recommends nginx "
              "&& rm -rf /var/lib/apt/lists/*) || apk add --no-cache nginx bash",
              "COPY --from=front /dw-out /dw/www", "COPY nginx.conf start.sh /dw/", "USER app",
              'ENTRYPOINT ["/bin/bash","/dw/start.sh"]', 'CMD ["sh","-c","uvicorn main:app"]']
    assert [line for line in lines if not line.startswith("#")] == expected


# 원래 ENTRYPOINT 는 CMD 앞에 붙는다
def test_stack_final_dockerfile_keeps_entrypoint():
    config={"User": "node", "Entrypoint": ["docker-entrypoint.sh"], "Cmd": ["node", "x.js"]}
    text=Stack_Render_Service.services_stack_final_dockerfile("deploy-wizard-3-back:ab0179c",
                                                             "deploy-wizard-3-front:ab0179c", config)

    assert 'CMD ["docker-entrypoint.sh","node","x.js"]' in text


# 사용자가 비어 있으면 root 그대로
@pytest.mark.parametrize("user", ["", None])
def test_stack_final_dockerfile_empty_user(user):
    text=Stack_Render_Service.services_stack_final_dockerfile("back", "front", {**CONFIG, "User": user})

    assert [line for line in text.splitlines() if line.startswith("USER")] == ["USER root"]


# 시작 명령의 줄바꿈은 JSON 안에 남아 새 줄이 되지 않는다
def test_stack_final_dockerfile_command_newline_stays_in_json():
    config={"User": "1000:1000", "Entrypoint": None, "Cmd": ["sh", "-c", "a\nRUN evil"]}
    text=Stack_Render_Service.services_stack_final_dockerfile("back", "front", config)

    assert "USER 1000:1000\n" in text
    assert not any(line.startswith("RUN evil") for line in text.splitlines())


# 시작 명령이 없거나 이상한 값이면 만들지 않는다
@pytest.mark.parametrize("back_tag, front_tag, config", [
    ("back", "front", {"User": "app", "Cmd": None, "Entrypoint": None}),
    ("back", "front", {"User": "app", "Cmd": [], "Entrypoint": []}),
    ("back", "front", {"User": "app", "Cmd": "node x.js"}),
    ("back", "front", {"User": "app", "Cmd": ["node", 1]}),
    ("back", "front", {**CONFIG, "User": "app\nRUN evil"}),
    ("back", "front", {**CONFIG, "User": "app\n"}),
    ("back\nRUN evil", "front", CONFIG),
    ("back", "front /etc", CONFIG),
])
def test_stack_final_dockerfile_rejects(back_tag, front_tag, config):
    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_final_dockerfile(back_tag, front_tag, config)


# 빌드 폴더에 쓰는 파일은 모두 LF - 템플릿이 CRLF 로 체크아웃돼 있어도
def test_stack_write_files_use_lf(tmp_path, monkeypatch):
    templates=tmp_path / "templates"
    templates.mkdir()
    source=(render_module.TEMPLATE_DIR / "start.sh").read_text(encoding="utf-8")
    (templates / "start.sh").write_bytes(source.replace("\n", "\r\n").encode("utf-8"))
    monkeypatch.setattr(render_module, "TEMPLATE_DIR", templates)

    workspace=tmp_path / "work"
    make_front(workspace / "front", None, "package-lock.json")
    read=front_read(build_vars=["VITE_API_URL"])

    front_dir=Stack_Render_Service.services_stack_write_front(workspace, read)
    final_dir=Stack_Render_Service.services_stack_write_final(workspace, read, 8000, "/health", "back", "front", CONFIG)

    assert front_dir == workspace / "front"
    assert final_dir == workspace / "final"
    assert sorted(path.name for path in final_dir.iterdir()) == ["Dockerfile", "nginx.conf", "start.sh"]
    for path in (front_dir / "Dockerfile", *final_dir.iterdir()):
        content=path.read_bytes()
        assert content and b"\r" not in content
    assert (final_dir / "start.sh").read_bytes().startswith(b"#!/bin/bash\n")


# 시작 스크립트 - 둘 중 하나가 죽으면 컨테이너가 끝난다
def test_stack_start_script():
    script=(render_module.TEMPLATE_DIR / "start.sh").read_text(encoding="utf-8")

    # -e 는 nginx 1.19.5 부터라, 알아듣는 버전에만 넘긴다
    assert 'nginx -v -e /dev/stderr >/dev/null 2>&1 && opt="-e /dev/stderr"' in script
    assert "nginx $opt -c /dw/nginx.conf -g 'daemon off;' &" in script
    assert "nginx -e " not in script
    assert "wait -n" in script
    assert "exit $(( code == 0 ? 1 : code ))" in script


# start.sh 를 가짜 nginx 와 함께 실제 bash 로 돌린다 -> 마지막 줄 (종료 코드와 앱이 남긴 것)
def run_start_script(tmp_path, app:str, action:str, stop_ticks:int=200) -> str:
    script=(render_module.TEMPLATE_DIR / "start.sh").read_text(encoding="utf-8")
    files={"start.sh": script.replace("i<200", f"i<{stop_ticks}"), "nginx": FAKE_NGINX, "app.sh": app,
           "drive.sh": DRIVE_HEAD + action + DRIVE_TAIL}
    for name, text in files.items():
        Stack_Render_Service.services_stack_write_text(tmp_path / name, text)
    (tmp_path / "nginx").chmod(0o755)

    done=subprocess.run([BASH, "drive.sh"], cwd=tmp_path, capture_output=True, text=True, timeout=40)
    return done.stdout.strip().splitlines()[-1]


# docker stop·ECS 의 멈춤 신호는 sh -c 아래의 앱까지 가고, 앱이 정리를 마칠 때까지 기다린 뒤 0 으로 끝난다
@pytest.mark.skipif(NO_BASH, reason="bash 가 없어요")
def test_stack_start_script_forwards_stop_to_app(tmp_path):
    assert run_start_script(tmp_path, POLITE_APP, "kill -TERM $start") == "code=0 app=cleaned"


# nginx 가 죽으면 앱도 멈춤 신호를 받고, 컨테이너는 실패로 끝난다
@pytest.mark.skipif(NO_BASH, reason="bash 가 없어요")
def test_stack_start_script_stops_app_when_nginx_dies(tmp_path):
    result=run_start_script(tmp_path, POLITE_APP, "kill -KILL $(cat nginx.pid)")

    assert result.endswith("app=cleaned") and not result.startswith("code=0 ")


# 멈춤 신호를 무시하는 앱이 있어도 기다리는 시간이 지나면 끝난다
@pytest.mark.skipif(NO_BASH, reason="bash 가 없어요")
def test_stack_start_script_does_not_hang_on_stubborn_app(tmp_path):
    result=run_start_script(tmp_path, STUBBORN_APP, "kill -KILL $(cat nginx.pid)", stop_ticks=5)

    assert result.endswith("app=") and not result.startswith("code=0 ")


# 만들 수 없으면 파일을 하나도 남기지 않는다
def test_stack_write_final_leaves_nothing_on_error(tmp_path):
    with pytest.raises(ValueError):
        Stack_Render_Service.services_stack_write_final(tmp_path, front_read(), 18080, "/", "back", "front", CONFIG)

    assert not (tmp_path / "final").exists()
