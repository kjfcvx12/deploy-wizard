# M8 프론트+백 동시 배포 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `백엔드 + 정적 프론트` 레포를 주소 하나로 띄운다 (컨테이너 하나 = nginx + 백엔드, API 는 `/api`).

**Architecture:** 새 `features/stacks`(DB·라우터 없음)가 "함께 배포할 수 있는지" 판정하고, 빌드용 복사본을 만들고, Dockerfile·nginx 설정을 만든다. 이미지는 세 번 빌드한다: 화면(`-front`) → 백엔드(`-back`, 지금의 생성·자가수정 그대로) → 합치기(`FROM -back` + nginx + 화면 파일). 조립은 `features/deploys/pipeline.py`만 한다. 상태값·AWS 호출·위임 역할 템플릿은 바뀌지 않는다.

**Tech Stack:** FastAPI·SQLAlchemy async·Docker(BuildKit)·nginx(Debian 패키지)·pytest·React(Vite) 웹·Expo 앱.

**Spec:** [`docs/superpowers/specs/2026-12-09-fullstack-design.md`](../specs/2026-12-09-fullstack-design.md) (승인됨 2026-12-09). 실행자는 스펙도 읽는다.

## Global Constraints
- 브랜치 `feat/fullstack`(`test`에서 분기), `test`에는 로컬 `--no-ff` 병합. push·`main`·GitHub 레포 생성·요금 나가는 AWS 시험은 소유자 "예" 뒤에만. 커밋 메시지 끝에 `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- 코드 전에 `docs/conventions.md`를 읽는다. 클래스 `Stack_Service` 등 Pascal_Snake, 함수 `services_stack_<동작>`, 정적 메서드, 함수마다 한국어 한 줄 주석(독스트링 없음), 기존 `=` 간격 유지, 사용자 문구는 한국어.
- 의존 방향: `stacks → repos(services·scheme)` 만. `advice`·`deploys`·`mcp` 가 `stacks` 를 부른다.
- 판정은 규칙만 쓴다(LLM 없음). LLM 이 꺼져 있어도 끝까지 간다 (하드 룰 4).
- 레포와 LLM 에서 온 값(경로, 접두사, 헬스 경로, 변수 이름)은 허용 글자 검사를 통과한 것만 Dockerfile·nginx 설정에 넣는다.
- `app_mode` 가 없는 배포(기존 배포, API 직접 호출)의 동작은 지금과 똑같다.
- 값: 공개 포트 `STACK_PORT=18080`, 상태 확인 `STACK_HEALTH_PATH="/__dw_health"`, 접두사 `/api`, 이미지 태그 `deploy-wizard-{d_id}-front:{sha7}` · `deploy-wizard-{d_id}-back:{sha7}` · `deploy-wizard-{d_id}:{sha7}`(합친 것, 지금 태그 그대로).
- 빌드는 항상 `--platform linux/amd64` (`Build_Service.services_build_image` 를 그대로 쓴다).
- 시험: `.venv/Scripts/python.exe -m pytest <파일> -q` (실제 AWS·LLM·Docker 없음). 시험 실행기는 한 번에 하나만 돌린다.

## 계획에서 정한 것 (스펙의 빈칸·어긋남)
1. 지금의 `services_advice_is_static` 은 `start` 스크립트가 있으면 False 라서 보통의 CRA(`"start": "react-scripts start"`)를 놓친다 → `stacks` 에 따로 판정을 두고 advice 쪽은 바꾸지 않는다.
2. 백엔드 안쪽 포트·헬스 경로는 이어하기에 필요해서 `deploys` 에 `back_port`·`back_health_path` 를 더한다 (스펙의 `app_mode`·`front_dir` 에 추가). `deploys.port`·`health_check_path` 는 공개 값이라 자동 복구·헬스 감시는 그대로다.
3. 이름에 `API` 가 있어도 `KEY·SECRET·TOKEN·PASSWORD·ID·TIMEOUT·VERSION·MOCK·ENABLED·DEBUG` 조각이 있거나 같은 줄의 기본값이 외부 `https://` 주소면 API 주소 변수가 아니다.
4. API 주소 변수의 **기본값 자리**(같은 줄)에 있는 `localhost` 는 "바꿀 곳"에 넣지 않는다 (빌드 변수가 이긴다).
5. 중계 설정이 `/api…` 접두사를 그대로 넘기거나 CRA `proxy` 인데 `localhost` 를 바꿔야 하면 `/api` 처리가 겹치므로 제안하지 않는다. 바꿀 것이 없으면 API 주소 변수는 넣지 않고 경고에 남긴다.
6. Vite `base` 가 `/`·`./`·빈 값이 아니거나 `build.outDir` 가 레포 밖이면 제안하지 않는다.

