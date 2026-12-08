import os
import re
import sys
import json
import time
import uuid
import shutil
import asyncio
import tempfile
import http.client
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
FIXTURE=ROOT / "tests" / "fixtures" / "fullstack_app"
# Node 백엔드 - 화면은 위 시험 앱의 것을 같이 쓴다
NODE_BACKEND=ROOT / "tests" / "fixtures" / "fullstack_node_backend"
sys.path.insert(0, str(ROOT))

# 설정을 읽기 전에 작업 폴더를 모두 임시 폴더로 돌린다 - 실제 data/ 와 .env 는 건드리지 않고 LLM 은 끈다
WORK=Path(tempfile.mkdtemp(prefix="dw-stackcheck-"))
os.environ.update({
    "WORK_DIR": str(WORK / "work"),
    "CACHE_DIR": str(WORK / "cache"),
    "DOCKER_AUTH_DIR": str(WORK / "docker-auth"),
    "DB_URL": f"sqlite+aiosqlite:///{(WORK / 'unused.db').as_posix()}",
    "LLM_ENABLED": "false",
    "ANTHROPIC_API_KEY": "",
    "GEMINI_API_KEY": "",
})
os.chdir(WORK)

from shared.proc import proc_run, Proc_Error

from features.builds.services import Build_Service
from features.dockerfiles.services import Dockerfile_Service
from features.repos.services import Repo_Service
from features.stacks.render import Stack_Render_Service, STACK_PORT, STACK_HEALTH_PATH
from features.stacks.scheme import Stack_Front, Stack_Proxy
from features.stacks.services import Stack_Service

# 시험 앱(tests/fixtures/fullstack_app, Node 백엔드는 fullstack_node_backend)으로 합친 이미지를 내 PC 에서 만들어 확인한다 (M8). 요금 없음, AWS 를 부르지 않고 이미지를 올리지도 않는다
# 만드는 컨테이너·네트워크·이미지는 모두 dw-stackcheck- 로 시작하고, 끝나면 이 실행이 만든 것만 지운다 (받아 온 기본 이미지와 빌드 캐시는 남는다)
# Docker Desktop 이 켜져 있어야 한다. 하나라도 FAIL 이면 exit 1
#
# python scripts/stack_local_check.py

RUN=f"dw-stackcheck-{uuid.uuid4().hex[:8]}"
NETWORK=f"{RUN}-net"
DB_IMAGE="postgres:16-alpine"
HTML={"Accept": "text/html,application/xhtml+xml"}
ANY={"Accept": "*/*"}
JSON_BODY={"Content-Type": "application/json", "Accept": "application/json"}

# 이 실행이 만든 것 - 정리할 때 이것만 지운다
CREATED:dict[str, list[str]]={"container": [], "network": [], "image": []}
RESULTS:list[bool]=[]


# 항목 하나의 결과 출력
def check(name:str, ok:bool, detail:object="") -> bool:
    RESULTS.append(bool(ok))
    print(f"OK    {name}" if ok else f"FAIL  {name}  ({str(detail)[:600]})", flush=True)
    return bool(ok)


# docker 명령 하나
def docker(*args:str, timeout:int=120, env:dict[str, str]|None=None) -> str:
    return proc_run(["docker", *args], timeout=timeout, env=env)


# 만들 컨테이너 이름 - 만들기 전에 적어 두어 중간에 실패해도 지운다
def new_container(label:str) -> str:
    name=f"{RUN}-{label}"
    CREATED["container"].append(name)
    return name


# 이미지 한 개 빌드 - 마법사가 쓰는 함수 그대로
def build(label:str, path:Path) -> str:
    tag=f"{RUN}-{label}:latest"
    CREATED["image"].append(tag)

    started=time.monotonic()
    print(f"      빌드 중: {label}", flush=True)
    Build_Service.services_build_image(path, tag, "official")
    print(f"      빌드 끝: {label} ({time.monotonic() - started:.0f}초)", flush=True)

    return tag


# 이미지 안의 명령 하나를 잠깐 실행
def run_once(label:str, image:str, entrypoint:str, *args:str) -> str:
    name=new_container(label)
    return docker("run", "--rm", "--platform", "linux/amd64", "--name", name, "--entrypoint", entrypoint, image, *args)


