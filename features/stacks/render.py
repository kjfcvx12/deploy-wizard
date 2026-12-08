import json
import re
from pathlib import Path

from features.stacks.scan import Stack_Scan_Service
from features.stacks.scheme import Stack_Front, Stack_Proxy


# 함께 배포한 컨테이너의 공개 포트와 상태 확인 경로
STACK_PORT=18080
STACK_HEALTH_PATH="/__dw_health"
TEMPLATE_DIR=Path(__file__).parent / "templates"

# 레포·이미지에서 온 값은 아래 모양만 Dockerfile·nginx 설정에 넣는다 - 앞에서 검사했다고 믿지 않는다. 늘 fullmatch 로 본다
VAR_NAME_RE=re.compile(r"[A-Za-z0-9_]+")
PREFIX_RE=re.compile(r"/[A-Za-z0-9_\-./]{1,60}")
HEALTH_RE=re.compile(r"/[A-Za-z0-9_\-./~]{0,200}")
IMAGE_RE=re.compile(r"[a-z0-9][a-z0-9_\-./]{0,200}(?::[A-Za-z0-9_][A-Za-z0-9_.\-]{0,127})?")
USER_RE=re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]{0,60}(?::[A-Za-z0-9_][A-Za-z0-9_.\-]{0,60})?")

DEFAULT_NODE_VERSION="22"
# engines.node 의 하한(>= >), 상한(< <=), 숫자 - [0-9] 만 본다
NODE_LOWER_RE=re.compile(r">=?\s*v?([0-9]+)")
NODE_UPPER_RE=re.compile(r"<(=?)\s*v?([0-9]+)[0-9.x*]*")
NODE_NUMBER_RE=re.compile(r"[0-9]+")
# (잠금 파일, 도구, 설치 명령) - 위에서부터 처음 있는 것을 쓴다
LOCK_FILES=(("package-lock.json", "npm", "npm ci --include=dev"),
            ("yarn.lock", "yarn", "yarn install --frozen-lockfile"),
            ("pnpm-lock.yaml", "pnpm", "pnpm install --frozen-lockfile"))

# nginx 와 bash 설치 - 데비안 계열이면 apt, 아니면 apk
NGINX_INSTALL=("RUN (command -v apt-get >/dev/null && apt-get update && apt-get install -y --no-install-recommends nginx "
               "&& rm -rf /var/lib/apt/lists/*) || apk add --no-cache nginx bash")

# 권한 없는 사용자로도 돌게 쓰는 곳은 모두 /tmp
NGINX_HEAD="""pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events { worker_connections 1024; }
http {
  include /etc/nginx/mime.types;
  default_type application/octet-stream;
  access_log /dev/stdout;
  client_body_temp_path /tmp/nginx-body;  proxy_temp_path /tmp/nginx-proxy;
  fastcgi_temp_path /tmp/nginx-fastcgi;   uwsgi_temp_path /tmp/nginx-uwsgi;   scgi_temp_path /tmp/nginx-scgi;
  client_max_body_size 20m;
  absolute_redirect off;
"""
# CRA 의 proxy 처럼 화면을 여는 요청(text/html)만 화면 파일로 보낸다
CRA_MAP='  map "$request_method:$http_accept" $dw_spa { default 0; "~^(GET|HEAD):.*text/html" 1; }\n'


# 렌더러가 사용자에게 보일 이유 - 서버 경로를 담지 않는다. 파이프라인은 이것만 그대로 내보낸다
class Stack_Render_Error(ValueError):
    pass