## Review Focus
1. `VITE_GOOGLE_MAPS_API_KEY` 나 외부 API 주소 변수에 `/api` 를 넣지 않는다 (Task 1).
2. 주석·시험 파일·변수 기본값의 `localhost` 때문에 동의를 묻거나 "포트가 둘"로 거절하지 않는다 (Task 1).
3. 레포의 심볼릭 링크·`.env`·키 파일이 이미지에 들어가지 않는다 (Task 3, 4).
4. 쿠키 경로·이동 주소는 `/api` 아래로 맞추되 외부 주소(OAuth 등)로 가는 이동은 건드리지 않는다 (Task 5, 6).
5. 어느 단계에서 이어하든 공개 포트(18080)와 백엔드 포트가 뒤바뀌지 않는다 (Task 8).

## File Structure
| 파일 | 책임 |
|---|---|
| `features/stacks/scheme.py` | `Stack_Rewrite·Stack_Proxy·Stack_Front·Stack_Plan·Stack_Summary` |
| `features/stacks/scan.py` | 화면 코드 읽기: localhost 주소, API 주소 변수, 프레임워크 설정 |
| `features/stacks/proxy.py` | Vite·CRA 중계 설정 읽기 |
| `features/stacks/services.py` | 판정(`Stack_Plan`), 빌드용 복사본 |
| `features/stacks/render.py`, `templates/start.sh` | 화면 Dockerfile·nginx·합치기 Dockerfile |
| `features/stacks/ui/` | `fullstackLogic.js`, `FullstackOption.jsx` |
| `tests/fixtures/fullstack_app/`, `scripts/stack_local_check.py` | 시험 앱, 내 PC Docker 확인 |

---

### Task 0: Dockerfile 단계 이어하기 버그
Dockerfile 단계에서 실패한 배포를 [다시 배포]하면 `detect.manifest=""` 로 `services_repo_collect` 가 폴더를 읽어 `PermissionError` 가 난다 (2026-12-09 재현).

**Files:** Modify `features/deploys/pipeline.py:348-351`; Test `tests/test_pipeline.py`.

- [ ] **Step 1:** `test_pipeline_resume_from_generating_redetects`: `error_step="generating"`, `language="python"`, `app_dir="."`, `dockerfile=None` 로 채우고, `services_repo_clone` 은 `fail`, `settings.work_path/deploy_{d_id}/requirements.txt` 를 만든 뒤 빌드부터는 기존 시험처럼 가짜. 단언: `status == "running"`.
- [ ] **Step 2:** 실행해 FAIL(`status == "failed"`) 확인.
- [ ] **Step 3:** `resume_index == 2` 이면 `services_repo_detect(repo_path)` 를 다시 불러 `app_dir` 이 같은 앱(주 앱 또는 `other_apps`)을 `detect` 로 쓴다 (`manifest`·`has_dockerfile` 이 살아난다). 못 찾으면 지금 값.
- [ ] **Step 4:** `pytest tests/test_pipeline.py -q` PASS. 커밋 `fix(deploys): Dockerfile 단계 이어하기가 매니페스트 없이 깨지던 것`.

### Task 1: 화면 코드 읽기
**Files:** Create `features/stacks/__init__.py`, `scheme.py`, `scan.py`; Test `tests/test_stacks_scan.py`.

**Interfaces — Produces:**
```python
class Stack_Rewrite(BaseModel): path:str; line:int; before:str        # path 는 화면 폴더 기준, 바꿀 값은 항상 "/api"
class Stack_Proxy(BaseModel): prefix:str; strip:bool=False
class Stack_Front(BaseModel):
    framework:str                      # vite|cra|next
    out_dir:str="dist"
    rewrites:list[Stack_Rewrite]=[]
    build_vars:list[str]=[]            # 빌드 때 "/api" 를 넣을 변수
    proxy:list[Stack_Proxy]=[]
    cra_proxy:bool=False
    warnings:list[str]=[]
    problem:str|None=None              # 있으면 함께 배포를 제안하지 않는다 (파일:줄 포함)

Stack_Scan_Service.services_stack_scan_strip_comments(text:str) -> str   # 같은 길이, 줄바꿈 유지
Stack_Scan_Service.services_stack_scan_front(front_path:Path) -> Stack_Front
```

