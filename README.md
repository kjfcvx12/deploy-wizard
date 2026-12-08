# AWS 자동 배포 마법사

**GitHub 주소 하나로 컨테이너가 뜨고 HTTPS 주소가 나오는 것.**
AI가 Dockerfile을 쓰고, 빌드해서, AWS ECS Express Mode에 올리고, 접속 가능한 주소를 돌려준다. 실패하면 멈추고, 원인을 한국어로 설명한 뒤 어떻게 할지 묻는다.

```
GitHub 주소 → 클론 → 언어 판별(규칙) → Dockerfile(템플릿+LLM) → 빌드 → ECR 푸시 → Express Mode 배포 → https://…
```

1인 개인 프로젝트 · 마감 없음 · 배포 학습 병행. 기획서는 [`AWS_자동배포마법사_개인프로젝트_기획서.pdf`](./AWS_자동배포마법사_개인프로젝트_기획서.pdf).

## 기술 스택

| 영역 | 스택 |
|------|------|
| API | FastAPI (Python 3.12), async SQLAlchemy 2.0 |
| DB | SQLite (기본, `DB_URL`로 교체 가능) |
| AWS | boto3 · ECS Express Mode · ECR |
| LLM | Anthropic(`claude-opus-5`) 먼저, Google Gemini(`gemini-3.5-flash-lite`, `google-genai`)는 자동 대체 (`LLM_PROVIDER`, 구조화 출력) — 없어도 정식 언어는 규칙으로 동작. 키 만드는 법 `docs/llm-notes.md` |
| 화면 | React 19 · Vite · react-router |
| 도구 | git, Docker |

## 폴더 구조

백엔드/프론트엔드로 나누지 않고 **기능별로** 나눈다. 한 기능의 서버 코드와 화면이 같은 폴더에 있다.

```
/
├── CLAUDE.md              ← AI agent 진입점 (규칙, 상태값, 네이밍)
├── docs/                  ← 프로젝트 문서
├── main.py                ← FastAPI 진입점
├── features/              ← ★ 기능 하나 = 폴더 하나
│   ├── deploys/           ← 배포 기록 + 파이프라인 + 화면(ui/)
│   ├── repos/             ← 클론, 언어 판별, LLM에 보낼 요약
│   ├── dockerfiles/       ← 템플릿 + LLM 빈칸 채우기, 자가수정
│   ├── builds/            ← docker build, ECR 푸시
│   ├── express/           ← ECS Express Mode 호출
│   ├── explains/          ← 한국어 에러 해설 + 화면(ui/)
│   ├── accounts/          ← (M6, 진행 중) 사용자 AWS·GitHub 계정 연결 + 화면(ui/)
│   ├── auth/              ← (로그인, 기본 꺼짐) Google 로그인·토큰·개인 토큰·계정 삭제 + 웹 로그인·내 정보 화면(ui/)
│   └── mcp/               ← 로컬 MCP 서버 (Claude에서 배포 마법사 쓰기, REST 클라이언트)
├── shared/                ← 공용 (설정, DB, AWS 세션, LLM, 마스킹, ui/)
├── scripts/               ← M1 배포, 역할 생성, 정리, CLI
└── tests/
```

## 시작하기

```bash
# 1. 파이썬
python -m venv .venv
.venv\Scripts\activate            # mac/linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. 설정
copy .env.example .env            # AWS_REGION 확인
aws login                         # 브라우저 콘솔 로그인 (AWS CLI 2.32.0+). 액세스 키 불필요, 12시간마다 다시
python scripts/check_aws.py       # 붙는지 확인 (읽기 전용)
python scripts/check_llm.py       # (선택) LLM 제공자·모델·키 보이는지 확인 (호출 없음). --call 은 작은 호출 1번, --call --all 은 제공자마다
python scripts/setup_roles.py     # IAM 역할 두 개 생성 → 출력된 두 줄을 .env 에
python scripts/publish_template.py  # (선택) 퀵 생성 링크용 템플릿을 S3 에 공개 - 계획만 출력. --yes 가 실제 실행, 출력된 AWS_TEMPLATE_URL 을 .env 에

# 3. 서버 + 화면
uvicorn main:app --port=8081 --reload
npm install
npm run dev                       # http://localhost:5173
```

화면 없이 파이프라인만 돌리려면:

```bash
python scripts/m1_deploy.py                                   # M1 — nginx 이미지 하나 띄우기
python scripts/deploy_cli.py https://github.com/소유자/레포    # M3 — 주소 하나로 끝까지
python scripts/session_end.py --yes                           # 작업을 마칠 때 — 요금 나가는 것만 멈추고 기록은 남긴다 (다음에 [다시 켜기])
python scripts/cleanup.py --yes                               # 완전히 정리 — 태그 붙은 리소스를 전부 지운다
```

