# 서버 공개 (EC2 1대 + DuckDNS) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 서버를 `https://deploy-wizard.duckdns.org` 에 띄워, 허용 목록에 든 다른 사람이 로그인하고 갤러리를 볼 수 있게 한다 (M11 마감).

**Architecture:** EC2 1대(x86, Docker·git)에 API(`uvicorn`, systemd)와 Caddy(자동 HTTPS, 80/443)를 둔다. 화면은 `dist/` 를 같은 주소로 서빙한다. 서버의 AWS 자격은 인스턴스 프로파일. 이 계획은 코드 수정(Task 1~2), 서버 정의 파일(Task 3~4), 실제 공개·확인(Task 5, 요금·외부 설정이라 소유자 확인 필요)로 나눈다.

**Tech Stack:** FastAPI, SQLite(EBS), Caddy, systemd, CloudFormation, DuckDNS.

**Spec:** [`docs/deploy-ops.md`](../../deploy-ops.md) (구성·`.env` 표·체크리스트). 도메인은 소유자가 2026-12-15 에 정함: `deploy-wizard.duckdns.org`.

## Global Constraints

- 한국어 주석·사용자 문구, 영어 식별자. 함수 위에 한국어 한 줄 주석, docstring 없음 (`CLAUDE.md`).
- 서버 한 대·한 프로세스 전제 (`deploy-ops.md` "왜 EC2 한 대인가").
- `AWS_PROFILE` 은 운영에서 비운다. 액세스 키를 서버에 두지 않는다.
- `AUTH_COOKIE_SECURE=true`, HTTPS 로만 연다. 8081 은 외부에 열지 않는다.
- AWS 자원은 `managed-by: deploy-wizard` 태그 (하드 룰 8).
- 요금이 나가는 AWS 생성, 외부 설정(Google·GitHub App 콘솔), `main` 병합, push 는 소유자 확인 후에만.
- 공개 범위는 `AUTH_ALLOWED_EMAILS` 에 든 사람뿐이다. 빌드 격리(`docs/build-isolation.md`)는 이번 범위가 아니다 → 허용 목록 밖으로는 열지 않는다 (Ruling).

## Review Focus

- 배포 삭제 뒤 같은 `d_id` 가 다시 배정되는 경우: 새 번호가 나와야 한다 (Task 1 시험).
- 운영 `.env` 에 `AUTH_COOKIE_SECURE=false`·`AWS_PROFILE` 설정·`TRUSTED_PROXY_HEADER` 비움이 남은 경우: 점검 스크립트가 실패로 알려야 한다 (Task 2 시험).
- 도메인과 `GITHUB_APP_OAUTH_REDIRECT_URI`/`CORS_ORIGINS` 호스트가 다른 경우: 점검이 짚어야 한다 (Task 2 시험).
- DuckDNS 가 EC2 의 현재 IP 를 가리키지 않는 경우: Caddy 인증서 발급이 실패한다 → 탄력적 IP + 갱신 스크립트 (Task 3·5).
- 서버 재부팅 뒤: API·Caddy 가 자동으로 다시 떠야 한다 (Task 3, Task 5 확인).

## File Structure

- Modify `features/deploys/models.py`: `Deploy` 표에 `sqlite_autoincrement`.
- Create `scripts/check_prod_ready.py`: 운영 `.env` 점검 (순수 함수 `check_prod_env` + CLI).
- Create `deploy/Caddyfile`, `deploy/deploy-wizard.service`, `deploy/duckdns-update.sh`, `deploy/bootstrap.sh`: 서버 설정 파일.
- Create `deploy/server-stack.yaml`: EC2·보안그룹·인스턴스 역할·탄력적 IP.
- Create `tests/test_deploy_id_not_reused.py`, `tests/test_check_prod_ready.py`.
- Modify `docs/deploy-ops.md`, `docs/milestones.md`, `HISTORY.md`, `docs/worklog/2026-12-15.md`.

---

### Task 1: `d_id` 를 다시 쓰지 않게 한다

**Files:**
- Modify: `features/deploys/models.py` (Deploy 클래스, 12행 근처)
- Test: `tests/test_deploy_id_not_reused.py`

**Interfaces:**
- Consumes: 시험용 DB 세션 fixture (기존 `tests/conftest.py`), `Deploy` 모델의 필수 열.
- Produces: 마지막 행을 지운 뒤 새로 만든 `Deploy` 의 `d_id` 가 지운 번호보다 크다.