- [ ] **Step 1: 실패하는 시험** (`tmp_path` 에 `{경로: 내용}` 을 쓰는 도우미, 기본 `package.json` 은 vite + build)
  - `test_stack_scan_hardcoded`: `src/api.js` = `const A="http://localhost:8081/users"` → `rewrites == [Stack_Rewrite(path="src/api.js", line=1, before="http://localhost:8081")]`, `problem is None`
  - `test_stack_scan_ignores_comments_tests_and_own_port`: `// http://localhost:9999`, `/* http://127.0.0.1:7777 */`, `src/a.test.js`, `__tests__/b.js`, `http://localhost:5173` + 진짜 `http://127.0.0.1:8081` 하나 → `rewrites` 한 개. `vite.config.js` 의 `server.port: 4000` 이면 `localhost:4000` 도 제외
  - `test_stack_scan_keeps_urls_in_strings`: `const u="https://a.com//x"; // c` → 문자열은 남고 주석만 공백
  - `test_stack_scan_two_ports`: 8081·9000 → `problem` 에 `8081`, `9000`, `src/a.js:1`
  - `test_stack_scan_unchangeable_warns`: `ws://localhost:8081`, `` `http://localhost:${p}` ``, `'http://localhost:' + p` → `rewrites == []`, `warnings` 에 각 `파일:줄`
  - `test_stack_scan_build_vars`: `import.meta.env.VITE_API_URL || "http://localhost:8081"` → `build_vars == ["VITE_API_URL"]`, `rewrites == []`; `const { VITE_BACKEND } = import.meta.env` → 포함; `VITE_GOOGLE_MAPS_API_KEY`, `VITE_API_TIMEOUT`, `VITE_WEATHER_API_URL ?? "https://api.weather.com"` → `build_vars` 에 없고 `warnings` 에 이름
  - `test_stack_scan_localhost_default_makes_api_var`: `process.env.REACT_APP_HOST || "http://localhost:8081"` (react-scripts) → `build_vars == ["REACT_APP_HOST"]`
  - `test_stack_scan_nothing_found`: `fetch("/api/x")` 뿐 → `problem == "화면이 API를 부르는 곳을 찾지 못했어요"`
  - `test_stack_scan_framework`: vite → `("vite","dist")`, `outDir: "public_html"` → `"public_html"`, react-scripts → `("cra","build")`, next export → `("next","out")`; `base: "/app/"` → problem, `base: "./"` → warning 만; `outDir: "../static"` 또는 `outDir: someVar` → problem; CRA `homepage` 경로가 `/` 가 아니면 problem
- [ ] **Step 2:** `pytest tests/test_stacks_scan.py -q` → ImportError FAIL.
- [ ] **Step 3: 구현.** 읽는 파일: `.js .jsx .ts .tsx .mjs .cjs .vue .svelte .html`, 파일 500개·200KB 이하, 심볼릭 링크와 `node_modules dist build out .git tests __tests__` 폴더·`*.test.*`·`*.spec.*`·`vite.config.*` 제외, UTF-8 이 아니면 건너뛰고 경고. 주석 제거는 문자열(`' " \``)을 따라가고(`'`·`"` 는 줄 끝에서 풀림), `\` 다음 글자는 건너뛰고, `:` 바로 뒤의 `//` 는 주석이 아니다.
  - 주소: `(?<![A-Za-z0-9])http://(?:localhost|127\.0\.0\.1):(\d{1,5})(?!\d)` · 변수: `\b(?:VITE|REACT_APP)_[A-Za-z0-9_]+\b` · 규칙은 "계획에서 정한 것" 3·4·6.
- [ ] **Step 4:** PASS. 커밋 `feat(stacks): 화면 코드에서 API 호출 방식 읽기`.

### Task 2: 중계 설정 읽기
**Files:** Create `features/stacks/proxy.py`; Modify `scan.py`; Test `tests/test_stacks_proxy.py`.

**Interfaces — Produces:** `Stack_Proxy_Service.services_stack_proxy_read(front_path:Path, framework:str) -> tuple[list[Stack_Proxy], bool, str|None]` (규칙 목록, CRA proxy 여부, 못 읽는 이유). `services_stack_scan_front` 가 이 결과를 채운다.

- [ ] **Step 1: 실패하는 시험**
  - `'/api': 'http://localhost:8081'` → `([Stack_Proxy(prefix="/api", strip=False)], False, None)`
  - `'/api': { target:'http://localhost:8081', changeOrigin:true, rewrite:(path)=>path.replace(/^\/api/, '') }` → `strip=True`
  - 접두사 두 개 → 두 개. `proxy` 없음 → `([], False, None)`
  - 아래는 모두 이유(파일:줄 포함)가 있다: `configure` 키 · `ws:true` · `'^/x'` · 접두사 `/` · `/a;}` · `/../x` · 대상 `https://api.example.com` · `proxy: myProxy` · 다른 모양의 `rewrite`
  - CRA: `"proxy":"http://localhost:8081"` → `([], True, None)`; 외부 주소 → 이유; `src/setupProxy.js` → 이유
  - `scan_front`: `/api` 그대로 넘기는 중계 + `localhost` 하드코딩 → `problem` 에 "겹칩니다"; 중계만 + 기본값 없는 `VITE_API_URL` → `build_vars == []`, 경고에 이름; 중계만 → `problem is None`
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.** 주석을 지운 `vite.config.{js,ts,mjs,cjs,mts,cts}` 에서 `proxy` 뒤 `{…}` 를 따옴표·괄호 깊이를 세며 잘라 최상위 `,` 로 나눈다. 접두사 허용: `^/[A-Za-z0-9_\-./]{1,60}$`, `..`·`//` 금지. 대상은 `http://localhost|127.0.0.1:포트` 만. 객체 키는 `target changeOrigin secure rewrite` 만, `rewrite` 는 `x => x.replace(/^\/<접두사>/, '')` 만.
- [ ] **Step 4:** `pytest tests/test_stacks_proxy.py tests/test_stacks_scan.py -q` PASS. 커밋 `feat(stacks): Vite·CRA 중계 설정 읽기`.

### Task 3: 함께 배포 판정
**Files:** Create `features/stacks/services.py`; Modify `scheme.py`; Test `tests/test_stacks_plan.py`.

