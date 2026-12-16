# 빌드 격리 1단계 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 제어 서버가 남의 레포를 읽다가 레포 밖 파일을 읽지 않게 하고, 빌드를 나중에 다른 인스턴스로 옮길 수 있는 경계를 만든다.

**Architecture:** 클론 직후 레포 밖을 가리키는 링크를 지운다 (읽는 곳마다 고치지 않고 한 곳에서). Docker 를 쓰는 작업은 `features/builds/builder.py` 의 빌더를 거치게 한다. 지금 구현은 `Local_Builder` 하나이고 동작은 그대로다.

**Tech Stack:** Python 3.12, pytest, 기존 `proc_run`.

**Spec:** `docs/build-isolation.md`

## Global Constraints

- `docs/conventions.md` 를 따른다: 함수마다 한국어 한 줄 주석, `<계층>_<도메인>_<동작>`, `@staticmethod` 클래스, 기존 `=` 표기, docstring 금지.
- 시험은 실제 AWS·LLM·Docker 를 부르지 않는다.
- 기존 시험 파일은 고치지 않는다 (`Build_Service`·`Repo_Service` 를 monkeypatch 하는 시험이 그대로 통과해야 한다).
- 커밋은 `feat/build-isolation` 브랜치, Conventional Commits 한국어 본문. `CLAUDE.md`, `app/google-services.json`, 로고 jpg 는 커밋하지 않는다 (`git add` 는 파일을 하나씩 지정).
- `.env`·`data/wizard.db` 를 읽거나 쓰지 않는다.

## Review Focus

- 링크를 지울 때 링크 **대상**의 파일·폴더는 남아야 한다.
- 링크를 거치는 링크(`a -> b -> 밖`)와 대상이 없는 밖 링크도 지워야 한다.
- 레포 안만 가리키는 링크는 그대로 남아야 한다 (모노레포의 공유 파일).
- 임시 폴더 경로 자체에 링크가 있어도 (`WORK_DIR` 가 링크) 레포 안 링크를 밖으로 오판하지 않는다.
- `BUILDER` 에 오타나 `remote` 를 넣으면 조용히 이 서버에서 빌드하지 않고 한국어 오류로 멈춘다.

---

### Task 1: 레포 밖을 가리키는 링크 제거

> 2026-12-16 변경: 아래의 걷고-지우는 방식은 버리고 `git clone -c core.symlinks=false` (링크를 아예 만들지 않음) 로 바꿨다. 긴 경로의 링크가 걸러내기를 피할 수 있었다. 아래 단계는 기록으로 남긴다 (`docs/build-isolation.md`).

**Files:**
- Modify: `features/repos/services.py` (`services_repo_clone` 과 새 메서드)
- Test: `tests/test_repos_links.py` (새 파일)

**Interfaces:**
- Produces: `Repo_Service.services_repo_drop_outside_links(root:Path) -> int` (지운 링크 수)

- [ ] **Step 1: 실패하는 시험 작성** — `tests/test_repos_links.py`
  - 링크 만들기 도우미: 폴더 링크는 `os.name == "nt"` 이면 `_winapi.CreateJunction(str(target), str(link))`, 아니면 `os.symlink`. 파일 링크는 `os.symlink` 를 쓰고 `OSError` 면 `pytest.skip` (이 PC 는 권한이 없다).
  - `test_repo_drop_links_outside_dir`: 레포 밖 폴더를 가리키는 폴더 링크 → 반환 1, 링크 없음(`not os.path.lexists`), 밖의 파일 내용은 그대로.
  - `test_repo_drop_links_keeps_inside`: 레포 안 폴더를 가리키는 링크 → 반환 0, 링크가 남는다.
  - `test_repo_drop_links_root_is_link`: `root` 자체를 링크 경로로 넘겨도 안쪽 링크는 남는다.
  - `test_repo_drop_links_outside_file`: `README.md -> ../secret.txt` → 지워지고 `services_repo_readme(repo)` 가 `None`.
  - `test_repo_drop_links_chain`: `a -> b`, `b -> 밖 파일` → 둘 다 지워진다. 대상 없는 밖 링크도 지워진다.
  - `test_repo_clone_drops_outside_links`: `proc_run` 을 monkeypatch 해 clone 명령이면 `dest` 를 만들고 그 안에 밖 폴더 링크를 넣게 한다. `services_repo_clone(...)` 뒤 링크가 없고, `on_line` 이 `"저장소 밖을 가리키는 링크 1개를 뺐어요"` 를 한 번 받는다. 받은 줄에 밖 경로가 없다.