- [ ] **Step 1: 시험 작성** — `test_deploy_id_not_reused_after_delete`: 배포 2건을 만들고(번호 1,2) 2번을 지운 뒤 한 건을 더 만들면 `d_id == 3`, 즉 `!= 2`.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_deploy_id_not_reused.py -v` → 현재는 `d_id == 2` 로 FAIL.
- [ ] **Step 3: 구현** — `Deploy.__table_args__` 에 `{'sqlite_autoincrement': True}` 를 더한다 (기존 `__table_args__` 가 있으면 합친다). MySQL 은 기본으로 재사용하지 않는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, 이어서 `pytest tests/ -k "deploy" -q` 로 기존 시험이 안 깨졌는지 확인.
- [ ] **Step 5: 문서** — `docs/deploy-ops.md` "알아 둘 것"의 멀티 유저 전 필수 항목을 "새 DB 는 해결(autoincrement), 이미 있는 옛 `wizard.db` 는 표를 다시 만들 때까지 재사용 가능"으로 고친다. 운영 서버는 새 DB 로 시작하므로 해당 없음.
- [ ] **Step 6: 커밋** — `git commit -m "fix(deploys): d_id 재사용 금지 (sqlite autoincrement)"` (끝에 `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`).

### Task 2: 운영 `.env` 점검 스크립트

**Files:**
- Create: `scripts/check_prod_ready.py`
- Test: `tests/test_check_prod_ready.py`

**Interfaces:**
- Produces: `check_prod_env(env: dict[str, str], domain: str) -> list[str]` — 문제 문장(한국어) 목록, 비어 있으면 통과. CLI: `python scripts/check_prod_ready.py --domain deploy-wizard.duckdns.org` (`.env` 를 읽어 문제를 출력, 있으면 종료 코드 1).

- [ ] **Step 1: 시험 작성** (각각 문제 문장에 해당 키 이름이 들어 있는지 단언):
  - `test_ok_env_returns_empty`: 모든 값이 맞는 사전 → `[]`.
  - `test_cookie_secure_false_flagged`: `AUTH_COOKIE_SECURE=false` → `AUTH_COOKIE_SECURE` 포함 문장.
  - `test_auth_disabled_flagged`: `AUTH_ENABLED=false`.
  - `test_aws_profile_set_flagged`: `AWS_PROFILE=deploy-wizard`.
  - `test_trusted_proxy_header_empty_flagged`: `TRUSTED_PROXY_HEADER` 비어 있음.
  - `test_allowed_emails_empty_flagged`: `AUTH_ALLOWED_EMAILS` 비어 있음.
  - `test_redirect_host_mismatch_flagged`: `GITHUB_APP_OAUTH_REDIRECT_URI=https://other.example/...` → 도메인 불일치 문장.
  - `test_http_redirect_flagged`: `http://` 로 시작.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_check_prod_ready.py -v` → import 오류 FAIL.
- [ ] **Step 3: 구현** — `check_prod_env` 순수 함수 + `main()`. `.env` 읽기는 `shared.settings` 가 아니라 `dotenv_values` 로 파일 그대로 읽는다 (서버 설정 객체가 기본값으로 덮지 않게). 비밀값은 출력하지 않는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS.
- [ ] **Step 5: 커밋** — `feat(scripts): 운영 .env 점검 스크립트`.

### Task 3: 서버 설정 파일 (Caddy·systemd·DuckDNS)

**Files:**
- Create: `deploy/Caddyfile`, `deploy/deploy-wizard.service`, `deploy/duckdns-update.sh`, `deploy/bootstrap.sh`

**Interfaces:**
- Produces: EC2 에서 `bootstrap.sh` 한 번(루트)으로 Docker·git·Caddy 설치, 레포를 `/opt/deploy-wizard` 에 clone, venv, `npm run build`, systemd 두 개(API·DuckDNS 갱신 타이머) 등록. 토큰은 `/etc/deploy-wizard/duckdns.token`(0600) 에서만 읽는다.

- [ ] **Step 1: `Caddyfile`** — `deploy-wizard.duckdns.org { reverse_proxy 127.0.0.1:8081 }`, 클라이언트가 보낸 `X-Forwarded-For` 를 믿지 않도록 `header_up X-Forwarded-For {remote_host}` 로 덮어쓴다 (`TRUSTED_PROXY_HEADER=X-Forwarded-For` 와 짝, `deploy-ops.md` 표).
- [ ] **Step 2: `deploy-wizard.service`** — `uvicorn main:app --host 127.0.0.1 --port 8081 --proxy-headers`, `EnvironmentFile=/opt/deploy-wizard/.env`, `Restart=always`, 전용 사용자(docker 그룹).
- [ ] **Step 3: `duckdns-update.sh`** — 토큰 파일을 읽어 `https://www.duckdns.org/update?domains=deploy-wizard&token=…&ip=` 호출(출력에 토큰이 남지 않게 `-s -o /dev/null`, 응답 `OK` 확인). 5분 타이머.
- [ ] **Step 4: `bootstrap.sh`** — 위 인터페이스대로. `set -euo pipefail`, 비밀값을 인자·로그에 쓰지 않는다.
- [ ] **Step 5: 정적 확인** — `bash -n deploy/bootstrap.sh deploy/duckdns-update.sh`, `systemd-analyze verify` 가 PC 에 없으면 서버에서 Task 5 때 확인한다 (이 단계에서는 문법만).
- [ ] **Step 6: 커밋** — `feat(deploy): 운영 서버 설정 파일`.