**Interfaces — Consumes:** `Repo_Service.services_repo_detect`, `services_stack_scan_front`. **Produces:**
```python
class Stack_Plan(BaseModel):
    available:bool
    reason:str|None=None
    back:Repo_App|None=None      # 화면 1 + 백엔드 1 로 갈라졌으면 available 과 상관없이 채운다
    front:Repo_App|None=None
    read:Stack_Front|None=None
class Stack_Summary(BaseModel):
    available:bool; reason:str|None=None
    back_dir:str|None=None; back_language:str|None=None; front_dir:str|None=None; framework:str|None=None
    rewrites:list[Stack_Rewrite]=[]     # path 는 레포 기준 ("frontend/src/api.js")
    build_vars:list[str]=[]; proxy:list[str]=[]; warnings:list[str]=[]

Stack_Service.services_stack_is_front(app_path:Path) -> bool
Stack_Service.services_stack_plan(repo_path:Path, detect:Repo_Detect) -> Stack_Plan|None   # 앱이 하나면 None
Stack_Service.services_stack_summary(plan:Stack_Plan|None) -> Stack_Summary|None
```

- [ ] **Step 1: 실패하는 시험**
  - `backend/`(requirements.txt) + `frontend/`(vite) → `available`, `back.app_dir=="backend"`, `front.app_dir=="frontend"`
  - Node 백엔드 `zz-server/`(`start: node index.js`) + `web/`(vite) → 백엔드는 `zz-server`
  - `"start":"react-scripts start"` 인 CRA, `"start":"vite"`, `"start":"serve -s build"` → 화면
  - 앱 1개 → `None`; 앱 3개 → `reason` 에 `3`; 백엔드 2 / 화면 2 / `next start` / Java 백엔드 → `available False` + 서로 다른 한국어 이유
  - 백엔드에 `Dockerfile` → 요약 `warnings` 에 "함께 배포에서는 백엔드의 Dockerfile 을 쓰지 않아요"
  - 화면 읽기가 `problem` → `available False`, `reason == problem`, `back`·`front` 는 채워짐
  - 앱 폴더가 심볼릭 링크(`os.path.islink` 를 monkeypatch) → `available False`
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.** 후보 = 주 앱 + `other_apps`. 화면 = `node` 이고 `scripts.build` 있고 (vite·react-scripts·next export) 이며 `start` 가 없거나 `react-scripts start|craco start|vite( dev| preview)?|(npx )?serve|http-server` 로 시작. 백엔드는 `python`·`node` 정식 지원만.
- [ ] **Step 4:** PASS. 커밋 `feat(stacks): 함께 배포 판정`.

### Task 4: 빌드용 복사본
**Files:** Modify `features/stacks/services.py`; Test `tests/test_stacks_prepare.py`.

**Interfaces — Produces:** `Stack_Service.services_stack_prepare(repo_path:Path, plan:Stack_Plan, workspace:Path) -> list[str]` — `workspace/front`, `workspace/back` 을 새로 만들고(있으면 지움) 화면 복사본에만 주소를 바꾼다. 반환은 바꾼 줄 `"frontend/src/api.js:1  http://localhost:8081 → /api"`.

- [ ] **Step 1: 실패하는 시험**
  - `.git/ node_modules/ .env .env.production a.pem id_rsa .dockerignore Dockerfile` 은 없고 `secrets.py`, `build/helper.py` 는 있다
  - `os.path.islink` 가 참인 파일·폴더는 복사되지 않는다
  - 백엔드 `"."` + 화면 `frontend/` → `back/frontend` 없음. 화면 `"."` + 백엔드 `server/` → `front/server` 없음
  - CRLF 파일을 바꿔도 CRLF 유지, 원본 레포 파일은 그대로, 반환 줄 일치
  - 두 번 불러도 결과가 같다 (`/api` 가 겹쳐 바뀌지 않는다)
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.** `shutil.copytree(ignore=…)`. 제외: 폴더 `.git node_modules .venv venv __pycache__`, 파일 `.env .env.* *.pem *.key *.p12 *.pfx *.jks *.keystore id_rsa* id_ed25519* *.pyc .dockerignore Dockerfile Dockerfile.dw`, 심볼릭 링크 전부, 상대 앱 폴더. 지우기는 `Repo_Service.services_repo_remove`.
- [ ] **Step 4:** PASS. 커밋 `feat(stacks): 빌드용 복사본과 주소 바꾸기`.

### Task 5: Dockerfile·nginx 만들기
**Files:** Create `features/stacks/render.py`, `features/stacks/templates/start.sh`; Modify `features/builds/services.py`; Test `tests/test_stacks_render.py`, `tests/test_builds.py`.