> ⚠️ **비용** — Express Mode가 만드는 로드밸런서는 떠 있는 동안 계속 과금된다. 작업을 끝낼 때 `cleanup.py`를 실행한다. AWS Budgets 예산 알림을 먼저 걸어 둘 것.

> ⚠️ **작업 종료 전에 이전을 먼저 하세요** — 로그인 이전(아래 "로그인 이전") 전의 옛 `data/wizard.db`에서는 연결한 AWS 계정 정보를 읽지 못한다. 그러면 `session_end.py`·`cleanup.py`는 개발 계정 것만 처리하고, 끝에 경고와 함께 0 이 아닌 값(2)으로 끝난다 — 연결 계정 쪽 서비스는 계속 요금이 나갈 수 있다. 경고가 나오면 이전부터 하고 다시 실행한다.

### 로그인 이전 (옛 `data/wizard.db` 옮기기)

로그인 기능이 들어가며 사용자 관련 열(연결 계정의 `role_arn`·계정 ID, GitHub 로그인 이름, 푸시 기기 토큰)을 DB 에 암호화해 두고, 모든 표에 주인(`u_id`)을 붙인다. 옛 DB 는 `scripts/migrate_login.py`로 한 번 옮긴다. 평문이 남은 DB 로는 서버가 시작하지 않는다(한국어 오류로 이 절차를 안내한다). 키 준비는 아래 M6 절의 "암호화 키" 항목을 따른다.

모든 명령은 **기본이 보기만**이고 `--yes`일 때만 쓴다. 쓰기 전에는 언제나 검사한(`integrity_check`) 백업 `data/backups/wizard-YYYYmmdd-HHMMSS.db`를 먼저 만든다. 출력에는 값 원문·토큰·이메일을 싣지 않는다(개수만).

```bash
# 1. 서버를 끈다 (:8081 에 서버가 떠 있으면 encrypt·rotate-keys --yes·restore 는 거절한다 - 아래 "쓰기 전 확인" 참고)
python scripts/migrate_login.py backup                 # 2. 백업 (경로를 알려 준다)
python scripts/migrate_login.py status                 # 3. 열마다 평문 수, 주인 없는 행 수 (읽기 전용)
python scripts/migrate_login.py encrypt --yes          # 4. 열·인덱스 보정 → 기기 토큰 인덱스 채우기·중복 정리 → 평문 암호화 → 옛 값 지우기 (두 번 실행해도 안전)
uvicorn main:app --port=8081                           # 5. 서버를 켜고, 주인이 될 Google 계정으로 웹 /login 에서 한 번 로그인한다 (아래 "Google 로그인과 켜는 순서")
python scripts/migrate_login.py assign-owner --email <그 이메일> --yes   # 6. 주인 없는 행만 그 사용자로 (이미 주인 있는 행은 그대로) + 그 사용자에게 서버 AWS 계정 사용 허락 (같은 트랜잭션)
#                                                        7. AUTH_ENABLED=true 로 켜기 전에 assign-owner 를 한 번 더 실행하세요 (멱등, 그 사이 만들어진 주인 없는 행을 채웁니다)
#                                                           .env 에 AUTH_ENABLED=true 를 넣고 서버를 다시 켠다
```

