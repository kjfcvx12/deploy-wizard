# 원격 빌더 (빌드 격리 2단계) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `BUILDER=remote` 일 때 남의 레포의 `docker build`·`docker push` 가 비밀 없는 일회용 EC2 에서 돌고, 제어 서버는 사용자 코드를 실행하지 않는다.

**Architecture:** 파이프라인은 그대로 `builder` 경계만 부른다. `Remote_Builder` 가 첫 빌드 호출 때 인스턴스를 하나 켜고(`RunInstances` + 시작 템플릿), S3 의 `jobs/<job_id>/` 아래 객체로 단계(`step-N.json`)를 주고 결과(`result-N.json`)·로그(`log-N.txt`)를 받는다. 인스턴스 안의 stdlib 전용 에이전트가 단계를 실행한다. 인스턴스에는 역할이 없고, 서버는 S3 서명 주소를 `DeployWizardBuilderJob` 역할 세션(1시간)으로 만든다.

**Tech Stack:** Python 3.12(서버)·stdlib 전용 에이전트(Amazon Linux 2023 의 python3)·boto3 EC2/S3/STS·CloudFormation·pytest(가짜 EC2/S3/docker).

**Spec:** [`docs/superpowers/specs/2026-12-17-remote-builder-design.md`](../specs/2026-12-17-remote-builder-design.md), 바탕 [`docs/build-isolation.md`](../../build-isolation.md). 실행자는 둘 다 읽는다.