**Interfaces — Produces:**
```python
STACK_PORT=18080; STACK_HEALTH_PATH="/__dw_health"
Stack_Render_Service.services_stack_front_dockerfile(front_path:Path, read:Stack_Front) -> str
Stack_Render_Service.services_stack_health_path(path:str) -> str          # 허용 밖이면 "/"
Stack_Render_Service.services_stack_nginx_conf(read:Stack_Front, back_port:int, back_health_path:str) -> str
Stack_Render_Service.services_stack_final_dockerfile(back_tag:str, front_tag:str, config:dict) -> str
Stack_Render_Service.services_stack_write_front(workspace:Path, read:Stack_Front) -> Path      # workspace/front
Stack_Render_Service.services_stack_write_final(workspace:Path, read:Stack_Front, back_port:int, back_health_path:str,
                                                back_tag:str, front_tag:str, config:dict) -> Path  # workspace/final
Build_Service.services_build_image_config(image_tag:str) -> dict   # docker image inspect --format {{json .Config}}
```

- [ ] **Step 1: 실패하는 시험**
  - 화면: `package-lock.json` → `RUN npm ci --include=dev`; `yarn.lock`·`pnpm-lock.yaml` → `corepack enable` + `--frozen-lockfile`; `build_vars` → `ENV VITE_API_URL=/api` 가 빌드 줄 앞; `cp -r dist/. /dw-out/`; `engines.node: ">=20"` → `FROM node:20-slim`, 기본 22; 이름이 `^[A-Za-z0-9_]+$` 가 아닌 변수는 `ValueError`
  - nginx 기본: `listen 18080`, `location = /__dw_health` + `proxy_pass http://127.0.0.1:8000/health;`, `location /api/`, `proxy_cookie_path ~^/(.+)$ /api/$1;`, `try_files $uri $uri/index.html /index.html;`
  - `back_health_path="/x; } server {"` → 설정에 `server {` 가 한 번뿐이고 `proxy_pass http://127.0.0.1:8000/;`
  - 중계만: `location /api/` 없음, `location ^~ /users`; `strip=True` 면 `rewrite ^/api/?(.*)$ /$1 break;`; CRA: `map "$request_method:$http_accept"` 와 `location @dw_other`
  - `back_port == 18080` → `ValueError("백엔드가 18080 포트를 써서 함께 배포할 수 없어요")`
  - 합치기: `{"User":"app","Cmd":["sh","-c","uvicorn main:app"],"Entrypoint":None}` → `FROM back`, `COPY --from=front /dw-out /dw/www`, `COPY nginx.conf start.sh /dw/`, `USER app`, `ENTRYPOINT ["/bin/bash","/dw/start.sh"]`, `CMD ["sh","-c","uvicorn main:app"]`; `Entrypoint:["docker-entrypoint.sh"], Cmd:["node","x.js"]` → `CMD ["docker-entrypoint.sh","node","x.js"]`; `User:""` → `USER root` 뒤에 다른 `USER` 없음; 둘 다 비면 `ValueError`
  - 쓴 파일에 `\r` 없음. `image_config`: `proc_run` 을 가짜로 두고 인자 목록과 파싱 확인
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.** nginx 골격(권한 없는 사용자로 돈다):
```nginx
pid /tmp/nginx.pid;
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
  # CRA 만: map "$request_method:$http_accept" $dw_spa { default 0; "~^(GET|HEAD):.*text/html" 1; }
  server {
    listen 18080;
    root /dw/www;
    proxy_http_version 1.1;
    proxy_buffering off;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $http_x_forwarded_proto;
    location = /__dw_health { proxy_pass http://127.0.0.1:{port}{health}; }
    location /api/ {
      proxy_pass http://127.0.0.1:{port}/;
      proxy_redirect http://$http_host/ /api/;
      proxy_redirect https://$http_host/ /api/;
      proxy_redirect ~^/(.*)$ /api/$1;
      proxy_cookie_path ~^/(.+)$ /api/$1;
    }
    location = /api { proxy_pass http://127.0.0.1:{port}/; }
    location / { try_files $uri $uri/index.html /index.html; }
    # CRA 는 위 줄 대신:
    #   location = /index.html { }
    #   location / { try_files $uri @dw_other; }
    #   location @dw_other { if ($dw_spa) { rewrite ^ /index.html last; } proxy_pass http://127.0.0.1:{port}; }
  }
}
```
`templates/start.sh` (둘 중 하나가 죽으면 컨테이너가 끝난다):
```bash
#!/bin/bash
"$@" &
nginx -e /dev/stderr -c /dw/nginx.conf -g 'daemon off;' &
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT
wait -n
code=$?
kill $(jobs -p) 2>/dev/null
wait
exit $(( code == 0 ? 1 : code ))
```
합치기 Dockerfile 의 설치 줄: `RUN (command -v apt-get >/dev/null && apt-get update && apt-get install -y --no-install-recommends nginx && rm -rf /var/lib/apt/lists/*) || apk add --no-cache nginx bash`
- [ ] **Step 4:** `pytest tests/test_stacks_render.py tests/test_builds.py -q` PASS. 커밋 `feat(stacks): 화면 Dockerfile·nginx·합치기`.

### Task 6: 시험 앱과 내 PC 확인 (요금 없음, Docker Desktop 필요)
**Files:** Create `tests/fixtures/fullstack_app/backend/{main.py,requirements.txt}`, `…/frontend/{package.json,index.html,vite.config.js,src/main.jsx,src/api.js}`, `scripts/stack_local_check.py`.