- [ ] **Step 2: 실패 확인** — `.venv\Scripts\python.exe -m pytest tests/test_repos_links.py -q` → `AttributeError: ... services_repo_drop_outside_links`
- [ ] **Step 3: 구현** — `os.walk(root)` (followlinks=False) 로 폴더·파일 이름을 모두 보고 `os.path.islink or os.path.isjunction` 인 것 중 `Path(os.path.realpath(path))` 가 `Path(os.path.realpath(root))` 아래가 아니면 지운다. 걷기 전에 모두 모으고 나서 지운다(사슬 링크의 판정이 지우는 순서에 달라지지 않게). 링크만 지운다: 파일 링크 `os.unlink`, Windows 폴더 링크·junction `os.rmdir`. 정션 폴더는 `os.walk` 가 안으로 들어가지 않게 `dirnames` 에서 뺀다. `services_repo_clone` 은 `rev-parse` 직전에 부르고, 1개 이상이면 `on_line` 이 있을 때 위 문구를 보낸다.
- [ ] **Step 4: 통과 확인** — `.venv\Scripts\python.exe -m pytest tests/test_repos_links.py tests/test_repos.py tests/test_advice.py -q`
- [ ] **Step 5: 커밋** — `fix(repos): 레포 밖을 가리키는 링크는 클론 직후 지운다`

### Task 2: 빌더 경계

**Files:**
- Create: `features/builds/builder.py`
- Modify: `shared/settings.py` (`builder:str=Field("local", alias="BUILDER")`)
- Modify: `features/deploys/pipeline.py` (Docker 를 쓰는 `Build_Service` 호출 5종을 빌더로)
- Modify: `.env.example` (`BUILDER=local` 과 한 줄 설명)
- Test: `tests/test_builder.py` (새 파일)

**Interfaces:**
- Produces: `Builder_Service.services_builder_get() -> type[Local_Builder]`
- Produces: `Local_Builder` 의 `@staticmethod` (인자·반환은 대응하는 `Build_Service` 와 같다)
  - `services_builder_build(app_path:Path, image_tag:str, support_level:str, on_line=None, extra_instruction:str|None=None) -> str`
  - `services_builder_image_exists(image_tag:str) -> bool`
  - `services_builder_image_config(image_tag:str) -> dict`
  - `services_builder_push(session, image_tag:str, repository_name:str, version:str, on_line=None) -> str`
  - `services_builder_remove_local(image_tags:list[str]) -> None`

- [ ] **Step 1: 실패하는 시험 작성** — `tests/test_builder.py`
  - `test_builder_default_is_local`: `settings.builder == "local"`, `services_builder_get() is Local_Builder`.
  - `test_builder_unknown_stops`: `settings.builder` 를 `"remote"`, `"locl"` 로 바꾸면 `ValueError`, 메시지에 `BUILDER` 와 `아직` 이 들어간다. `""` 와 `" LOCAL "` 은 local.
  - `test_builder_delegates`: `Build_Service` 의 5개 메서드를 monkeypatch 하고 각 빌더 메서드가 받은 인자(`extra_instruction` 포함)를 그대로 넘기고 반환값을 돌려주는지.
- [ ] **Step 2: 실패 확인** — `.venv\Scripts\python.exe -m pytest tests/test_builder.py -q` → `ModuleNotFoundError: features.builds.builder`
- [ ] **Step 3: 구현** — `Local_Builder` 는 호출 때 `Build_Service` 를 부른다 (메서드 참조를 미리 잡아 두지 않는다 - 기존 monkeypatch 가 먹어야 한다). 파이프라인은 `Builder_Service.services_builder_get()` 을 `pipeline_steps` 시작에서 부르고 `pipeline_resume_from`·`pipeline_build_front`·`pipeline_build_final` 에서도 같은 함수로 얻는다. `services_build_docker_unreachable`·`services_build_registry_has_image` 는 `Build_Service` 그대로 (Docker 를 쓰지 않는다). `services_builder_get` 의 `ValueError` 는 파이프라인의 기존 실패 처리로 `failed` 가 된다.
- [ ] **Step 4: 통과 확인** — `.venv\Scripts\python.exe -m pytest tests/test_builder.py tests/test_builds.py tests/test_pipeline.py tests/test_pipeline_env.py tests/test_pipeline_stack.py tests/test_pipeline_database.py tests/test_deploys_api.py tests/test_deploy_releases.py tests/test_notification_hooks.py tests/test_databases_ssl.py -q`
- [ ] **Step 5: 커밋** — `refactor(builds): Docker 작업을 빌더 경계 뒤로 (BUILDER=local)`

### 마무리 (진행자)

- `docs/build-isolation.md`: 상태, 링크 방어, 결정 "클론은 제어 서버에서 하고 빌더에는 준비된 빌드 폴더를 보낸다 - 빌더에 GitHub 토큰이 필요 없다" (분석·Dockerfile 생성·화면+API 복사본이 제어 서버에 있어서).
- `docs/architecture.md`·`docs/features.md` 에 빌더 한 줄, `HISTORY.md`, `docs/worklog/2026-12-16.md`, Notion.
- 전체 `pytest` 한 번, 전체 브랜치 리뷰, `test` 에 `--no-ff` 병합 (푸시는 묻는다).