# 합친 이미지 빌드 + 안에서 nginx -t
def build_final(label:str, read:Stack_Front, images:dict) -> str:
    final_path=Stack_Render_Service.services_stack_write_final(
        WORK / f"ws-{label}", read, images["port"], images["health"], images["back"], images["front"], images["config"])
    tag=build(f"final-{label}", final_path)

    try:
        output=run_once(f"nginxt-{label}", tag, "nginx", "-e", "/dev/stderr", "-t", "-c", "/dw/nginx.conf")
        check(f"[{label}] nginx -t 통과", "test is successful" in output, output)
    except Proc_Error as e:
        check(f"[{label}] nginx -t 통과", False, e.output)

    return tag


# HTTP 요청 하나 - 이동은 따라가지 않는다
def call(port:int, method:str, path:str, headers:dict|None=None, body:dict|None=None) -> tuple[int, http.client.HTTPMessage, str]:
    connection=http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
        response=connection.getresponse()
        return response.status, response.headers, response.read().decode("utf-8", errors="replace")
    finally:
        connection.close()


# 컨테이너가 아직 도는지
def is_running(name:str) -> bool:
    return docker("inspect", "--format", "{{.State.Running}}", name).strip() == "true"


# 앱 컨테이너 실행 - 포트는 127.0.0.1 에 Docker 가 고른 번호로. 상태 확인이 200 이 될 때까지 기다린다
def start_app(label:str, image:str, database_url:str) -> tuple[str, int]:
    name=new_container(f"app-{label}")
    docker("run", "-d", "--platform", "linux/amd64", "--name", name, "--network", NETWORK,
           "-p", f"127.0.0.1::{STACK_PORT}", "-e", "DATABASE_URL", image,
           env={**os.environ, "DATABASE_URL": database_url})
    port=int(docker("port", name, f"{STACK_PORT}/tcp").splitlines()[0].rsplit(":", 1)[1])

    deadline=time.monotonic() + 60
    last=""
    while time.monotonic() < deadline and is_running(name):
        try:
            status, _, body=call(port, "GET", STACK_HEALTH_PATH)
            if status == 200:
                return name, port
            last=f"{status} {body[:200]}"
        except (OSError, http.client.HTTPException) as e:
            last=str(e)
        time.sleep(1)

    raise RuntimeError(f"앱이 켜지지 않았어요 ({last})\n{docker('logs', '--tail', '40', name)}")


# 백엔드(uvicorn)가 그 방법·경로로 요청을 받았는지 - nginx 의 접근 기록과는 줄 모양이 다르다
def back_received(name:str, method:str, path:str) -> bool:
    for _ in range(5):
        lines=docker("logs", name).splitlines()
        if any(line.startswith("INFO:") and f'"{method} {path} HTTP/' in line for line in lines):
            return True
        time.sleep(0.5)
    return False


# 컨테이너가 seconds 안에 끝나는지 -> (끝났는지, 걸린 초, 종료 코드)
def wait_exit(name:str, seconds:int) -> tuple[bool, float, str]:
    started=time.monotonic()
    while time.monotonic() - started < seconds:
        if not is_running(name):
            return True, time.monotonic() - started, docker("inspect", "--format", "{{.State.ExitCode}}", name).strip()
        time.sleep(0.5)
    return False, time.monotonic() - started, ""


# 화면 파일(index.html)인지
def is_front(status:int, headers:http.client.HTTPMessage, body:str) -> bool:
    return status == 200 and "text/html" in headers.get("Content-Type", "") and '<div id="root">' in body


# 쿠키의 Path 값
def cookie_path(headers:http.client.HTTPMessage) -> str|None:
    parts=(headers.get("Set-Cookie") or "").split(";")
    return next((part.strip()[5:] for part in parts if part.strip().lower().startswith("path=")), None)


# 컨테이너의 모든 프로세스가 백엔드 이미지의 root 아닌 사용자로 도는지
def check_user(label:str, name:str, back_image:str, servers:set[str]) -> None:
    back_uid=run_once(f"uid-{label}", back_image, "id", "-u").strip()
    listing=docker("exec", name, "bash", "-c",
                   'for d in /proc/[0-9]*; do echo "$(cat $d/comm 2>/dev/null) $(grep ^Uid: $d/status 2>/dev/null | cut -f2)"; done')
    # "npm start" 처럼 이름에 빈칸이 있는 프로세스도 빠뜨리지 않게 마지막 빈칸에서 나눈다
    processes=[(comm, uid) for comm, _, uid in (line.rpartition(" ") for line in listing.splitlines())
               if comm and uid.isdigit()]
    check(f"[{label}] 백엔드 이미지의 root 아닌 사용자(uid {back_uid})로 실행",
          back_uid != "0" and all(uid == back_uid for _, uid in processes)
          and servers <= {comm for comm, _ in processes}, processes)