**Interfaces — Consumes:** Task 3~5, `Build_Service`, `Dockerfile_Service.services_dockerfile_generate`(LLM 끔).

- [ ] **Step 1: 시험 앱.** 화면: React(Vite), `src/api.js` 에 `const API="http://localhost:8081"`, 항목 목록·추가. 백엔드: FastAPI + PostgreSQL(`DATABASE_URL`), `GET /`(200), `GET·POST /items`, `GET /boards/`(`/boards` 는 이동), `GET /out`(`https://example.com` 으로 이동), `POST /login`(`Path=/me` 쿠키), `GET /me`, `GET /crash`(`os._exit(1)`). `LOCAL_CHECK` 같은 시험 전용 분기는 넣지 않는다.
- [ ] **Step 2: 확인 스크립트.** 임시 폴더에 복사 → 판정 → 복사본 → 세 번 빌드 → `dw-stackcheck-` 접두어의 네트워크·postgres·앱 컨테이너 실행 → 항목별 `OK/FAIL` 출력, 하나라도 FAIL 이면 exit 1. 자기가 만든 컨테이너·네트워크·이미지만 `finally` 에서 지운다.
  확인: `판정 available·바꿀 곳 1` · `/` 가 화면 · `/some/route` 새로고침이 `index.html` · `/__dw_health` 200 · `/api/items` 왕복 · `/api/boards` 이동이 `/api/boards/` · `/api/out` 이동이 `https://example.com` 그대로 · `/api/login` 쿠키 `Path=/api/me` · `/api/crash` 뒤 20초 안에 컨테이너 종료.
  이어서 `Stack_Front` 를 직접 만들어 중계(그대로·떼기)·CRA 모드로 합치기를 다시 빌드해 경로 전달과 `Accept: text/html` 분기를 확인한다.
- [ ] **Step 3:** `.venv/Scripts/python.exe scripts/stack_local_check.py` → 모두 OK. 실패하면 Task 1~5 를 고치고 해당 시험을 더한다. `docker version` 이 답하지 않으면 소유자에게 Docker Desktop 을 켜 달라고 알린다.
- [ ] **Step 4:** 커밋 `test(stacks): 시험 앱과 내 PC 합친 이미지 확인`. 출력은 `docs/worklog/` 에 옮긴다.

### Task 7: 저장과 API
**Files:** Modify `features/deploys/{models.py,scheme.py,services.py}`, `shared/database.py`, `features/advice/{scheme.py,services.py}`, `docs/api-spec.md`; Test `tests/test_deploys_api.py`, `tests/test_advice.py`.

**Interfaces — Produces:** `deploys.app_mode`(String(10), `single|fullstack`), `front_dir`(String(255)), `back_port`(int), `back_health_path`(String(255)) — 모두 nullable, `ENSURE_COLUMNS["deploys"]` 에 추가. `Deploy_Create.app_mode: Literal['single','fullstack']|None`. `Deploy_In_DB.app_mode·front_dir`. `Deploy_Advice.fullstack: Stack_Summary|None`.

- [ ] **Step 1: 실패하는 시험**
  - `POST /api/deploys` `app_mode:"fullstack"` → 응답에 그대로; `"both"` → 422; 생략 → `null`
  - 옛 표(네 열 없음)에 `ensure_columns` → 네 열이 더해진다
  - 분석: 두 앱 폴더 → `fullstack.available`, `language == "python"`; 앱 하나 → `fullstack is None`; 백엔드 루트 + `frontend/` 의 `VITE_API_URL` 은 환경변수 수에 없다; 분석 뒤 `_stack` 임시 폴더가 남지 않는다
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.** `services_deploy_create` 가 `Deploy_Create` 를 다시 만드는 곳에 `app_mode` 를 넘긴다. `services_advice_inspect`: `plan.available` 일 때만 `detect=plan.back` 이고 `repo_path.parent / f"{repo_path.name}_stack"` 복사본의 `back/` 를 읽고 `finally` 에서 지운다. `docs/api-spec.md` 에 요청 필드와 `fullstack` 응답 모양을 적는다.
- [ ] **Step 4:** `pytest tests/test_deploys_api.py tests/test_advice.py -q` PASS. 커밋 `feat(deploys): 함께 배포 선택 저장과 분석 응답`.

### Task 8: 파이프라인
**Files:** Modify `features/deploys/pipeline.py`, `features/explains/services.py`; Test `tests/test_pipeline_stack.py`, `tests/test_explains.py`.

**Interfaces — Consumes:** Task 3~5, 7. **Produces:**
```python
Deploy_Pipeline.pipeline_dockerfile_fields(result:Dockerfile_Result, fullstack:bool) -> dict
# 함께: dockerfile, dockerfile_source, port=STACK_PORT, health_check_path=STACK_HEALTH_PATH, back_port=result.port, back_health_path=result.health_check_path
# 아니면: 지금처럼 port·health_check_path 는 result 값
```