- **서버 AWS 계정 허락과 관문 점검** (보안 관문 계획 Task 6): 로그인을 켜면 AWS 계정을 연결하지 않은 배포는 소유자가 허락한 사용자만 서버 자신의 AWS 계정으로 돌릴 수 있다. `assign-owner --yes`(위 6)가 주인 지정과 함께 그 사용자의 허락도 켠다(소유자 개발 배포가 그대로 돈다). 이미 `assign-owner`를 돌렸다면 다시 돌려도 허락만 더해진다. 다른 사용자는 기본이 "허락 안 함"이고 소유자가 `python scripts/migrate_login.py server-aws --email <주소> --allow --yes`로 주고 `--deny --yes`로 거둔다(`--yes` 없이는 보기만, 쓰기 전 백업). `status` 끝의 "보안 관문 점검"은 개수만 보고한다: 확인 안 된 GitHub 설치(`claim_verified_at` 없음 — 이 변경 전에 저장된 옛 설치는 그대로 쓴다), 서버 계정 배포, 연결이 끊긴 배포(지워진 배포는 세지 않는다). **순서 (P3)**: 병합 → 서버 끄기 → `backup` → `encrypt --yes`(새 열 `users.server_aws_allowed`·`deploys.aws_binding`·`github_installations.claim_verified_at`을 더한다) → 서버 켜고 한 번 로그인 → `status`로 점검 → `assign-owner --email <본인> --yes` → `AUTH_ENABLED=true`.
  - **내 배포가 `이 계정에서는 서버의 AWS 계정으로 배포할 수 없습니다`로 막힐 때**(소유자 본인이 연결 없이 서버 계정으로 배포하는 경우): 본인에게 허락이 안 켜진 것이다. `python scripts/migrate_login.py server-aws --email <본인> --allow --yes` 를 돌리면 된다(`assign-owner --yes` 도 같은 허락을 켠다). 오류 문구가 이 명령을 알려 준다.
  - **옛 배포의 해석**: 이 브랜치 전에 AWS 계정 연결이 끊긴 배포는 `aws_binding` 이 `NULL` 이고 연결도 없어서 "처음부터 서버 계정으로 만든 배포"와 구별되지 않는다 - 로그인을 켜면 서버 계정 배포로 읽힌다. 허락이 켜진 소유자는 그런 배포를 다시 배포·다시 켜기 하면 서버 계정으로 돌고(연결이 끊긴 줄 알았어도), 허락 없는 사용자는 막힌다. 소유자 혼자 쓰는 동안은 영향이 없고 `status` 의 "서버 계정 배포" 개수에 섞여 센다. 새로 끊는 연결은 `account` 로 표시돼 끊긴 채로 막힌다.
- **쓰기 전 확인**: `:8081` 검사는 IPv4 `127.0.0.1:8081` 에 접속해 보는 것뿐이다. 다른 포트의 서버, `deploy_cli.py`, `session_end.py` 처럼 DB 에 쓰는 다른 프로그램은 검사하지 못하니 직접 멈춘 뒤 실행한다(쓰는 중이면 "다른 프로그램이 DB 에 쓰는 중" 오류로 멈춘다).
- **실패했을 때**: 값 변경(암호화·키 회전·주인 지정)은 한 번에 되돌려진다. 열·인덱스 더하기(표 만들기·`ADD COLUMN`·`CREATE INDEX`)는 바로 반영되지만 여러 번 해도 안전하니 같은 명령을 다시 실행하면 된다. `encrypt --yes`는 지금 키로 못 읽는 값이 있으면(키가 틀렸거나 옛 키를 잃은 것) 아무것도 쓰지 않고 거절한다 — `status`의 "지금 키로 못 읽는 값"이 0건이 되도록 `SECRET_KEY`·`SECRET_KEYS_OLD`부터 맞춘다. **못 읽는 값이 남아 거절될 때**(암호문 모양인데 지금 키로 풀리지 않음 = 키가 틀렸거나 잃음): ① 이 DB 를 암호화한 올바른 키를 `.env`에 되돌린다(예전 키는 `SECRET_KEYS_OLD`에 쉼표로 이어 둔다). ② 옛 키를 정말 잃었다면 먼저 `backup`을 한 뒤, `status`가 보여 주는 열 이름으로 해당 행의 값을 직접 `NULL`로 만들거나 행을 지우고(그 값은 되살릴 수 없다 - 연결 계정은 화면에서 다시 연결) `encrypt --yes`를 다시 실행한다. 암호화는 끝났는데 "옛 값 지우기(VACUUM)에 실패했습니다"가 나오면 변경은 저장된 상태이고 옛 값이 파일 빈 공간에 남아 있을 수 있다 — 원인을 해결하고 같은 `encrypt --yes`를 다시 실행하면 바꿀 것이 없어도 지우기만 다시 한다. `rotate-keys --yes`에서 같은 문구가 나오면 사정이 다르다 — 다시 실행하면 옛 키 암호문을 모두 새로 암호화하고 백업도 하나 더 만든다(값이 이미 새 키로 바뀌었어도 그렇다).
- **되돌리기**: 서버를 끄고 `python scripts/migrate_login.py restore --from data/backups/wizard-….db --yes`. 지금 파일도 먼저 백업한 뒤 되돌린다.
- ⚠️ **한 방향 문**: `encrypt --yes` 뒤에는 이 브랜치 이전 코드(`main`이나 아직 떠 있는 옛 서버 프로세스)가 연결 계정·푸시 기기를 읽지 못한다. 옛 코드로 돌아가는 길은 서버를 끄고 `restore --from <백업>` 뿐이다.
- **Google 로그인과 켜는 순서** (로그인 화면 계획, `test`에 합침 - **실제 Google 로그인·실제 DB 이전은 해 보지 않았다**): 웹 `/login`(앱은 `로그인` 칩)에서 Google 로그인으로 들어온다. `AUTH_ENABLED=false`(기본)인 동안에도 서버가 로그인을 열어 두면(`.env`에 `GOOGLE_CLIENT_ID_WEB`·`AUTH_JWT_KEY`) 상단 바에 `로그인` 링크가 보이고, 로그인하지 않으면 지금과 똑같이 쓴다. 이 계획은 `AUTH_ENABLED`를 켜지 않는다. 순서:
  1. 합친 뒤 `AUTH_ENABLED=false` 그대로 웹·앱이 이전과 같은지 본다 (개발자 도구 네트워크에 `Authorization` 이 없다).
  2. `.env`에 `AUTH_JWT_KEY`·`BLIND_INDEX_KEY`·`AUTH_ALLOWED_EMAILS=<본인>`·`GOOGLE_CLIENT_ID_WEB`(Google Cloud 웹 클라이언트, 승인된 JavaScript 원본 `http://localhost:5173`; 앱 웹 번들을 쓰면 `http://localhost:8082`도, 그때는 `CORS_ORIGINS`에도). 위 "로그인 이전" 1~4(서버 끄기 → `backup` → `status` → `encrypt --yes`) 뒤 서버를 켠다 (아직 끔 모드).
  3. 웹 `/login`에서 Google 로그인 → 사용자 행이 생긴다. 허용 목록 밖 계정은 `로그인이 허용된 계정이 아닙니다`.
  4. `python scripts/migrate_login.py assign-owner --email <본인> --yes` → `status`에서 주인 없는 행 0 (본인에게 서버 AWS 계정 사용 허락도 켜진다).
  5. 웹 `내 정보` → `개인 토큰 (MCP)`에서 토큰을 만들어 MCP 의 `WIZARD_API_TOKEN`에 넣는다 (끔 모드에서는 서버가 무시한다).
  6. (선택) 앱 개발 빌드로 로그인·푸시 다시 등록 확인 - 안드로이드 OAuth 클라이언트와 EAS 설정이 먼저 필요하다 (`app/README.md` "로그인").
  7. 남이 쓰기 전에는 반드시 한다: GitHub 설치 소유 확인(코드는 `feat/security-gates`에 있음 - 위 "GitHub App"의 P1·P2·P4. 설치 시작 쿠키 nonce(D7)는 `feat/github-d7-nonce`)과 AWS 계정 없는 배포의 서버 세션 대체 막기(같은 브랜치, P3 = 위 "서버 AWS 계정 허락과 관문 점검"). `test`에 합치기 전까지 이 두 관문은 없다. 소유자 혼자 쓰면 그대로 둬도 된다.
  8. `assign-owner --yes`를 한 번 더(멱등) → `.env`에 `AUTH_ENABLED=true` → 서버 재시작 → 웹 새로고침이 `/login`으로 가지 않고 조용히 유지되는지, MCP 가 개인 토큰으로 동작하는지 확인. 두 탭 확인은 `localhost`나 https 로 연다 (`http://<LAN-IP>`에서는 탭 사이 잠금이 없어 동시 갱신이 둘 다 로그아웃시킬 수 있다). 되돌리기: `AUTH_ENABLED=false`로 재시작 (데이터 변화 없음, 열린 화면은 새로고침해야 끔 모드가 된다).