class Stack_Render_Service:

    # 범위 하나의 주 버전 - "N 이상"은 상한이 허락하면 기본 버전까지 올리고, 고정한 버전은 그대로. 숫자가 없으면 None
    @staticmethod
    def services_stack_node_major(clause:str) -> int|None:
        lower=NODE_LOWER_RE.search(clause)
        if not lower:
            number=NODE_NUMBER_RE.search(NODE_UPPER_RE.sub("", clause))
            return int(number.group()) if number else None

        low=int(lower.group(1))
        major=max(low, int(DEFAULT_NODE_VERSION))
        for equal, upper in NODE_UPPER_RE.findall(clause):
            if major > int(upper) or (major == int(upper) and not equal):
                return low

        return major


    # package.json 의 engines.node 로 고른 버전 - || 로 나뉘면 가장 높은 것, 두 자리가 아니면 기본 버전
    @staticmethod
    def services_stack_node_version(front_path:Path) -> str:
        data, _=Stack_Scan_Service.services_stack_scan_package(front_path)
        engines=data.get("engines")
        node=engines.get("node") if isinstance(engines, dict) else None

        majors=[Stack_Render_Service.services_stack_node_major(clause) for clause in str(node or "")[:200].split("||")]
        majors=[major for major in majors if major and 10 <= major <= 99]

        return str(max(majors)) if majors else DEFAULT_NODE_VERSION


    # 화면 빌드 Dockerfile - 결과 파일을 /dw-out 에 모은다
    @staticmethod
    def services_stack_front_dockerfile(front_path:Path, read:Stack_Front) -> str:
        for name in read.build_vars:
            if not VAR_NAME_RE.fullmatch(name):
                raise Stack_Render_Error(f"빌드 변수 이름이 올바르지 않아요 :{name!r}")

        out_dir=Stack_Scan_Service.services_stack_scan_out_dir(read.out_dir)
        if not out_dir:
            raise Stack_Render_Error(f"화면 빌드 결과 폴더가 올바르지 않아요 :{read.out_dir!r}")

        tool, install=next(((tool, command) for name, tool, command in LOCK_FILES if (front_path / name).is_file()),
                           ("npm", "npm install --include=dev"))

        lines=["# deploy-wizard 생성 파일 - 화면 빌드",
               f"FROM node:{Stack_Render_Service.services_stack_node_version(front_path)}-slim",
               "WORKDIR /app",
               "COPY . ."]
        if tool != "npm":
            lines.append("RUN corepack enable")
        lines.append(f"RUN {install}")
        lines+=[f"ENV {name}=/api" for name in read.build_vars]
        lines+=[f"RUN {tool} run build",
                f"RUN mkdir -p /dw-out && cp -r {out_dir}/. /dw-out/"]

        return "\n".join(lines) + "\n"


    # 상태 확인 경로 - 허용 밖이면 "/"
    @staticmethod
    def services_stack_health_path(path:str) -> str:
        if isinstance(path, str) and HEALTH_RE.fullmatch(path):
            return path
        return "/"


    # nginx 에 넣을 중계 규칙만 고르기 - inject_api 면 /api/ 기본 블록이 따로 있다
    @staticmethod
    def services_stack_proxy_locations(proxy:list[Stack_Proxy], inject_api:bool) -> list[Stack_Proxy]:
        seen:list[str]=[]
        kept=[]

        for rule in proxy:
            prefix=rule.prefix
            if not PREFIX_RE.fullmatch(prefix) or ".." in prefix or "//" in prefix:
                raise Stack_Render_Error(f"중계 접두사가 올바르지 않아요 :{prefix!r}")

            # Vite 는 먼저 맞는 규칙을 쓰고 nginx 는 긴 접두사를 쓴다 - 개발 때 안 쓰이던 규칙은 넣지 않는다
            if any(prefix.startswith(earlier) for earlier in seen):
                continue
            seen.append(prefix)

            # 기본 블록과 같은 일을 하는 규칙은 뺀다 - nginx 는 같은 location 이 둘이면 뜨지 않는다
            if inject_api and rule.strip and prefix in ("/api", "/api/"):
                continue
            if inject_api and prefix == "/api/":
                raise Stack_Render_Error("개발 서버 중계가 /api/ 를 그대로 넘겨서 /api 처리가 겹쳐요")

            kept.append(rule)

        return kept


    # 접두사를 떼고 넘기는 블록에서 이동 주소와 쿠키 경로에 다시 붙이는 줄 - //다른호스트 로 가는 이동은 그대로 둔다
    @staticmethod
    def services_stack_restore_lines(prefix:str) -> list[str]:
        base=prefix.rstrip("/")
        return [f"      proxy_redirect http://$http_host/ {base}/;",
                f"      proxy_redirect https://$http_host/ {base}/;",
                f"      proxy_redirect ~^/(?!/)(.*)$ {base}/$1;",
                f"      proxy_cookie_path ~^/(.+)$ {base}/$1;"]


    # nginx 설정 - 화면 파일을 주고 API 요청은 백엔드로 넘긴다
    @staticmethod
    def services_stack_nginx_conf(read:Stack_Front, back_port:int, back_health_path:str) -> str:
        if type(back_port) is not int or not 0 < back_port < 65536:
            raise Stack_Render_Error(f"백엔드 포트가 올바르지 않아요 :{back_port!r}")
        if back_port == STACK_PORT:
            raise Stack_Render_Error(f"백엔드가 {STACK_PORT} 포트를 써서 함께 배포할 수 없어요")

        back=f"http://127.0.0.1:{back_port}"
        health=Stack_Render_Service.services_stack_health_path(back_health_path)
        # 화면에 /api 를 넣었을 때만 /api 를 떼어 넘기는 블록이 필요하다
        inject_api=bool(read.rewrites or read.build_vars)

        lines=["  server {",
               f"    listen {STACK_PORT};",
               "    root /dw/www;",
               "    proxy_http_version 1.1;",
               "    proxy_buffering off;",
               "    proxy_set_header Host $http_host;",
               "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
               "    proxy_set_header X-Forwarded-Proto $http_x_forwarded_proto;",
               f"    location = {STACK_HEALTH_PATH} {{ proxy_pass {back}{health}; }}"]

        # 1. /api - 접두사를 떼고, 이동 주소와 쿠키 경로에는 다시 붙인다
        if inject_api:
            for header in ("/api/", "= /api"):
                lines+=[f"    location {header} {{",
                        f"      proxy_pass {back}/;",
                        *Stack_Render_Service.services_stack_restore_lines("/api"),
                        "    }"]

        # 2. 개발 서버 중계와 같은 접두사
        for rule in Stack_Render_Service.services_stack_proxy_locations(read.proxy, inject_api):
            lines.append(f"    location ^~ {rule.prefix} {{")
            if rule.strip:
                lines.append(f"      rewrite ^{re.escape(rule.prefix)}/?(.*)$ /$1 break;")
            lines.append(f"      proxy_pass {back};")
            if rule.strip:
                lines+=Stack_Render_Service.services_stack_restore_lines(rule.prefix)
            lines.append("    }")

        # 3. 그 밖은 화면 파일
        if read.cra_proxy:
            # "/" 는 try_files $uri 로는 파일이 아니라 백엔드로 간다. GET·HEAD 가 아니면 nginx 가 405 를 내므로 그때만 넘긴다
            lines+=["    location = / {",
                    "      error_page 405 = @dw_other;",
                    "      try_files /index.html =404;",
                    "    }",
                    "    location = /index.html { }",
                    "    location / { try_files $uri @dw_other; }",
                    f"    location @dw_other {{ if ($dw_spa) {{ rewrite ^ /index.html last; }} proxy_pass {back}; }}"]
        else:
            lines.append("    location / { try_files $uri $uri/index.html /index.html; }")

        lines+=["  }",
                "}"]

        return NGINX_HEAD + (CRA_MAP if read.cra_proxy else "") + "\n".join(lines) + "\n"


    # 합치기 Dockerfile - 백엔드 이미지에 nginx 와 화면 파일을 더한다. config 는 백엔드 이미지의 실행 설정
    @staticmethod
    def services_stack_final_dockerfile(back_tag:str, front_tag:str, config:dict) -> str:
        for tag in (back_tag, front_tag):
            if not IMAGE_RE.fullmatch(tag):
                raise Stack_Render_Error(f"이미지 이름이 올바르지 않아요 :{tag!r}")

        user=config.get("User") or ""
        if user and not USER_RE.fullmatch(user):
            raise Stack_Render_Error(f"백엔드 이미지의 사용자 이름이 올바르지 않아요 :{user!r}")

        # 원래의 ENTRYPOINT + CMD 를 start.sh 의 인자로 넘긴다
        command=[]
        for key in ("Entrypoint", "Cmd"):
            part=config.get(key) or []
            if not isinstance(part, list) or not all(isinstance(item, str) for item in part):
                raise Stack_Render_Error("백엔드 이미지의 시작 명령을 읽을 수 없어요")
            command+=part

        if not command:
            raise Stack_Render_Error("백엔드 이미지에 시작 명령이 없어서 함께 배포할 수 없어요")

        lines=["# deploy-wizard 생성 파일 - 화면 + API",
               f"FROM {back_tag}",
               "USER root",
               NGINX_INSTALL,
               f"COPY --from={front_tag} /dw-out /dw/www",
               "COPY nginx.conf start.sh /dw/"]
        if user:
            lines.append(f"USER {user}")

        # JSON 형식이라 값 안의 줄바꿈은 새 줄이 되지 않는다
        lines+=['ENTRYPOINT ["/bin/bash","/dw/start.sh"]',
                f"CMD {json.dumps(command, ensure_ascii=False, separators=(',', ':'))}"]

        return "\n".join(lines) + "\n"


    # 빌드 폴더에 LF 로 쓰기 - 윈도에서도 CR 이 섞이지 않게
    @staticmethod
    def services_stack_write_text(path:Path, text:str) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")


    # 화면 복사본에 Dockerfile 쓰기 -> 빌드 폴더
    @staticmethod
    def services_stack_write_front(workspace:Path, read:Stack_Front) -> Path:
        front_path=workspace / "front"
        dockerfile=Stack_Render_Service.services_stack_front_dockerfile(front_path, read)
        Stack_Render_Service.services_stack_write_text(front_path / "Dockerfile", dockerfile)

        return front_path


    # 합치기 폴더에 Dockerfile·nginx.conf·start.sh 쓰기 -> 빌드 폴더
    @staticmethod
    def services_stack_write_final(workspace:Path, read:Stack_Front, back_port:int, back_health_path:str,
                                   back_tag:str, front_tag:str, config:dict) -> Path:
        # 1. 다 만든 뒤에 쓴다 - 실패하면 아무것도 남기지 않는다
        files={
            "Dockerfile": Stack_Render_Service.services_stack_final_dockerfile(back_tag, front_tag, config),
            "nginx.conf": Stack_Render_Service.services_stack_nginx_conf(read, back_port, back_health_path),
            # 템플릿이 CRLF 로 체크아웃돼 있어도 read_text 가 LF 로 바꿔 준다
            "start.sh": (TEMPLATE_DIR / "start.sh").read_text(encoding="utf-8"),
        }

        # 2. 쓰기
        final_path=workspace / "final"
        final_path.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            Stack_Render_Service.services_stack_write_text(final_path / name, text)

        return final_path