- [ ] **Step 1: 실패하는 시험** (`services_repo_clone` 가짜가 `dest` 에 시험 앱 파일을 쓴다. `services_build_image` 는 `(폴더 이름, 태그)` 를 모은다. `image_config`·push·Express 는 가짜)
  - 처음 배포: 빌드가 `front` → `back` → `final` 순서와 위 태그; `services_express_create` 의 포트·경로 인자가 `18080`·`/__dw_health`; 기록 `back_port==8000`, `port==18080`, `app_dir=="backend"`, `front_dir=="frontend"`; 로그에 바꾼 줄
  - 화면 빌드 `Proc_Error` → `failed`/`building`, `error_msg` 에 "화면 빌드에 실패했어요", 백엔드 빌드·`services_dockerfile_fix` 안 불림
  - 백엔드 빌드 1회 실패 + `dockerfile_fix` 가 `port=9000` → `back_port==9000`, `port==18080`
  - `error_step="deploying"` 이어하기: 복사본 없이 Express 에 `18080`
  - `error_step="building"` 이어하기: 저장된 Dockerfile 로 `back` 빌드, `final/nginx.conf` 에 저장된 `back_port`
  - 화면 폴더가 사라진 커밋 → `failed`/`analyzing`, 문구에 "함께 배포"
  - `app_mode=None` 두 앱 레포 → 빌드 1번, 포트는 백엔드 값 (지금 동작)
  - `app_mode="single"` + Node 백엔드가 이름순으로 뒤 → 백엔드가 배포된다
  - 해설: `services_explain_by_rule("화면 빌드에 실패했어요 … npm ERR!")` 의 `summary == "화면(프론트) 빌드가 실패했습니다."`
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현.**
  - `analyzing`: `app_mode` 가 있으면 `services_stack_plan`. `fullstack` 인데 `None`·`available False` → `ValueError(f"함께 배포를 할 수 없어요 - {이유}")`. `fullstack`·`single` 모두 `plan.back` 이 있으면 `detect` 로 쓴다. `front_dir` 저장. `app_mode` 없음은 지금 그대로(두 앱이면 이유 한 줄만 로그에 더한다).
  - 함께 배포이고 `resume_index <= 3`: 판정 → `services_stack_prepare(repo_path, plan, settings.work_path / f"stack_{d_id}")`, `app_path=…/back`, 바꾼 줄·경고를 로그에. `has_dockerfile=False`. `resume_index > 3` 이면 Dockerfile 을 쓰지 않는다.
  - 저장된 값으로 `result` 를 만들 때 함께 배포는 `back_port`·`back_health_path`.
  - `building`: 화면 빌드(`Proc_Error` 는 Docker 에 못 닿는 오류면 그대로, 아니면 `Proc_Error("화면 빌드에 실패했어요. {front_dir} 의 코드를 확인해 주세요 (자동으로 고치지 않아요)", e.output)`) → 지금의 반복문(백엔드 태그, DB 인증서 줄 포함) → `image_config` → 합치기 빌드. 수정 저장 두 곳은 `pipeline_dockerfile_fields`.
  - 배포: Express 에 `deploy.app_mode` 에 따라 공개 값을 넘긴다. 로컬 이미지 정리에 `-front`·`-back` 추가.
  - `LIVE_SNAPSHOT_FIELDS` 에 `front_dir back_port back_health_path`.
  - `EXPLAIN_RULES` 맨 앞에 화면 빌드 규칙.
- [ ] **Step 4:** `pytest tests/test_pipeline_stack.py tests/test_pipeline.py tests/test_pipeline_env.py tests/test_pipeline_database.py tests/test_explains.py -q` PASS. 커밋 `feat(deploys): 함께 배포 파이프라인`.

### Task 9: 웹 분석 화면
**Files:** Create `features/stacks/ui/{fullstackLogic.js,FullstackOption.jsx}`; Modify `features/advice/ui/AdvicePanel.jsx`, `features/deploys/ui/DeployForm.jsx`, `docs/ui-spec.md`; Test `tests/web/fullstackLogic.test.js`.

**Interfaces — Produces:** `fullstackInitial(summary) -> ''|'fullstack'`, `fullstackCanDeploy(summary, mode) -> boolean`, `fullstackOptions(summary, mode) -> {}|{app_mode}`.

- [ ] **Step 1: 실패하는 시험:** 바꿀 곳 있음 → 처음 `''`, 고르기 전 `canDeploy false`; 바꿀 곳 없음 → `'fullstack'`; `available false`·`null` → `''`, `canDeploy true`, `options {}`; `'single'` → `{app_mode:'single'}`
- [ ] **Step 2:** `npm run test:web` FAIL.
- [ ] **Step 3: 구현.** 스펙 "5. 고르는 곳"의 모양: 제목 `화면 + API`, `백엔드 {dir} ({language}) · 화면 {dir} ({framework})`, `바꿀 곳 N곳` + `경로:줄  이전 → /api`, `/api 를 넣는 빌드 변수`, 경고 목록, 라디오 `화면까지 함께 배포`(바꿀 곳이 있으면 ` (위 주소를 바꿔서 빌드)`)·`백엔드만 배포`. 불가하면 이유 한 줄만. 긴 경로는 줄바꿈하고 자르지 않는다. `DeployForm` 은 입력이 바뀌면 선택을 비우고, 배포 버튼은 `canDeploy` 도 본다.
- [ ] **Step 4:** `npm run test:web` 와 `npm run build` PASS. 모의 `/api/**` Playwright 로 320·390·1280 라이트·다크에서 넘침·잘림 없음과 버튼 잠김 확인. 커밋 `feat(web): 화면+API 선택`.