# 백엔드를 죽이면 컨테이너가 끝난다
def check_crash(label:str, name:str, port:int) -> None:
    try:
        call(port, "GET", "/api/crash")
    except (OSError, http.client.HTTPException):
        pass
    exited, seconds, code=wait_exit(name, 20)
    check(f"[{label}] /api/crash 뒤 20초 안에 컨테이너 종료", exited and code != "0",
          f"종료 {exited}, {seconds:.1f}초, 코드 {code}")


# docker stop(SIGTERM) 에 10초 뒤의 강제 종료를 기다리지 않고 코드 0 으로 끝나는지, 백엔드도 종료 신호를 받는지
def check_stop(label:str, name:str, mark:str) -> None:
    started=time.monotonic()
    docker("stop", name)
    seconds=time.monotonic() - started
    code=docker("inspect", "--format", "{{.State.ExitCode}}", name).strip()
    check(f"[{label}] docker stop 에 5초 안에 코드 0 으로 종료", seconds < 5 and code == "0", f"{seconds:.1f}초, 코드 {code}")
    print(f"      docker stop: {seconds:.1f}초, 코드 {code}", flush=True)

    logs=docker("logs", name)
    check(f"[{label}] 백엔드가 종료 신호를 받고 정리", mark in logs, logs[-400:])


# 1. 판정 -> 복사본 -> 화면·백엔드·합친 이미지 빌드
def prepare_images(label:str, back_source:Path, language:str) -> tuple[dict, str]:
    repo=WORK / f"repo-{label}"
    skip=shutil.ignore_patterns("node_modules", "dist", "__pycache__")
    shutil.copytree(FIXTURE / "frontend", repo / "frontend", ignore=skip)
    shutil.copytree(back_source, repo / "backend", ignore=skip)

    detect=Repo_Service.services_repo_detect(repo)
    plan=Stack_Service.services_stack_plan(repo, detect)
    summary=Stack_Service.services_stack_summary(plan)
    rewrites=[f"{rule.path}:{rule.line} {rule.before}" for rule in summary.rewrites] if summary else []
    if not check(f"[{label}] 판정 available · 바꿀 곳 1 ({language} 백엔드)",
                 bool(summary and summary.available and len(rewrites) == 1 and summary.back_language == language
                      and summary.back_dir == "backend" and summary.front_dir == "frontend"),
                 summary):
        raise RuntimeError("함께 배포 판정이 나오지 않아 더 확인할 수 없어요")
    print(f"      바꿀 곳: {rewrites[0]}", flush=True)

    workspace=WORK / f"ws-{label}"
    changed=Stack_Service.services_stack_prepare(repo, plan, workspace)
    source=(repo / "frontend" / "src" / "api.js").read_text(encoding="utf-8")
    copied=(workspace / "front" / "src" / "api.js").read_text(encoding="utf-8")
    check(f"[{label}] 주소는 빌드용 복사본에서만 바뀜",
          len(changed) == 1 and 'const API="http://localhost:8081"' in source and 'const API="/api"' in copied, changed)

    front_tag=build(f"front-{label}", Stack_Render_Service.services_stack_write_front(workspace, plan.read))

    back_path=workspace / "back"
    result=asyncio.run(Dockerfile_Service.services_dockerfile_generate(
        back_path, plan.back, f"https://github.com/example/fullstack-{label}", RUN))
    check(f"[{label}] 백엔드 Dockerfile 은 LLM 없이 규칙으로", result.source == "template_rule", result.source)
    Dockerfile_Service.services_dockerfile_write(back_path, result)
    back_tag=build(f"back-{label}", back_path)

    config=Build_Service.services_build_image_config(back_tag)
    images={"front": front_tag, "back": back_tag, "port": result.port, "health": result.health_check_path, "config": config}

    return images, build_final(label, plan.read, images)