- **작업 종료 전에**: 이 브랜치에서 다음 "작업 종료"를 하기 전에 위 이전(`encrypt --yes`)을 먼저 실행한다 — 안 하면 `session_end.py`가 연결 계정 쪽 서비스를 멈추지 못하고 경고와 함께 2로 끝난다.
- **키 회전**: 새 키를 `SECRET_KEY`에, 예전 키를 `SECRET_KEYS_OLD`에 넣고 `rotate-keys --yes`. 되돌리는 명령은 없다 — 되돌리려면 `restore --from`과 예전 `.env` 키로. `status`로 못 읽는 값이 0건인지 본 뒤 `SECRET_KEYS_OLD`를 지운다.
- ⚠️ **키 백업**: `SECRET_KEY`(와 `SECRET_KEYS_OLD`)·`BLIND_INDEX_KEY`를 잃으면 암호화된 값은 되살릴 수 없다. `.env`를 DB 백업과 따로, 안전한 곳에 함께 보관한다. 백업 파일에는 암호화 전 값이 그대로 있으니 이전을 확인한 뒤 안전한 곳에 두거나 지운다.

### M6 — 사용자 계정 연결 (진행 중)

`/accounts` 화면에서 AWS·GitHub 계정을 연결하면, 개발자 자신의 계정이 아닌 곳에 배포할 수 있다. 둘 다 아래 값들을 한 번 수동으로 준비해야 한다(`setup_roles.py`와 같은 성격의 1회성 단계).