### Task 4: EC2 스택 정의

**Files:**
- Create: `deploy/server-stack.yaml`

**Interfaces:**
- Produces: 매개변수 `KeyName`(또는 SSM 접속) · `InstanceType`(기본 `t3.medium`), 리소스: EC2(Amazon Linux x86), 보안그룹(80/443 전체, 22 는 열지 않고 SSM Session Manager 사용), 탄력적 IP, 인스턴스 역할(`AmazonSSMManagedInstanceCore` + `docs/deploy-ops.md` 표의 최소 권한), EBS 30GB. 모든 리소스에 `managed-by: deploy-wizard` 태그. 출력: 탄력적 IP.

- [ ] **Step 1: 템플릿 작성** — 위 인터페이스대로. 템플릿 설명은 ASCII 만 (CloudFormation 이 한글을 `?` 로 읽음 — 이전 기록).
- [ ] **Step 2: 검증** — `cfn-lint deploy/server-stack.yaml` 오류 없음 (aws-cloudformation 스킬의 검증 방법 사용). `cfn-lint` 가 없으면 설치한다.
- [ ] **Step 3: 커밋** — `feat(deploy): EC2 서버 스택 템플릿`.

### Task 5: 실제 공개와 확인 (소유자 확인 필요)

**Interfaces:** 이 Task 는 요금(EC2·EIP 월 약 $30 내외)과 외부 콘솔 설정이 든다 → **시작 전에 `AskUserQuestion` 으로 승인**받는다.

- [ ] **Step 1: 스택 생성** — 승인 뒤 `deploy/server-stack.yaml` 로 스택 생성, 탄력적 IP 확인.
- [ ] **Step 2: DuckDNS** — 소유자가 DuckDNS 화면에서 `deploy-wizard` 의 IP 를 탄력적 IP 로 바꾸고 토큰을 서버 `/etc/deploy-wizard/duckdns.token` 에 둔다 (토큰은 대화·로그에 붙이지 않는다).
- [ ] **Step 3: 서버 올리기** — SSM 접속 → `bootstrap.sh` → 운영 `.env` 작성(`deploy-ops.md` 표) → `python scripts/check_prod_ready.py --domain deploy-wizard.duckdns.org` 통과 → 서비스 시작.
- [ ] **Step 4: 외부 설정 (소유자)** — Google 콘솔의 승인된 JavaScript 원본에 `https://deploy-wizard.duckdns.org`; GitHub App 의 Setup URL·Callback URL 을 같은 도메인으로 변경.
- [ ] **Step 5: 확인** — `https://deploy-wizard.duckdns.org` 가 인증서 경고 없이 열림 / Google 로그인 / 서버 재부팅 뒤 자동 복귀 / `python scripts/check_aws.py` 가 인스턴스 역할로 통과 / 공개 읽기 제한이 사용자별로 걸리는지(`TRUSTED_PROXY_HEADER`).
- [ ] **Step 6: 두 번째 사람 시험** — 허용 목록에 한 명을 더해 갤러리 열람·의견·신고 확인, 운영 DB 에서 `scripts/gallery_admin.py` 한 번 실행.
- [ ] **Step 7: 백업** — `data/wizard.db` 정기 스냅샷 방식 정하고 키 사본을 서버 밖에 둔다.
- [ ] **Step 8: 기록** — `docs/milestones.md` M11 줄, `docs/deploy-ops.md` 체크리스트 체크, `HISTORY.md`, `docs/worklog/2026-12-15.md`, Notion 작업 기록.

## Self-Review

- 기존 `deploy-ops.md` 체크리스트 항목 중 이번 범위: HTTPS·쿠키(2·5), 인스턴스 프로파일(4·5), 갤러리 프록시(3·5), 백업(5), 비용 안전장치(5, 기존 예산 알림 유지). 범위 밖(Ruling): 빌드 격리(허용 목록으로 대체), MySQL 전환, 앱 production 빌드·FCM 운영 키, 다른 AWS 계정 시험.
- 타입·이름: `check_prod_env` 가 Task 2 시험·CLI 에서 같은 이름.