### Task 10: 앱 분석 화면
**Files:** Create `app/src/fullstackLogic.js`, `app/src/components/FullstackOption.js`; Modify `app/src/components/AdvicePanel.js`, `app/app/new.js`, `app/src/api.js`, `app/README.md`; Test `app/src/__tests__/{fullstack.test.js,NewDeploy.test.js}`.

**Interfaces — Consumes:** Task 9 의 세 함수와 같은 이름·동작(`databaseLogic.drift.test.js` 처럼 웹과 어긋남 시험을 둔다). `deployApi.create(repo_url, branch, aws_account_id, github_installation_id, options)`.

- [ ] **Step 1: 실패하는 시험:** 바꿀 곳이 있으면 `이 레포로 배포` 가 잠기고, 고르면 본문에 `app_mode`; 바꿀 곳이 없으면 바로 `app_mode:'fullstack'`; `fullstack:null` 이면 본문이 지금과 같다; 다시 분석하면 선택이 비워진다
- [ ] **Step 2:** `cd app && npx jest fullstack NewDeploy` FAIL.
- [ ] **Step 3: 구현.** `react-native` 의 `Text` 를 직접 쓰지 않는다. 글을 자르지 않는다.
- [ ] **Step 4:** 위 명령 PASS. 커밋 `feat(app): 화면+API 선택`.

### Task 11: MCP
**Files:** Modify `features/mcp/{services.py,server.py}`, `README.md`; Test `tests/test_mcp.py`, `tests/test_mcp_server.py`.

**Interfaces — Produces:** `services_mcp_deploy(..., app_mode:str|None=None)`(맨 뒤 인자), `Mcp_Service.services_mcp_stack_lines(advice:dict, app_mode:str|None) -> list[str]`, `ADVICE_FIELDS` 에 `fullstack`.

- [ ] **Step 1: 실패하는 시험:** `analyze` 결과의 `fullstack` 문자열은 `guard_text_clip` 을 거치고 `notice` 가 붙는다; 미리보기에 바꿀 곳 줄; `app_mode` 없이 가능한 레포 → "함께 배포하려면 사용자에게 물어 app_mode='fullstack'"; `fullstack` 인데 불가 → `Wizard_Error`(토큰 발급 없음); 토큰 호출 본문에 `app_mode`, 다른 `app_mode` 로는 토큰이 거절; `"both"` → `Wizard_Error`
- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3: 구현** (`db_mode` 와 같은 방식, 도구 설명에 `app_mode` 한 문장).
- [ ] **Step 4:** `pytest tests/test_mcp.py tests/test_mcp_server.py tests/test_mcp_sdk.py -q` PASS. 커밋 `feat(mcp): 함께 배포 선택`.

### Task 12: 문서와 전체 확인
**Files:** Modify `docs/{architecture.md,features.md,milestones.md}`, `HISTORY.md`, `docs/worklog/<날짜>.md`.

- [ ] **Step 1:** 문서에 `stacks` 의 책임·세 번 빌드·새 열 4개를 적는다. `milestones.md` M8 은 `🟨 코드 있음 · 실제 AWS 미확인`.
- [ ] **Step 2:** 하나씩 실행하고 숫자를 기록: `pytest` → `npm run test:web` → `npm run build` → `cd app && npx jest` → `npx expo export --platform web` → `python scripts/stack_local_check.py`.
- [ ] **Step 3:** 전체 브랜치 리뷰 → 수정 → `test` 에 `--no-ff` 병합. 커밋 `docs: M8 코드 반영`.

### Task 13: 실제 AWS 합격 시험 (소유자 승인 필요)
- [ ] **Step 1:** `AskUserQuestion` 으로 (a) 시험 앱을 넣을 private GitHub 레포 `kjfcvx12/deploy-test-app-fullstack` 생성, (b) 요금(Express 서비스 + 작은 RDS, 약 30분) 승인. 거절이면 여기서 멈춘다.
- [ ] **Step 2:** `aws login` → `python scripts/check_aws.py` → 서버 켜기 → 분석(바꿀 곳 1곳) → 함께 배포 → `running` → 브라우저에서 화면·새로고침·항목 추가.
- [ ] **Step 3:** [멈춤] → [다시 켜기] 뒤 항목이 남아 있는지 → [삭제] → `python scripts/session_end.py` 로 남은 것 확인.
- [ ] **Step 4:** 결과를 `docs/milestones.md`·worklog 에 적고, 레포를 지울지 다시 묻는다. 커밋 `docs: M8 실제 합격 결과`.