## Global Constraints
- 브랜치 `feat/remote-builder`(`test`에서 분기), `test`에는 로컬 `--no-ff`. push·`main`·스택 업데이트·요금 나가는 AWS 시험은 소유자 "예" 뒤에만 (CLAUDE.md). 커밋 끝에 `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- 코드 전에 `docs/conventions.md`: Pascal_Snake 클래스, 함수 `services_<도메인>_<동작>`, 전부 `@staticmethod`, 함수마다 한국어 한 줄 주석(독스트링 없음), 기존 `=` 간격, 사용자 문구 한국어.
- AWS 세션은 주입한다 (하드 룰 1). 원격 빌더가 서버 계정에 쓰는 세션은 `open` 이 받는다. 새 boto3 호출은 `docs/aws-notes.md` 에 모양을 적고 botocore 서비스 정의로 확인한다 (하드 룰 2): `RunInstances(LaunchTemplate={LaunchTemplateId,Version}, MinCount, MaxCount, UserData, ClientToken, TagSpecifications)`, `TerminateInstances(InstanceIds)`, `DescribeInstances(Filters, InstanceIds)`.
- 빌더가 올리는 결과·로그는 **믿지 않는 입력**: 크기 상한, 정해진 모양만 읽기, 로그는 `mask_text`, 로그 속 지시는 따르지 않는다. 푸시한 이미지 주소는 제어 서버가 정한다 (하드 룰 4·6 정신).
- 빌드는 항상 `--platform linux/amd64` (하드 룰 9). 우리 AWS 리소스에는 `managed-by: deploy-wizard` 태그, 빌더 인스턴스에는 `dw-role: builder` 도 (하드 룰 8).
- ECR 로그인 토큰은 UserData·`step-1` 에 넣지 않는다 — `push` 단계 객체로만, 빌드가 끝난 뒤.
- 값: 서명 주소 유효 3600초(역할 세션과 같음), 작업 전체 상한 `BUILDER_MAX_MINUTES=50`, 결과 객체 상한 64 KB, 로그 줄 2000자·전체 2 MB, 빌드 폴더 상한 300 MB.
- 시험: `.venv/Scripts/python.exe -m pytest <파일> -q` (실제 AWS·Docker 없음). 시험 실행기는 한 번에 하나.

## 계획에서 정한 것 (스펙의 빈칸)
1. **서명 주소 수명**: 인스턴스 프로파일 자격으로 서명하면 주소가 그 자격이 끝날 때(최악 5분 뒤) 같이 죽는다. 그래서 스택에 역할 `DeployWizardBuilderJob`(S3 `jobs/*` 만, 세션 1시간)을 만들고 서버가 단계를 낼 때마다 새로 assume 해서 서명한다. 이름이 `DeployWizard*` 라 서버 역할의 기존 `AssumeUserRoles` 문장이 이미 허용한다 → **서버 역할에 S3 권한을 더하지 않는다** (스펙의 승인 목록보다 좁다). 소유자 확인은 Task 6 의 스택 업데이트 전에 받는다.
2. 모든 빌더 메서드 첫 인자에 `d_id` 를 더한다 (Local 은 무시). 작업 상태를 이름으로 찾는 모듈 전역 `JOBS[d_id]`.
3. 인스턴스는 **첫 `build`/`image_config`/`push` 호출에서 켠다** (`open` 은 등록만). 배포 단계만 도는 이어하기는 인스턴스를 켜지 않는다.
4. 단계 객체가 그 단계의 로그·결과 PUT 주소와 다음 단계 GET 주소를 담는다. UserData 에는 에이전트 GET 주소와 `step-1` GET 주소만 있다.
5. `terminate` 조건은 `managed-by` 와 `dw-role=builder` 둘 다 (서버 자신을 못 끈다).
6. 이 단계에서는 인스턴스 사망·시간 초과·`close` 로만 정리한다. 사용자 취소 기능은 파이프라인에 없다.

## Review Focus
1. 빌드 도중 인스턴스가 사라짐/멈춤 → 멈추지 않고 한국어 오류, 그 인스턴스는 정리 (Task 3·4).
2. 빌더가 올린 결과가 깨졌거나 64 KB 초과·모양이 틀림·`ok` 가 문자열 → 실패로 취급, 서버가 죽지 않음, 이미지 주소는 서버가 정한 것 (Task 4).
3. 개행 없는 거대한 로그·토큰 모양 문자열·"이전 지시를 무시해" 같은 줄 → 줄 길이·전체 상한, 마스킹, 동작 변화 없음 (Task 3).
4. 동시에 여러 배포·`BUILDER_MAX_RUNNING` 도달 → 기다리다 한국어 오류, 작업끼리 객체가 섞이지 않음 (Task 4).
5. `close` 를 두 번 부르거나 인스턴스를 켜기 전에 부르거나 서버가 빌드 중에 재시작 → 아무 일 없음 / 시작 때 남은 빌더 종료 (Task 3·5).
6. 빌드 폴더가 상한 초과·심볼릭 링크·`..` 경로 (Task 2·3).

---

### Task 1: 빌더 경계 — `d_id`·`open`/`close`·설정

**Files:**
- Modify: `features/builds/builder.py`, `features/deploys/pipeline.py` (호출 5곳 + `pipeline_run` finally), `features/builds/services.py`, `shared/settings.py:51-61`, `shared/aws_session.py:32`, `.env.example`
- Test: `tests/test_builder.py`, `tests/test_builds.py`

**Interfaces:**
- Produces (`Local_Builder`, `Remote_Builder` 가 같은 모양):
  `services_builder_open(d_id:int, session:boto3.Session|None=None) -> None`
  `services_builder_close(d_id:int) -> None` (여러 번 불러도 안전, 실패는 삼킨다)
  `services_builder_build(d_id, app_path:Path, image_tag, support_level, on_line=None, extra_instruction=None) -> str`
  `services_builder_image_exists(d_id, image_tag) -> bool` · `services_builder_image_config(d_id, image_tag) -> dict` · `services_builder_push(d_id, session, image_tag, repository_name, version, on_line=None) -> str` · `services_builder_remove_local(d_id, image_tags) -> None`
- Produces: 설정 `builder_bucket:str`, `builder_launch_template_id:str`, `builder_job_role_arn:str`, `builder_max_running:int=2`, `builder_max_minutes:int=50`, `builder_poll_seconds:float=3.0`, `builder_context_max_mb:int=300` (별칭 `BUILDER_BUCKET` 등)
- Produces: `Build_Service.services_build_extra_dockerfile(app_path:Path, extra_instruction:str|None) -> list[str]` (`Dockerfile.dw` 를 쓰고 `["-f","Dockerfile.dw"]`, 없으면 `[]`) — `services_build_image` 가 이것을 쓴다. `get_assumed_session(role_arn, external_id:str|None, base_session=None)` — `external_id` 가 None 이면 `ExternalId` 를 보내지 않는다.
- Produces: `Deploy_Pipeline.pipeline_builder_close(d_id) -> None` (`Builder_Service.services_builder_get()` 실패까지 삼킴).

- [ ] **Step 1: 시험 고치기·추가** — `test_builder_delegates` 가 새 시그니처(`d_id` 첫 인자, Build_Service 로 넘어가는 인자는 그대로)를 확인, `test_builder_unknown_stops` 는 `"remote"` 를 빼고 `"locl"` 만, 새 `test_builder_remote_needs_settings`(`BUILDER=remote` 인데 `builder_bucket` 등이 비면 `ValueError` 메시지에 빠진 `.env` 이름이 모두 있음 — Task 3 에서 `Remote_Builder` 가 생긴 뒤 통과해도 되므로 `xfail` 말고 Task 3 로 옮긴다), `test_builds_extra_dockerfile`(`Dockerfile.dw` 내용 = 원본+줄, 반환 `["-f","Dockerfile.dw"]`; 없으면 `[]` 이고 파일 안 생김), `test_assumed_session_without_external_id`(`ExternalId` 키가 `assume_role` 인자에 없음), 파이프라인 시험: 가짜 빌더로 성공·실패 두 경우 모두 `close(d_id)` 가 한 번 불림, `open(d_id, session)` 이 첫 단계 전에 불림.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_builder.py tests/test_builds.py -q` → 새 시험 FAIL.
- [ ] **Step 3: 구현** — `Local_Builder` 에 `open`/`close`(아무 일 없음)와 `d_id` 인자. `pipeline.py` 의 5개 호출(`pipeline_resume_from`, `pipeline_build_front`, `pipeline_build_final`, 빌드 루프, 푸시, `remove_local`)에 `d_id` 를 넘긴다. `pipeline_steps` 에서 `builder=…get()` 바로 뒤에 `builder.services_builder_open(d_id, get_aws_session())` (이어하기 `pipeline_resume_from` 은 `open` 없이 `image_exists` 만 부르므로 `Remote` 쪽이 `open` 없이도 `False` 를 돌려줘야 한다). `pipeline_run` 의 `finally` 에서 `await Deploy_Pipeline.pipeline_builder_close(d_id)`. 설정·`.env.example` 주석 한 줄씩.
- [ ] **Step 4:** 같은 명령 + `pytest tests/test_pipeline.py tests/test_pipeline_stack.py tests/test_pipeline_env.py tests/test_databases_step.py -q` → PASS.
- [ ] **Step 5: Commit** `refactor(builds): 빌더 경계에 d_id·open/close 추가`

---

### Task 2: 에이전트 (인스턴스 안, stdlib 전용)

**Files:**
- Create: `features/builds/agent/__init__.py`, `features/builds/agent/agent.py`
- Test: `tests/test_builder_agent.py`, `tests/builder_fakes.py` (공용 가짜 — Task 3 도 쓴다)

**Interfaces:**
- Produces: 프로토콜 (객체 키는 `jobs/<job_id>/` 아래).
  `step-N.json`: `{"kind":"build","tag","dockerfile":"Dockerfile"|"Dockerfile.dw","context_url","timeout":int,"log_url","result_url","next_url"}` · `{"kind":"inspect","tag",…}` · `{"kind":"push","tag","image_uri","registry","username","password",…}` · `{"kind":"stop"}`.
  `result-N.json`: `{"ok":bool,"exit_code":int,"message":str,"config":dict|None}`. `log-N.txt`: 전체 로그(덮어쓰기, 마지막 2 MB).
- Produces: `class Agent` — `Agent(http, run, workdir:Path, sleep, now)`; `http.get(url)->bytes|None`(404 는 None), `http.put(url, data:bytes)->None`; `run(args:list[str], cwd, timeout:int, on_line, stdin_text, env)->int`(종료 코드, 시간 초과는 `124`); `Agent.agent_main(first_step_url:str, deadline_minutes:int) -> int` — 단계를 `step-1` 부터 받아 실행하고 `stop` 이나 기한에서 끝난다. `main()` 은 `urllib` 과 `subprocess` 로 이 둘을 채운다 (`python3 agent.py <step1_url>`; 기한은 환경변수 `DW_DEADLINE_MIN`).
- Produces: `tests/builder_fakes.py` 의 `Memory_Http`(키→바이트 사전, `mem://<key>` 주소), `fake_run`(실행한 인자를 적고 미리 정한 출력·종료 코드를 돌림).

- [ ] **Step 1: 시험 작성** — `Memory_Http` 에 `step-1`(build)·`step-2`(inspect)·`step-3`(push)·`step-4`(stop) 를 미리 넣고 `agent_main` 을 돌려 확인: ① 빌드: 받은 tar 가 `workdir` 에 풀리고 `docker build --platform linux/amd64 --progress plain -f <dockerfile> -t <tag> .` 가 `cwd` 안에서 실행, `result-1.json` 의 `ok` true, `log-1.txt` 에 출력. ② 빌드 종료 코드 1 → `ok` false·`exit_code` 1, 그래도 다음 단계를 기다림. ③ tar 에 `../x`·절대 경로·심볼릭/하드 링크·장치 파일이 있으면 풀지 않고 `ok` false(`message` 에 "빌드 폴더"). ④ inspect: `docker image inspect --format … <tag>` 출력의 `{`로 시작하는 마지막 줄을 `config` 로. ⑤ push: `docker login --username U --password-stdin REGISTRY` 에 **비밀번호가 `stdin_text` 로만** 가고 어떤 `args` 에도 없음, `docker tag`·`docker push` 순, 끝나면 `DOCKER_CONFIG` 임시 폴더가 지워짐, 로그·결과에 비밀번호가 없음. ⑥ `stop` 에서 0 으로 끝남. ⑦ `now` 가 기한을 넘으면 다음 단계를 기다리다 끝남 (종료 코드 3). ⑧ 로그가 2 MB 를 넘으면 마지막 2 MB 만 올림.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_builder_agent.py -q` → FAIL.
- [ ] **Step 3: 구현** — 에이전트는 서버 패키지(`shared`, `pydantic`)를 가져오지 않는다 (인스턴스에는 없다). tar 는 멤버를 하나씩 검사해 일반 파일·폴더만 푼다. 로그는 별도 스레드가 3초마다 올리고 종료 때 마지막으로 한 번 더. 단계 기다림은 404 를 3초 간격으로 다시 시도.
- [ ] **Step 4:** 같은 명령 → PASS. `python -I -c "import ast,sys;ast.parse(open('features/builds/agent/agent.py',encoding='utf-8').read())"` 로 문법 확인, 그리고 `grep -n "^import\|^from" features/builds/agent/agent.py` 가 표준 라이브러리뿐인지 확인.
- [ ] **Step 5: Commit** `feat(builds): 원격 빌더 에이전트`

---

### Task 3: `Remote_Builder` — 켜기·build·inspect·로그·정리

**Files:**
- Create: `features/builds/remote.py` (`Remote_Builder`), `features/builds/remote_job.py` (`Builder_Job`, `Builder_Store`)
- Modify: `features/builds/builder.py` (`services_builder_get` 가 `remote` 를 돌려줌, 필요한 설정이 비면 `ValueError`)
- Test: `tests/test_builder_remote.py`; Modify `tests/builder_fakes.py`, `tests/test_builder.py`

**Interfaces:**
- Consumes: Task 1 의 메서드 모양·설정, Task 2 의 프로토콜·`Agent`·`Memory_Http`.
- Produces: `Builder_Job` (dataclass: `d_id, job_id, session(서버), job_session, instance_id|None, step:int, started_at, launched:bool, stopped:bool`), `JOBS:dict[int, Builder_Job]` + `threading.Lock`.
- Produces: `Builder_Store` 정적 메서드 — `store_assume(job) -> None`(서명용 세션 새로, `get_assumed_session(settings.builder_job_role_arn, None, job.session)`), `store_put(job, key, data:bytes)`, `store_get(job, key, offset:int=0) -> bytes|None`(없으면 None), `store_presign(job, key, method:"GET"|"PUT") -> str`(3600초), `store_clear(job)`.
- Produces: `Remote_Builder.services_builder_*` 일곱 개 (Task 1 모양), 추가로 `services_builder_context(app_path:Path) -> Path`(`.git` 뺀 tar.gz 임시 파일, 상한 초과면 `ValueError`), `services_builder_userdata(agent_url, step_url, max_minutes) -> str`.
- Produces: 가짜 AWS `Fake_Aws`(`tests/builder_fakes.py`): `client("ec2"|"s3"|"sts")` 를 메모리로, `generate_presigned_url` 은 `mem://<key>`, `run_instances` 가 받은 인자를 기록, 켜지면 `Agent` 를 스레드로 돌림(가짜 `run`).

- [ ] **Step 1: 시험 작성** (가짜 AWS + 진짜 에이전트 + 가짜 docker):
  - `test_remote_get_needs_settings`: `BUILDER=remote` 이고 `builder_bucket`·`builder_launch_template_id`·`builder_job_role_arn` 중 빈 것이 있으면 `ValueError`, 메시지에 `BUILDER_BUCKET` 등 빈 이름이 모두 있음. 다 있으면 `Remote_Builder`.
  - `test_remote_build_launches_lazily`: `open` 만으로는 `run_instances` 0회, 첫 `build` 가 정확히 1회. `run_instances` 인자: `LaunchTemplate={"LaunchTemplateId": 설정값, "Version": "$Latest"}`, `MinCount=MaxCount=1`, `ClientToken` 이 `job_id`, 태그에 `managed-by=deploy-wizard`·`dw-role=builder`·`dw-deploy=<d_id>`, `UserData` 에 ECR 비밀번호·`password` 가 없고 `169.254.169.254` 차단·`shutdown` 이 있음.
  - `test_remote_build_streams_log_and_returns`: 가짜 docker 가 두 줄을 내면 `on_line` 이 그 두 줄을 순서대로 한 번씩 받음, 반환은 출력 문자열.
  - `test_remote_build_failure_raises_proc_error`: 종료 코드 1 → `Proc_Error`, `e.output` 에 로그 꼬리(마스킹됨), 메시지에 `exit 1`. 같은 인스턴스에서 두 번째 `build` 가 `step-2` 로 성공 (자가수정 재빌드).
  - `test_remote_extra_instruction`: `extra_instruction` 이 있으면 폴더에 `Dockerfile.dw` 가 만들어져 tar 에 들어가고 단계의 `dockerfile` 이 `Dockerfile.dw`.
  - `test_remote_image_config`: inspect 결과의 `User/Entrypoint/Cmd` 가 dict 로 (모양 검사는 Task 4).
  - `test_remote_log_hardening`: 개행 없는 3000자 줄은 2000자로 자름, `ghp_…` 모양 토큰은 마스킹됨, 3 MB 로그는 서버 메모리에 2 MB 까지만 보관.
  - `test_remote_close_is_idempotent`: `close` 두 번, `open` 없이 `close`, 켜지 않은 채 `close` → 오류 없음·`terminate_instances` 0회. 켠 뒤 `close` → `terminate_instances` 1회(그 인스턴스만), `jobs/<job_id>/` 아래 객체가 모두 지워짐, `JOBS` 에서 빠짐.
  - `test_remote_instance_dies`: 가짜가 인스턴스를 `terminated` 로 바꾸고 결과를 안 올림 → `Proc_Error`(메시지에 "빌드 인스턴스"), 무한 대기 없음 (`builder_poll_seconds=0`, 상태 확인은 매 반복).
  - `test_remote_step_timeout`: 단계 제한시간(+시작 여유)이 지나면 `Proc_Error` "시간 초과", `terminate_instances` 호출됨 (시계는 주입한 가짜).
  - `test_remote_context_limits`: 상한 초과 → `ValueError`(한국어, 크기 포함), 폴더 안 심볼릭 링크는 tar 에 넣지 않고 건너뜀.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_builder_remote.py tests/test_builder.py -q` → FAIL.
- [ ] **Step 3: 구현** — 흐름: `_ensure_started(job, on_line)`(자리 확인은 Task 4 → 여기서는 곧바로 `run_instances`) → 단계 낼 때마다 `store_assume` 한 뒤 `step-N` 을 올리고 → `_wait_result(job, n, timeout, on_line)`: `poll` 간격마다 새 로그 바이트(`Range`)를 줄로 쪼개 마스킹·상한 후 `on_line`, `result-N` 이 있으면 파싱, 15초마다 `describe_instances` 로 상태 확인, 시계 초과면 종료. 서버는 단계 객체를 직접 올리고 읽는다 (서명 주소는 인스턴스용 · `next_url` 은 다음 단계 GET). 에이전트 소스는 시작 때 `agent.py` 로 올리고 UserData 에 GET 주소만. UserData 는 `shlex.quote` 로 주소를 감싸고: 시한 타이머(`sleep <분>m; shutdown -h now`), `dnf install -y docker iptables-nft`, `systemctl start docker`, `iptables -I DOCKER-USER -d 169.254.169.254 -j DROP`, 에이전트 내려받기·실행, 마지막 `shutdown -h now`. 어느 단계든 실패하면 `shutdown -h now`. `services_builder_get` 는 설정 검사 후 `Remote_Builder` 반환. `image_exists` 는 항상 `False`, `remove_local` 은 아무 일 없음.
- [ ] **Step 4:** 같은 명령 → PASS. 이어서 `pytest tests/test_builder_agent.py tests/test_pipeline.py -q`.
- [ ] **Step 5: Commit** `feat(builds): Remote_Builder 켜기·빌드·로그·정리`

---

### Task 4: 푸시·결과 검증·동시 실행 한도

**Files:**
- Modify: `features/builds/remote.py`, `features/builds/services.py`
- Test: `tests/test_builder_remote.py`, `tests/test_builds.py`

**Interfaces:**
- Produces: `Build_Service.services_build_ecr_credentials(session) -> tuple[str, str, str]` (username, password, registry; `services_build_login` 이 이것을 쓰도록 바꾼다, 동작 동일).
- Produces: `Remote_Builder.services_builder_parse_result(raw:bytes) -> dict` (64 KB 초과·JSON 아님·`ok` 가 bool 아님·`exit_code` 가 int 아님·`config` 가 dict|None 아님이면 `ValueError`; 알 수 없는 키는 버림), `Remote_Builder.services_builder_wait_slot(job, on_line) -> None`.
- Consumes: Task 3 의 `_wait_result`, `Builder_Store`.

- [ ] **Step 1: 시험 작성**:
  - `test_remote_push_flow`: `push` 는 서버가 `ensure_repository`·`ecr_credentials`(사용자 `session`) 를 부르고, 빌드가 끝난 **뒤에야** `push` 단계 객체(비밀번호 포함)가 올라감 (`step-N` 올라온 순서 기록으로 확인), 반환값은 `f"{repository_uri}:{version}"` — 가짜 빌더가 결과에 다른 주소를 넣어도 무시. 결과 뒤 그 단계 객체는 지워짐. `push` 가 `ok` false 면 `Proc_Error`(메시지에 "ECR 푸시").
  - `test_remote_result_validation` (parametrize): 64 KB+1 바이트, `b"not json"`, `{"ok":"yes"}`, `{"ok":true,"exit_code":"0"}`, `{"ok":true,"exit_code":0,"config":[1]}` → 모두 `Proc_Error`("빌드 결과를 읽을 수 없어요")·서버 예외로 죽지 않음. `config` 의 `User`/`Entrypoint`/`Cmd` 가 str|list|None 이 아니면 `image_config` 가 `ValueError`. 알 수 없는 키는 결과에 안 남음.
  - `test_remote_max_running`: `describe_instances` 가 `builder_max_running` 개를 이미 돌고 있다고 답하면 `on_line` 으로 "빌드 자리를 기다립니다" 를 알리고 기다림, 자리가 나면 켬; 기다림 한도(10분, 가짜 시계)를 넘으면 `Proc_Error`("빌드가 몰려 있어요") 이고 `run_instances` 0회. 다른 `d_id` 두 작업은 `job_id`·객체 키가 서로 다르고 서로의 로그를 못 읽음.
  - `test_remote_job_cap`: `builder_max_minutes` 를 넘긴 작업에서 새 단계를 내려 하면 `Proc_Error`("작업 시간 한도") 와 정리.
  - `test_builds_ecr_credentials_and_login_unchanged`: 기존 `services_build_login` 시험이 그대로 통과.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_builder_remote.py tests/test_builds.py -q` → FAIL.
- [ ] **Step 3: 구현** — 자리 확인은 `describe_instances(Filters=[tag:managed-by, tag:dw-role=builder, instance-state-name in pending/running])` 로 센다 (프로세스 안 락으로 같은 서버의 동시 시작도 막는다). 결과는 `parse_result` 를 거친 것만 쓰고 로그는 결과의 `message` 와 합치지 않는다 (`message` 도 마스킹·200자).
- [ ] **Step 4:** 같은 명령 + `pytest tests/test_builder.py tests/test_builder_agent.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(builds): 원격 푸시·결과 검증·동시 실행 한도`

---

### Task 5: 남은 빌더 정리 — 서버 시작·작업 종료·정리 스크립트

**Files:**
- Modify: `features/builds/remote.py`, `main.py:87-95`, `scripts/session_end.py`, `scripts/cleanup.py`
- Test: `tests/test_builder_sweep.py`; 필요하면 `tests/test_cleanup_databases.py` 가 쓰는 가짜에 `ec2` 추가

**Interfaces:**
- Produces: `Remote_Builder.services_builder_sweep(session, terminate:bool) -> list[str]` — 태그 `managed-by=deploy-wizard`·`dw-role=builder` 이고 `pending|running|stopping|stopped` 인 인스턴스를 찾아 `"빌드 인스턴스 i-… (배포 <d_id>)"` 줄들을 돌려주고, `terminate` 이면 `terminate_instances` 한다. 오류는 줄로 돌려준다 (예외로 올리지 않는다).
- Consumes: `get_aws_session()` (스크립트·시작).

- [ ] **Step 1: 시험 작성**: `sweep(terminate=False)` 는 호출 0회로 목록만, `terminate=True` 는 태그가 맞는 것만 (서버 인스턴스처럼 `dw-role` 이 없는 `managed-by` 인스턴스는 건드리지 않음). `main` 시작: `BUILDER=remote` 일 때만 `sweep(terminate=True)`, 실패해도 시작은 계속 (경고 로그만). `session_end.py` 에서 목록을 `--yes` 일 때 종료·아닐 때 "종료 예정" 으로 출력, `cleanup.py` 도 같은 줄을 출력하고 `--yes` 면 종료. `BUILDER=local` 이면 두 스크립트 모두 빌더 줄이 없고 EC2 호출이 없음.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_builder_sweep.py -q` → FAIL.
- [ ] **Step 3: 구현** — `session_end.py` 의 `LABELS` 에 `"builders": "빌드 인스턴스 종료"` 를 더하고 `sweep_accounts` 와 별도로 `run` 에서 한 번 호출 (서버 계정 세션). `CLAUDE.md` 의 "End of session" 설명 한 줄은 Task 7 이 아니라 여기서 고친다.
- [ ] **Step 4:** 같은 명령 + `pytest tests/test_cleanup_databases.py tests/test_main_startup.py -q`(없는 파일은 건너뜀) → PASS.
- [ ] **Step 5: Commit** `feat(builds): 남은 빌드 인스턴스 정리 (시작·작업 종료·cleanup)`

---

### Task 6: 스택·문서

**Files:**
- Modify: `deploy/server-stack.yaml`, `docs/aws-notes.md`, `docs/build-isolation.md`, `docs/deploy-ops.md`, `docs/architecture.md`, `docs/milestones.md`(M6 아래 한 줄은 하지 않는다 — 별도 마일스톤이 아니다), `README.md` 의 `.env` 설명
- Test: `tests/test_check_prod_ready.py`(있으면 새 환경변수 반영), 템플릿 구문은 `cfn-lint`(있으면)·`python -c "import yaml"` 불가 시 CloudFormation 태그(`!Sub`) 를 아는 로더로 확인

**Interfaces:**
- Produces (Outputs): `BuilderBucketName`, `BuilderLaunchTemplateId`, `BuilderJobRoleArn` → `.env` 의 `BUILDER_BUCKET`, `BUILDER_LAUNCH_TEMPLATE_ID`, `BUILDER_JOB_ROLE_ARN`.

- [ ] **Step 1: 스택에 더하기** (`aws-cloudformation` 스킬로 `cfn-lint`·`cfn-guard` 가능하면 돌린다): `BuilderBucket`(`deploy-wizard-builder-<계정>-<리전>`, 공개 차단·AES256·`jobs/` 수명 1일·TLS 전용 버킷 정책·`DeletionPolicy: Retain`, 태그), `BuilderJobRole`(`RoleName: DeployWizardBuilderJob`, 신뢰 = `ServerRole`, `MaxSessionDuration: 3600`, 정책: `jobs/*` 의 `s3:GetObject`·`PutObject`·`DeleteObject` 와 `s3:ListBucket`(prefix `jobs/`)), `BuilderSecurityGroup`(인바운드 없음), `BuilderLaunchTemplate`(`t3.medium` 파라미터 `BuilderInstanceType`, `LatestAmiId`, gp3 30 GB 암호화·종료 때 삭제, `MetadataOptions` `HttpTokens: required`·`HttpPutResponseHopLimit: 1`, `InstanceInitiatedShutdownBehavior: terminate`, **`IamInstanceProfile` 없음**). 서버 역할 정책에 더하기: `ec2:DescribeInstances`(`*`), `ec2:RunInstances`(시작 템플릿 + 인스턴스·볼륨·네트워크 인터페이스·이 보안그룹·서브넷·이미지; 인스턴스에는 `aws:RequestTag/managed-by=deploy-wizard` 와 `ec2:IsLaunchTemplateResource=true`), `ec2:CreateTags`(`ec2:CreateAction=RunInstances`), `ec2:TerminateInstances`(`ec2:ResourceTag/managed-by=deploy-wizard` **그리고** `ec2:ResourceTag/dw-role=builder`). S3 권한은 서버 역할에 더하지 않는다. 역할에 고정 이름이 생기므로 스택 만들기·업데이트에 `CAPABILITY_NAMED_IAM` 이 필요하다고 `docs/deploy-ops.md` 에 적는다.
- [ ] **Step 2: 문서** — `docs/aws-notes.md` 에 "원격 빌더 호출 (2026-12-20, 서명만 확인 · 실제 AWS 미검증)" 절(위 세 호출 모양, botocore 정의로 확인한 날, 인스턴스 프로파일 자격으로 서명한 주소가 일찍 죽는 이유와 역할 세션을 쓰는 이유, 아직 확인 안 된 것 목록 = Task 7 의 항목), `docs/build-isolation.md` 상태를 "2단계 코드 있음, 실제 AWS 미검증" 으로, `docs/deploy-ops.md` 에 새 `.env` 세 줄·스택 업데이트 순서·`BUILDER=remote` 켜기·작업 종료가 빌더도 끈다는 것, `docs/architecture.md` 에 흐름 한 단락.
- [ ] **Step 3: 확인** — `cfn-lint deploy/server-stack.yaml`(없으면 건너뛰고 그렇다고 기록), 전체 `pytest -q` 를 한 번 (다른 러너 없이) → 통과 수 기록.
- [ ] **Step 4: Commit** `feat(deploy): 원격 빌더 스택(버킷·작업 역할·시작 템플릿)과 문서`

---

### Task 7: 실제 AWS 시험 (요금·스택 변경 — 시작 전에 소유자에게 묻는다)

**Files:**
- Create: `scripts/builder_probe.py` (임시 폴더에 시험용 Dockerfile 을 만들어 `Remote_Builder` 를 직접 부른다. GitHub 레포·배포 기록이 필요 없다)
- Modify: `docs/aws-notes.md`, `docs/build-isolation.md`, `docs/worklog/<날짜>.md`, `HISTORY.md`

- [ ] **Step 1: 소유자 확인(AskUserQuestion)**: ① 스택 업데이트(서버 계정, 새 역할·인스턴스 권한), ② 시험 인스턴스 요금(t3.medium, 한 번에 10~20분 정도, 추정), ③ 악의적 시험 폴더는 로컬에서만 만든다는 것.
- [ ] **Step 2: 적용** — 소유자가 스택을 업데이트하고(`CAPABILITY_NAMED_IAM`) 출력 세 값을 `.env` 에 넣는다 (`BUILDER=remote`). `python scripts/session_end.py` 로 시작 전 빌더 0개 확인.
- [ ] **Step 3: 시험** (`probe` 가 각각 실행하고 통과 여부를 한국어로 출력):
  1. 정상 빌드(작은 Node/Python Dockerfile) → 로그 스트림, `inspect`, 사용자 ECR 이 아닌 **시험 ECR 저장소** 푸시(소유자 승인된 저장소 하나, 끝나면 `cleanup`), 인스턴스가 스스로 사라짐.
  2. 악의적 폴더: `RUN` 에서 `curl 169.254.169.254` (막혀야 함), `env` 출력에 서버 비밀 없음, `/var/run/docker.sock` 접근 여부 기록, UserData 에서 서명 주소가 컨테이너에 안 보임.
  3. 빌드 중 인스턴스 강제 종료 → 한국어 오류.
  4. 끝난 뒤 `Remote_Builder.services_builder_sweep(terminate=False)` 가 0줄, `jobs/` 객체 0개.
  5. 확인할 것: `docker build --progress plain` 이 AL2023 의 docker 에서 되는지(안 되면 `buildx` 설치나 플래그 제거), `DOCKER-USER` 차단이 컨테이너에서 효과 있는지, `RunInstances` 조건 키가 실제로 통과하는지, 서버 역할로 `terminate` 가 빌더에만 되는지, 서명 주소가 1시간 가는지, 시작에 걸리는 시간.
- [ ] **Step 4: 기록** — 숫자(시작 시간·빌드 시간·실제 요금)와 막힌/안 막힌 것을 `docs/aws-notes.md`·`docs/build-isolation.md`·worklog·`HISTORY.md` 에 적고, 실패한 항목은 원문 오류와 함께 남긴다. `docs/deploy-ops.md` 체크리스트 해당 줄은 **전부 통과했을 때만** 닫는다.
- [ ] **Step 5: Commit** `docs(builds): 원격 빌더 실제 AWS 시험 기록`

---

## Self-review
- 스펙 구현 순서 1~4 ↔ Task 1~3(경계·에이전트·`Remote_Builder`), 4(취소·시간 초과·사망·한도), 5~6(스택·스크립트·문서), 7(실제 시험). 스펙의 "설정 빠지면 시작 전 한국어 오류" = Task 3 `services_builder_get`. "고아 방지 3종" = 에이전트 타이머(Task 2·3)·시작 때 종료·`session_end`/`cleanup`(Task 5).
- 스펙 승인 목록과 다른 점은 위 "계획에서 정한 것" 1·5 (S3 권한을 서버 역할에서 작업 역할로, 종료 조건 강화) — 둘 다 더 좁다.
- 타입 일관: `services_builder_*` 의 첫 인자 `d_id`, 결과 사전 키 `ok/exit_code/message/config`, 객체 키 `step-N.json`·`result-N.json`·`log-N.txt` 가 Task 2·3·4 에서 같다.