# 2. 네트워크와 PostgreSQL - 데이터는 메모리에만 둔다
def start_database() -> str:
    CREATED["network"].append(NETWORK)
    docker("network", "create", NETWORK)

    name=new_container("db")
    password=uuid.uuid4().hex
    docker("run", "-d", "--platform", "linux/amd64", "--name", name, "--network", NETWORK, "--network-alias", "db",
           "--tmpfs", "/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_USER=appuser",
           "-e", "POSTGRES_DB=appdb", DB_IMAGE, timeout=600, env={**os.environ, "POSTGRES_PASSWORD": password})

    deadline=time.monotonic() + 90
    while True:
        try:
            # -h 를 주면 초기화 중에 잠깐 뜨는 소켓 전용 서버에는 속지 않는다
            docker("exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "appuser", "-d", "appdb", timeout=30)
            break
        except Proc_Error as e:
            if time.monotonic() > deadline:
                raise RuntimeError(f"PostgreSQL 이 켜지지 않았어요 :{e.output}")
            time.sleep(1)

    return f"postgresql://appuser:{password}@db:5432/appdb"


# 3. 시험 앱 그대로 합친 이미지
def check_main(image:str, images:dict, database_url:str) -> None:
    name, port=start_app("main", image, database_url)

    # 1. 백엔드 이미지의 사용자로 도는지
    check_user("main", name, images["back"], {"nginx", "uvicorn"})

    # 2. 화면
    status, headers, index=call(port, "GET", "/", HTML)
    check("/ 가 화면", is_front(status, headers, index), f"{status} {index[:200]}")

    status, _, body=call(port, "GET", "/some/route", HTML)
    check("/some/route 새로고침이 index.html", status == 200 and body == index, f"{status} {body[:200]}")

    scripts=re.findall(r'src="(/assets/[^"]+\.js)"', index)
    status, _, body=call(port, "GET", scripts[0]) if scripts else (0, None, "")
    check("빌드된 화면 JS 는 /api 를 부른다",
          status == 200 and "localhost:8081" not in body and bool(re.search(r"""["'`]/api["'`]""", body)),
          f"{status} {scripts}")

    # 3. 상태 확인은 백엔드까지
    status, _, body=call(port, "GET", STACK_HEALTH_PATH)
    check(f"{STACK_HEALTH_PATH} 200 (백엔드가 답)", status == 200 and '"fullstack-test"' in body, f"{status} {body[:200]}")

    # 4. API 왕복
    status, _, body=call(port, "POST", "/api/items", JSON_BODY, {"name": "첫 항목"})
    created=json.loads(body) if status == 201 else {}
    status_list, _, listed=call(port, "GET", "/api/items")
    check("/api/items 왕복 (PostgreSQL 저장)",
          status == 201 and status_list == 200 and created in json.loads(listed), f"{status} {body} / {status_list} {listed}")

    # 5. 이동 주소 - https 는 실제 로드밸런서가 넣는 X-Forwarded-Proto 를 흉내 낸 것
    status, headers, _=call(port, "GET", "/api/boards")
    check("/api/boards 이동이 /api/boards/", status == 307 and headers.get("Location") == "/api/boards/",
          f"{status} {headers.get('Location')}")

    status, headers, _=call(port, "GET", "/api/boards", {"X-Forwarded-Proto": "https"})
    check("https 요청의 /api/boards 이동도 /api/boards/", status == 307 and headers.get("Location") == "/api/boards/",
          f"{status} {headers.get('Location')}")

    status, _, body=call(port, "GET", "/api/boards/")
    check("/api/boards/ 200", status == 200 and '"boards"' in body, f"{status} {body[:200]}")

    status, headers, _=call(port, "GET", "/api/out")
    check("/api/out 이동이 https://example.com 그대로",
          status == 307 and headers.get("Location") == "https://example.com", f"{status} {headers.get('Location')}")

    # 6. 로그인 쿠키
    status, headers, _=call(port, "POST", "/api/login")
    check("/api/login 쿠키 Path=/api/me", status == 200 and cookie_path(headers) == "/api/me",
          f"{status} {headers.get('Set-Cookie')}")

    cookie=(headers.get("Set-Cookie") or "").split(";")[0]
    status, _, body=call(port, "GET", "/api/me", {"Cookie": cookie})
    check("쿠키로 /api/me 200", status == 200 and '"tester"' in body, f"{status} {body[:200]}")

    # 7. 백엔드를 죽이면 컨테이너가 끝난다
    check_crash("main", name, port)


# 4. 개발 서버 중계와 같은 접두사 - 그대로 넘기기와 떼고 넘기기
def check_proxy(images:dict, database_url:str) -> None:
    read=Stack_Front(framework="vite", proxy=[Stack_Proxy(prefix="/items"), Stack_Proxy(prefix="/boards"),
                                              Stack_Proxy(prefix="/svc", strip=True)])
    name, port=start_app("proxy", build_final("proxy", read, images), database_url)

    status, headers, index=call(port, "GET", "/", HTML)
    check("[proxy] / 가 화면", is_front(status, headers, index), f"{status} {index[:200]}")
    status, _, body=call(port, "GET", "/some/route", HTML)
    check("[proxy] /some/route 가 index.html", status == 200 and body == index, f"{status} {body[:200]}")

    # 1. 그대로 넘기기
    status, _, body=call(port, "POST", "/items", JSON_BODY, {"name": "그대로"})
    check("[proxy] 그대로: POST /items 가 백엔드의 /items", status == 201 and back_received(name, "POST", "/items"),
          f"{status} {body[:200]}")

    status, headers, _=call(port, "GET", "/boards")
    check("[proxy] 그대로: /boards 이동이 같은 주소의 /boards/",
          status == 307 and headers.get("Location") == f"http://127.0.0.1:{port}/boards/",
          f"{status} {headers.get('Location')}")

    # 2. 떼고 넘기기
    status, _, body=call(port, "GET", "/svc/items")
    check("[proxy] 떼기: /svc/items 가 백엔드의 /items",
          status == 200 and "그대로" in body and back_received(name, "GET", "/items"), f"{status} {body[:200]}")

    status, headers, _=call(port, "GET", "/svc/boards")
    check("[proxy] 떼기: 백엔드 이동에 /svc 를 다시 붙임", status == 307 and headers.get("Location") == "/svc/boards/",
          f"{status} {headers.get('Location')}")

    status, headers, _=call(port, "POST", "/svc/login")
    check("[proxy] 떼기: 쿠키 Path=/svc/me", status == 200 and cookie_path(headers) == "/svc/me",
          f"{status} {headers.get('Set-Cookie')}")

    status, headers, _=call(port, "GET", "/svc/out")
    check("[proxy] 떼기: 바깥 이동은 그대로", status == 307 and headers.get("Location") == "https://example.com",
          f"{status} {headers.get('Location')}")

    # 3. nginx 가 죽어도 컨테이너가 끝난다 (설계 3장)
    docker("exec", name, "bash", "-c", "kill $(cat /tmp/nginx.pid)")
    exited, seconds, code=wait_exit(name, 20)
    check("[proxy] nginx 를 죽이면 컨테이너 종료", exited and code != "0", f"종료 {exited}, {seconds:.1f}초, 코드 {code}")


# 5. CRA 의 proxy - 화면을 여는 요청(Accept: text/html)만 화면, 나머지는 백엔드
def check_cra(images:dict, database_url:str) -> str:
    name, port=start_app("cra", build_final("cra", Stack_Front(framework="cra", cra_proxy=True), images), database_url)

    status, headers, index=call(port, "GET", "/", HTML)
    check("[cra] GET / (text/html) 가 화면", is_front(status, headers, index), f"{status} {index[:200]}")
    status, headers, body=call(port, "GET", "/", ANY)
    check("[cra] GET / (*/*) 도 화면", is_front(status, headers, body), f"{status} {body[:200]}")

    status, _, body=call(port, "POST", "/", JSON_BODY, {})
    # 시험 앱에는 POST / 가 없어 백엔드가 405 를 낸다
    check("[cra] POST / 가 백엔드의 / 로", status == 405 and '"detail"' in body and back_received(name, "POST", "/"),
          f"{status} {body[:200]}")

    status, _, body=call(port, "GET", "/items", HTML)
    check("[cra] GET /items (text/html) 는 index.html", status == 200 and body == index, f"{status} {body[:200]}")
    status, _, body=call(port, "GET", "/items", ANY)
    check("[cra] GET /items (*/*) 는 백엔드", status == 200 and body.startswith("[") and back_received(name, "GET", "/items"),
          f"{status} {body[:200]}")
    status, _, body=call(port, "POST", "/items", JSON_BODY, {"name": "cra"})
    check("[cra] POST /items 는 백엔드", status == 201, f"{status} {body[:200]}")

    status, _, body=call(port, "GET", "/some/route", HTML)
    check("[cra] /some/route (text/html) 는 index.html", status == 200 and body == index, f"{status} {body[:200]}")

    scripts=re.findall(r'src="(/assets/[^"]+\.js)"', index)
    status, headers, _=call(port, "GET", scripts[0], ANY) if scripts else (0, None, "")
    check("[cra] 화면 파일 (*/*) 은 파일", status == 200 and "javascript" in headers.get("Content-Type", ""), f"{status}")

    return name


# 6. Node(express) 백엔드 - 같은 흐름으로 만든 이미지
def check_node(database_url:str) -> None:
    images, image=prepare_images("node", NODE_BACKEND, "node")
    name, port=start_app("node", image, database_url)
    check_user("node", name, images["back"], {"nginx", "node"})

    status, headers, body=call(port, "GET", "/", HTML)
    check("[node] / 가 화면", is_front(status, headers, body), f"{status} {body[:200]}")

    status, _, body=call(port, "GET", STACK_HEALTH_PATH)
    check(f"[node] {STACK_HEALTH_PATH} 200 (백엔드가 답)", status == 200 and '"fullstack-test-node"' in body,
          f"{status} {body[:200]}")

    status, _, body=call(port, "POST", "/api/items", JSON_BODY, {"name": "노드 항목"})
    created=json.loads(body) if status == 201 else {}
    status_list, _, listed=call(port, "GET", "/api/items")
    check("[node] /api/items 왕복", status == 201 and status_list == 200 and created in json.loads(listed),
          f"{status} {body} / {status_list} {listed}")

    check_crash("node", name, port)

    stop_name, _=start_app("node-stop", image, database_url)
    check_stop("node", stop_name, "종료 신호를 받았어요")


# 이 실행이 만든 것만 지운다
def cleanup() -> None:
    for kind, command in (("container", ["rm", "-f", "-v"]), ("network", ["network", "rm"]), ("image", ["image", "rm"])):
        for name in reversed(CREATED[kind]):
            try:
                docker(*command, name)
            except Proc_Error as e:
                # --rm 으로 이미 사라졌거나 만들기 전에 실패한 것은 괜찮다
                if "No such" not in e.output and "not found" not in e.output:
                    print(f"      지우지 못했어요: {name} :{e.output[-200:]}")

    try:
        left=[line for args in (("ps", "-a", "--format", "{{.Names}}"), ("network", "ls", "--format", "{{.Name}}"),
                                ("image", "ls", "--format", "{{.Repository}}"))
              for line in docker(*args).splitlines() if line.startswith(RUN)]
        print(f"정리: {'남은 것 ' + ', '.join(left) if left else '이 실행이 만든 것은 남지 않았어요'} ({RUN})")
    except Proc_Error as e:
        print(f"정리 확인 실패 :{e.output[-200:]}")

    os.chdir(ROOT)
    shutil.rmtree(WORK, ignore_errors=True)


# 전체 실행 - 하나라도 FAIL 이면 1
def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    try:
        docker("version", "--format", "{{.Server.Version}}", timeout=30)
    except Proc_Error as e:
        print(f"Docker 에 연결할 수 없어요. Docker Desktop 을 켜 주세요 :{e.output[-300:]}")
        shutil.rmtree(WORK, ignore_errors=True)
        return 1

    try:
        images, final_tag=prepare_images("main", FIXTURE / "backend", "python")
        database_url=start_database()
        check_main(final_tag, images, database_url)
        check_proxy(images, database_url)
        check_stop("python", check_cra(images, database_url), "Application shutdown complete")
        check_node(database_url)

    except Proc_Error as e:
        check("확인을 끝까지 진행", False, e)
        print("\n".join(e.output.splitlines()[-40:]))

    except Exception as e:
        check("확인을 끝까지 진행", False, f"{type(e).__name__}")
        print(e)

    finally:
        cleanup()

    print(f"결과: OK {sum(RESULTS)} / FAIL {len(RESULTS) - sum(RESULTS)}")
    return 0 if RESULTS and all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