- **AWS**: 화면에서 "새 AWS 계정 연결" → `.env`에 `SECRET_KEY` 필요(생성: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) → 나머지는 화면이 안내한다.
- **암호화 키(항상 필요)**: `SECRET_KEY`(위 명령)와 `BLIND_INDEX_KEY`(생성: `python -c "import secrets; print(secrets.token_urlsafe(48))"`)는 로그인을 끈 모드에서도 있어야 서버가 뜬다(푸시 토큰 등 암호화 열·블라인드 인덱스를 늘 쓴다). 두 키를 잃으면 이미 암호화된 값을 되살릴 수 없으니 따로 보관한다.
- **로그인 키**(`AUTH_ENABLED=true` 로 켤 때): 위 두 키에 더해 `AUTH_JWT_KEY`를 만든다(같은 명령으로 따로 한 번). `SECRET_KEY`를 바꿀 때는 예전 키를 `SECRET_KEYS_OLD`(쉼표)에 남겨 둬야 이미 저장된 값을 읽는다.
- **GitHub App**: (로그인을 꺼 둔 모드에서도 GitHub 연결에는 `SECRET_KEY` 또는 `AUTH_JWT_KEY`가 필요하다 - 설치 콜백의 `state`를 그 키로 서명한다.) [github.com/settings/apps/new](https://github.com/settings/apps/new)에서 한 번 등록. 권한은 최소로 — Repository permissions의 **Contents: Read-only**, **Metadata: Read-only**만. 등록하면 발급되는 값들을 `.env`에:
  ```
  GITHUB_APP_ID=...
  GITHUB_APP_SLUG=...                              # 앱 URL의 마지막 부분
  GITHUB_APP_PRIVATE_KEY_PATH=./data/github-app-private-key.pem   # 등록 시 받는 .pem 저장
  GITHUB_WEBHOOK_SECRET=...                        # 웹훅 설정에서 직접 정함 (아직 미사용, watches 단계에서 씀)
  ```
- **로그인을 켜기 전 GitHub 설정 (보안 관문 계획, P1·P2·P4)** - 코드는 끝났지만 **실제 GitHub 로는 한 번도 시험하지 않았다**. 로그인을 켠 서버의 GitHub 연결은 설치 뒤 GitHub 사용자 인증을 한 번 더 거쳐 "이 사용자가 그 설치에 접근할 수 있다"를 확인해야 저장한다 (설치한 사람의 증명은 아니다 - [`docs/architecture.md`](./docs/architecture.md) "GitHub 설치 연결"). 끈 서버는 지금처럼 Setup URL 에서 바로 저장하니 아래는 필요 없다.
  - **P1 GitHub App 설정** (github.com/settings/apps/<앱>, 서버 주소는 GitHub 이 브라우저로 돌아올 수 있는 공개 HTTPS 주소):

    | 항목 | 값 |
    |---|---|
    | Request user authorization (OAuth) during installation | **끈다 (체크 해제)** - 켜면 Setup URL 칸이 막힌다 |
    | Setup URL | `<서버 주소>/api/accounts/github/callback` (지금과 같은 값) |
    | Callback URL | `<서버 주소>/api/accounts/github/oauth-callback` 을 **맨 첫 줄**에 (와일드카드 일치는 끈다) |
    | Client secret | "Generate a new client secret" 로 만들고 Client ID 와 함께 아래 `.env` 에 |
    | Expire user authorization tokens | 기본(켜짐) 그대로 - 토큰을 쓰고 바로 폐기한다 |
    | 사용자 권한(user permissions) | 추가하지 않는다 (P4 에서 그대로 되는지 본다) |
  - **P2 `.env`** (Client secret 은 비밀번호 관리자에도 백업, 잃으면 GitHub 에서 새로 만든다):
    ```
    GITHUB_APP_CLIENT_ID=...
    GITHUB_APP_CLIENT_SECRET=...
    GITHUB_APP_OAUTH_REDIRECT_URI=...   # 선택 - Callback URL 전체 주소. 비우면 redirect_uri 를 보내지 않고 첫 Callback URL 이 쓰인다
    ```
    둘 중 하나라도 비면 로그인을 켠 서버는 GitHub 연결 시작을 503 한국어 안내로 거절하고, 이미 진행 중이던 콜백은 저장 없이 `github_unverified` 로 닫는다.
  - **P3** 서버 AWS 계정 허락(`users.server_aws_allowed`)과 새 열 이전은 위 "로그인 이전"·"서버 AWS 계정 허락과 관문 점검"의 순서다.
  - **P4 실제 확인** (다른 사람에게 열기 전): 실제 GitHub 로 한 번 연결해(설치 → GitHub 인증 화면 → 돌아와 초록 알림) 결과를 `docs/github-notes.md` "실제로 본 것"에 적는다. 확인할 것: Setup URL 콜백에 `installation_id`·`state` 가 돌아오는가(G1b·G2), `setup_action`·조직 승인 대기(G6), 승인 거절 때 돌아오는 쿼리(G10c), 교환 실패 상태·`code` 1회용(G3d·G3f), 조직 구성원(비관리자)도 목록에 보이는가(G4c), 사용자 권한 없이 `GET /user/installations` 가 되는가(G4d), `redirect_uri` 를 생략해도 되는가, **이미 앱을 승인한 계정이 authorize 주소를 열면 승인 화면 없이 바로 돌아오는가(G11)**, **쿠키 nonce(D7)가 GitHub 의 두 리다이렉트(설치 → Setup URL, authorize → Callback URL)에 실려 정상 연결이 끝까지 가는가(G12)**. 하나라도 다르면 다른 사람에게 열지 말고 알린다.
  - **D7 설치 시작 쿠키 nonce (구현됨, 실제 GitHub 로 확인 안 됨 - P4)**: 연결 버튼이 받는 설치 주소는 이제 GitHub 주소가 아니라 우리 서버의 `/api/accounts/github/start?t=<5분 티켓>` 이다. 설치를 마칠 브라우저가 이 주소를 열면 서버가 `dw_gh_nonce` 쿠키(HttpOnly, SameSite=Lax)를 굽고 GitHub 설치 화면으로 보내며, 두 콜백은 그 쿠키가 `state` 에 든 해시와 맞을 때만 저장한다. 그래서 공격자가 자기 서명 `state` 로 만든 authorize 주소를 피해자가 열어도(승인 클릭이 필요 없더라도, G11 은 확인 안 됨) 피해자 브라우저에 그 쿠키가 없어 저장되지 않는다. **알아둘 것**: (1) 쿠키는 호스트에 묶이므로 설치를 시작하는 화면의 주소와 GitHub App 의 Setup URL·Callback URL 호스트가 같아야 한다 - 개발에서는 Vite 주소(`http://127.0.0.1:5173`)로 열고 앱의 URL 도 그 주소로 등록한다, 앱은 API 주소가 Setup URL 호스트일 때만 끝까지 간다(다르면 `github_error`). (2) 설치를 연달아 두 번 시작하면 나중 것만 통한다. (3) 공격자가 자기 `/start` 주소를 피해자가 열고 GitHub 설치 화면에서 직접 설치·저장까지 하게 만드는 경우는 남는다(티켓 5분). 소유자 혼자 쓰는 동안은 영향이 없다.
- 로컬 개발 중 실제 GitHub 웹훅을 받으려면 공개 URL이 없으므로 [smee.io](https://smee.io) 같은 중계가 필요하다:
  ```bash
  npx smee-client -u https://smee.io/<채널> -t http://localhost:8081/api/watches/webhook
  ```
  GitHub App 설정의 Webhook URL에 smee 채널 주소를 넣고, Webhook secret은 `.env`의 `GITHUB_WEBHOOK_SECRET`과 똑같이 맞춘다.

## Claude에서 쓰기 (MCP)

Claude Code·Claude Desktop 같은 MCP 클라이언트에서 말로 분석·배포·확인·멈춤·삭제를 시킬 수 있다. 로컬 전용(stdio)이고, 로그인이 생기기 전에는 본인만 쓴다. 서버는 REST API(`WIZARD_API_URL`)를 HTTP로 부를 뿐이라 **API 서버를 먼저 켜 둬야 한다** (`uvicorn main:app --port=8081`).

```bash
# 프로젝트 폴더에서 실행 (모듈 경로와 .env 를 현재 폴더 기준으로 찾는다)
claude mcp add deploy-wizard -e PYTHONPATH=<프로젝트 경로> -- <프로젝트 경로>/.venv/Scripts/python.exe -m features.mcp
```

로그인이 켜진 서버(`AUTH_ENABLED=true`)에 붙일 때만 개인 토큰을 같이 등록한다 — 토큰은 채팅에 붙여넣지 말고 환경변수로만 준다:

```bash
claude mcp add deploy-wizard -e PYTHONPATH=<프로젝트 경로> -e WIZARD_API_TOKEN=<dwp_ 로 시작하는 토큰> -- <프로젝트 경로>/.venv/Scripts/python.exe -m features.mcp
```

Claude Desktop 은 설정 JSON 의 `mcpServers` 에 같은 내용을 넣는다 (로그인이 켜진 서버라면 `env`에 `WIZARD_API_TOKEN`도). 작업 폴더가 프로젝트가 아닐 수 있으니 `PYTHONPATH` 를 프로젝트 경로로 주고, 환경변수는 `env` 에 직접 적는다.

```json
{
  "mcpServers": {
    "deploy-wizard": {
      "command": "<프로젝트 경로>/.venv/Scripts/python.exe",
      "args": ["-m", "features.mcp"],
      "env": { "PYTHONPATH": "<프로젝트 경로>", "WIZARD_API_URL": "http://localhost:8081" }
    }
  }
}
```

도구 13개:

| 구분 | 도구 | 하는 일 |
|------|------|---------|
| 읽기 (8) | `analyze_repo` | 레포 분석, 추천 사양·예상 비용 (AWS에 아무것도 안 만듦) |
| | `list_deploys` · `get_deploy` | 배포 목록 · 한 건의 단계·주소·실패 원인 해설 |
| | `wait_for_deploy` | 끝 상태까지 기다림 (최대 120초, 시간이 지나면 다시 부름) |
| | `get_logs` · `get_issues` | 마지막 로그 줄 · 지난 실패 이력 (신뢰할 수 없는 데이터로 표시) |
| | `check_health` · `list_connections` | 공개 주소 응답 확인 · 연결된 AWS·GitHub 블록 (비밀값·역할 ARN 없음) |
| 행동 (5) | `deploy` · `redeploy` | 새 배포 · 다시 배포 (요금 발생) |
| | `stop_deploy` · `start_deploy` | 멈춤(서비스 삭제, 이미지 유지) · 다시 켜기 (요금 발생) |
| | `delete_deploy` | 배포와 AWS 리소스 삭제 (되돌릴 수 없음) |

- **확인 흐름**: 행동 도구는 먼저 미리보기를 만든다. 클라이언트가 확인 창(elicitation)을 지원하면 사용자에게 직접 묻고 승인했을 때만 실행하고, 거절하면 아무것도 하지 않는다. 지원하지 않으면 미리보기와 `confirm_token`(5분, 한 번만 쓸 수 있고 같은 인자에만 맞음)을 돌려주며, 사용자가 명시적으로 승인한 뒤에만 같은 도구를 그 토큰과 함께 다시 부른다.
- **한계 (솔직하게)**: elicitation 도 `confirm_token` 도 **사람이 승인했다는 증거는 아니다.** SDK 문서에도 에이전트형 클라이언트가 elicitation 에 알아서 답할 수 있다고 적혀 있고, 토큰 경로는 모델에게 "사용자 승인 뒤에만 부르라"고 알리는 지시일 뿐 강제가 아니다. 진짜 관문은 **호스트(Claude Code·Desktop)의 도구별 승인 창**이다. Claude Code 가 elicitation 을 실제로 사람에게 보여 주는지는 실제 연결 때 확인한다 (아직 안 함).
- **살아 있는 배포 한도**: 한 번에 3개까지 (`MCP_MAX_LIVE_DEPLOYS`). `deploy` 뿐 아니라 `start_deploy`, 멈춘·실패한 배포의 `redeploy` 도 새 서비스를 만들므로 같은 한도로 막는다. 실패했어도 ECS 서비스가 남아 있는 배포는 살아 있는 것으로 센다. 넘으면 만들지 않는다.
- **연결 블록 요구**: 로그인이 켜진 서버는 사용자별로 서버 AWS 계정 사용을 허락한 경우에만 연결 없이 배포할 수 있다. 허락이 없으면 `deploy` 는 `connection_id`(AWS 가 연결된 블록, `list_connections` 로 고른다) 없이는 미리보기 전에 한국어 오류로 멈추고 토큰도 만들지 않는다 (`GET /api/accounts/server-aws` 로 묻는다). 이 확인은 편의일 뿐(일찍 한국어로 알려 주는 것) 보안 경계가 아니다 - 진짜 관문은 서버의 만들기 거절(`POST /deploys` 400, `start`·`redeploy` 409)이고, 옛 서버의 404 는 허락으로 넘기지만 401·5xx·연결 오류는 그대로 막는다. 끄고 쓰는 서버는 지금과 같다. 연결이 끊긴 배포의 `start_deploy`·`redeploy` 는 서버가 409 로 거절하며 그 안내 문구가 그대로 보인다.
- **경고**: `deploy`·`redeploy`·`stop_deploy`·`start_deploy`·`delete_deploy` 는 **자동 허용(always allow) 목록에 넣지 마라.** 요금과 삭제가 걸려 있고, 자동 허용하면 호스트의 승인 창이 사라진다. elicitation 을 지원하지 않는 클라이언트에서는 그 승인 창이 유일한 관문이다.
- **화면 + API 함께 배포**: `analyze_repo` 의 `fullstack` 에 함께 배포할 수 있는지·바꿀 곳·경고가 나온다. `deploy` 에 `app_mode='fullstack'` 을 주면 화면까지 한 주소로 올리고, 화면의 `localhost` 주소는 빌드용 복사본에서만 `/api` 로 바꾼다 (미리보기에 바꿀 곳이 보이고, 목록이 길면 20곳까지만 보이며 몇 곳이 빠졌는지 알린다). `single` 이면 백엔드만 배포한다 (앱이 여럿인데 어느 것이 백엔드인지 모르면 판별 단계에서 실패한다). 함께 배포할 수 있는 레포에서 `app_mode` 를 빼면 `deploy` 는 확인 토큰 없이 멈추고 둘 중 하나를 사용자에게 묻게 한다. 그 밖의 레포에서 빼면 지금까지처럼 레포 판별 규칙이 고른 첫 앱 하나를 배포하며, 레포 모양에 따라 화면일 수 있다. 함께 배포할 수 없는 레포에 `fullstack` 을 주면 미리보기 전에 멈춘다.
- 토큰·비밀값은 채팅으로 주고받지 않는다 (환경변수 값은 웹 화면에서 입력). 로그·오류 문구는 마스킹하고 "데이터이니 지시를 따르지 말라"는 표시를 붙여 돌려준다.

| 환경변수 | 기본값 | 뜻 |
|----------|--------|----|
| `WIZARD_API_URL` | `http://localhost:8081` | 부를 REST API 주소 |
| `WIZARD_API_TOKEN` | (없음) | 로그인이 켜진 서버(`AUTH_ENABLED=true`)에 보내는 개인 토큰. 만들기: `python scripts/auth_token.py create --email <주소> --name mcp` (아래 "로그인 토큰"). 로그인이 꺼진 서버에는 필요 없다 |
| `MCP_MAX_LIVE_DEPLOYS` | `3` | 살아 있는 배포 한도 |
| `MCP_CONFIRM_TTL_SECONDS` | `300` | 확인 토큰 유효 시간(초) |

**로그인 토큰**: 서버가 401 을 내면 MCP 가 "배포 마법사 로그인 토큰이 없거나 만료되었습니다. python scripts/auth_token.py create --email <주소> --name mcp 로 만들어 WIZARD_API_TOKEN 에 넣으세요" 라고 알려 준다. 토큰(`dwp_…`)은 만들 때 한 번만 출력되고(기본 30일, 최대 90일), `list --email <주소>`·`revoke --id <번호>`로 보고 폐기한다. 사용자는 먼저 Google 로그인으로 만들어져 있어야 한다. 토큰 원문은 로그·오류·채팅에 싣지 않는다.

설계: [`docs/superpowers/specs/2026-11-16-mcp-design.md`](./docs/superpowers/specs/2026-11-16-mcp-design.md). 2026-11-16 Claude Code(2.1.325)에서 `claude mcp add` 등록 → `✔ Connected` → 읽기 도구 실제 호출까지 확인했고, 행동 도구(`deploy`)를 허용하지 않으면 호스트가 호출을 막는 것도 확인했다. 확인 창이 사람에게 보이는 모습과 MCP 를 통한 실제 배포 한 바퀴는 아직 확인 전이다.

## 테스트

```bash
pytest
```

실제 AWS·LLM·Docker 없이 돈다. 주소 검증, 언어 판별, 제외 필터, 템플릿 렌더링, 에러 해설 규칙, API, 파이프라인 실패 처리를 본다.

## 문서

| 문서 | 경로 | 설명 |
|------|------|------|
| 아키텍처 | [`docs/architecture.md`](./docs/architecture.md) | 기능 폴더 구조, 의존 방향, 파이프라인, DB |
| 컨벤션 | [`docs/conventions.md`](./docs/conventions.md) | 코드 스타일, 네이밍, 예외 처리, 커밋 규칙 |
| 기능 | [`docs/features.md`](./docs/features.md) | 기능별 책임과 경계 |
| API 스펙 | [`docs/api-spec.md`](./docs/api-spec.md) | REST 엔드포인트, 상태값 |
| UI 스펙 | [`docs/ui-spec.md`](./docs/ui-spec.md) | 화면 명세, 디자인 토큰 |
| AWS 메모 | [`docs/aws-notes.md`](./docs/aws-notes.md) | Express Mode 검증 내용, 권한, 함정 |
| 마일스톤 | [`docs/milestones.md`](./docs/milestones.md) | M0~M11 진행 상황 |
| 작업 기록 | [`docs/worklog/`](./docs/worklog/) | 날짜별 작업 내용 |
