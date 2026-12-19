# 아키텍처

## 구조 — 기능별로 나눈다

```
/
├── CLAUDE.md
├── README.md
├── docs/
├── main.py                     ← FastAPI 진입점. 라우터를 모으고 dist/ 를 서빙
├── index.html · vite.config.js · package.json   ← 화면 빌드 도구 (루트에서 실행)
│
├── features/                   ← ★ 기능 하나 = 폴더 하나 (서버 + 화면)
│   ├── deploys/                ← 배포 기록, 파이프라인 조립
│   │   ├── models.py  scheme.py  crud.py  services.py  router.py
│   │   ├── pipeline.py         ← 다른 기능의 services 를 순서대로 부른다
│   │   └── ui/                 ← DeployListPage, DeployDetailPage, …
│   ├── repos/                  ← scheme.py  services.py
│   ├── dockerfiles/            ← scheme.py  services.py  templates/
│   ├── builds/                 ← services.py
│   ├── express/                ← scheme.py  services.py
│   ├── explains/               ← scheme.py  services.py  ui/
│   ├── stacks/                 ← scheme.py  services.py  scan.py  proxy.py  render.py  templates/start.sh  ui/  (M8 - 화면+백엔드 함께 배포, DB·라우터 없음)
│   ├── envvars/                ← models.py  scheme.py  crud.py  scan.py  services.py  router.py  (환경변수 이름 감지·입력)
│   ├── advice/                 ← scheme.py  services.py  router.py  (배포 전 분석, DB 없음)
│   ├── pricing/                ← scheme.py  services.py  router.py  ui/  (비용 확인 - AWS 공개 가격 파일 읽기·캐시·추정, DB·AWS 호출 없음)
│   ├── databases/              ← models.py  scheme.py  crud.py  services.py  (M7 - RDS PostgreSQL 만들기·멈춤 스냅샷·복원·삭제 정책·비밀 주입. 라우터 없음 - 엔드포인트는 `deploys/router.py`, 상태 기계는 이 폴더 `services.py`)
│   ├── accounts/               ← scheme.py  crud.py  services.py  router.py  cloudformation/  ui/  (M6, 진행 중)
│   ├── watches/                ← services.py 만 (DB 없음, 상태는 Deploy에)  (M6, 진행 중 - 폴링만 완료)
│   ├── health/                 ← models.py  scheme.py  crud.py  services.py  (D1 - 1분마다 헬스체크 이력, 감시 루프)
│   ├── incidents/              ← models.py  scheme.py  crud.py  services.py  recovery.py  recovery_state.py  router.py  ui/  (D1 - 인시던트, 규칙 표 설명, 자동 복구; recovery_state 는 기록 반영 재시도·서버 재개. ui/ 는 계획 E)
│   ├── notifications/          ← models.py  scheme.py  crud.py  services.py  compose.py  dispatch.py  inbox.py  router.py  ui/  (D1 - 앱 안·메일·푸시 알림, 기기, 설정. ui/ 는 계획 E)
│   ├── auth/                   ← models.py  scheme.py  crud.py  google.py  services.py  router.py  ui/  (로그인 계획 - Google 로그인, 토큰, 현재 사용자 의존성, 개인 토큰, 계정 삭제, `GET /api/auth/config`. ui/ 는 로그인 화면 계획: 웹 로그인·내 정보·개인 토큰·경로 보호)
│   ├── gallery/                ← models.py  scheme.py  crud.py  services.py  router.py  labels.py  limiter.py  (M11 - 공개 갤러리: 목록·의견·신고·차단 표, 공개 읽기)
│   └── mcp/                    ← client.py  guard.py  scheme.py  services.py  server.py  __main__.py  (로컬 MCP 서버, DB·라우터 없음)
│
├── shared/                     ← 모든 기능이 쓰는 것
│   ├── settings.py             ← 환경변수 (pydantic-settings)
│   ├── database.py             ← async 엔진, 세션, Base, ensure_columns (옛 DB 열 보정), bootstrap_schema (서버 시작·scripts 가 같이 쓰는 표 만들기+열 보정)
│   ├── specs.py                ← 사양 프리셋 쌍 4개와 .env 기본 사양 검사 (features/pricing·express 가 같이 쓴다)
│   ├── aws_session.py          ← 세션 주입 (내 계정 / AssumeRole)
│   ├── llm.py                  ← 구조화 출력 전용 LLM 클라이언트 (Anthropic → Gemini 순서 대체, 쿨다운, docs/llm-notes.md)
│   ├── masking.py              ← 토큰 마스킹
│   ├── secrets.py · crypto_types.py ← Fernet(SECRET_KEY + SECRET_KEYS_OLD), 블라인드 인덱스·토큰 해시, 암호화 열 타입 Encrypted_Text
│   ├── ownership.py            ← 소유권 조건(owner_where) - u_id 가 None 이면 거르지 않는다
│   ├── migrate.py              ← 옛 DB 이전·시작 검사(동기, raw SQL) - scripts/migrate_login.py 가 쓴다
│   ├── proc.py                 ← git·docker 실행
│   └── ui/                     ← main.jsx, App.jsx, api.js, styles.css
│
├── app/                        ← Expo 모바일 앱 (독립 패키지, 서버·웹 코드를 가져오지 않음). src/components/ 에 한 화면 틀 FitScreen·FooterSlot, 설정 타일 SettingTile, ops/NotificationKinds (계획 F), 한글 어절 줄바꿈 `Text` 래퍼 `components/Text.js`, 인시던트 탭 `ops/IncidentTabs`·`ops/IncidentFacts` (계획 G, app/README.md)
├── scripts/                    ← setup_roles, m1_deploy, deploy_cli, cleanup
└── tests/                      ← pytest(*.py) + web/ (화면 로직 node:test, 계획 E)
```

### 왜 백/프론트로 나누지 않는가

"배포 목록에 헬스 상태를 붙인다" 같은 변경은 모델·서비스·라우터·화면을 한 번에 건드린다. 계층별로 나누면 네 폴더를 오가지만, 기능별로 나누면 `features/deploys/` 하나에서 끝난다. 기능을 통째로 지우거나 옮기기도 쉽다.

파이썬과 자바스크립트는 도구가 다르므로, 빌드 설정(`requirements.txt`, `package.json`, `vite.config.js`)만 루트에 나란히 둔다. Vite는 `@features`, `@shared` 별칭으로 각 기능의 `ui/`를 가져온다.

## 의존 방향

```
features/*  → shared/*      ✅
shared/*    → features/*    ❌
features/A  → features/B    services 끼리만 ✅ (B의 crud·models 를 직접 부르지 않는다)
ui/         → 같은 기능의 api.js, shared/ui, 다른 기능의 ui 컴포넌트 ✅
```

`databases`는 `shared/*`만 쓰고 다른 기능의 crud·models 를 부르지 않는다 (M7). 부르는 쪽은 services 로만 부른다: `deploys.pipeline`(분석 뒤 DB 감지, `provisioning_db` 단계, 서비스 생성 때 비밀·네트워크 값, `running` 뒤 이전 멈춤 스냅샷 정리), `deploys.services`/`router`(멈춤·다시 켜기·삭제 훅, `db_mode`·`db_delete_policy`, 선택 엔드포인트), `incidents.recovery`(재시작·되돌리기 때 같은 DB 환경·비밀을 읽기 전용으로), `pricing`(인스턴스·저장소 크기 상수만 가져온다), `advice`(분석 결과의 DB 감지·안내). `accounts`·`auth`는 계정·사용자 삭제 때 남은 DB 자원 알림을 `deploys.services`(`services_deploy_leftover_databases`) 로 받는다. 스크립트 `session_end.py`·`cleanup.py`는 `databases`의 서비스 함수를 직접 부른다. 순환 임포트가 되는 쪽은 함수 안에서 지연 임포트한다. 기능 조립은 `features/deploys/pipeline.py` 한 곳에서만 한다. `repos`·`dockerfiles`·`builds`·`express`·`explains`는 서로를 모른다 (예외: `dockerfiles`는 레포 요약을 위해 `repos`의 services 를 쓴다). `envvars`는 `deploys`가 파이프라인(분석 단계 저장, 배포 직전 값 확인, 컨테이너에 넣을 값)과 목록의 `env_pending`을 채우려고 services 로만 부른다. 반대로 `envvars`가 배포 존재를 확인하려고 `deploys`의 services 를 부르는데, 순환 임포트라 `envvars/services.py`에서는 함수 안에서 지연 임포트한다. `advice`는 DB에 쓰지 않고 `repos`·`envvars`·`accounts`(GitHub 토큰)·`pricing`(비용 채우기)의 services 만 부르며, 아무도 `advice`를 부르지 않는다 — 라우터만 있다. `pricing`은 `shared/settings`만 쓰고 다른 기능을 모른다 — `advice`(비용 채우기)와 `deploys`(만들 때 사양·증설 검사)가 `pricing`의 services 만 부른다 (MCP 는 REST 로 부른다). `accounts`·`watches`는 예외 — `deploys`가 배포에 쓸 AWS/GitHub 세션을 얻으려고 `accounts`의 services 를 부르고(M6, `pipeline.py`·`services_deploy_delete`·`services_deploy_get_remote`에 배선됨), `accounts`도 계정 삭제 시 연결을 끊으려고 `deploys`의 services 를 부른다(순환 임포트라 `accounts/services.py`에서는 함수 안에서 지연 임포트한다). `watches`는 `deploys`(폴링 대상 조회, 재배포 트리거)와 `accounts`(GitHub 토큰)의 services 만 부르고, 아무도 `watches`를 부르지 않는다 — `main.py`가 백그라운드 태스크로 직접 돌린다.

(D1) 운영 복구·알림 세 기능도 services 끼리만 부른다. `health.services`는 `deploys`(점검 대상 조회, 결과 반영)와 `incidents`(점검 결과 훅)를 부른다. `incidents.services`는 `express`(상태 조회)·`accounts`(세션)·`notifications`를, `incidents.recovery`는 거기에 `envvars`(복구 때도 환경변수를 같이 보낸다)를 더해 부르고, 필요할 때 `deploys`·`health`를 부른다. `deploys.services`는 목록의 `open_incident_id`를 채우려고 `incidents`를, `deploys.pipeline`과 `watches`는 알림을 보내려고 `notifications`를 부른다. `notifications.services`는 인시던트·배포를 읽으려고 `incidents`·`deploys`를 부른다. 순환 임포트가 되는 쪽(`incidents`↔`deploys`/`health`, `notifications`↔`incidents`/`deploys`)은 쓰는 함수 안에서 지연 임포트한다. 조립은 원래 `pipeline.py` 한 곳이라는 원칙의 예외가 하나 있다 — `incidents/recovery.py`가 복구 때 `express`의 갱신을 직접 부른다 (배포 파이프라인과 별개로, 이미 떠 있는 서비스에 두 가지 조치만 하는 자리라서).

(M8) `stacks`는 DB·라우터·AWS 호출이 없고 다른 기능은 `repos`(services·scheme)와 `shared`만 쓴다. 부르는 쪽: `deploys.pipeline`(판정·빌드용 복사본·`render`로 Dockerfile·nginx 설정 쓰기), `advice`(분석 응답의 `fullstack` 판정과 백엔드 복사본), `incidents.recovery`(함께 배포의 갱신에서 `PORT`를 빼는 `services_stack_environment`). 화면은 `advice/ui/AdvicePanel.jsx`가 `stacks/ui`의 `FullstackOption`을 그리고 `deploys/ui/DeployForm.jsx`가 `fullstackLogic.js`를 가져온다. `mcp`는 `stacks`를 임포트하지 않고 REST 응답(`fullstack`·`app_mode`)만 쓰며, 앱은 같은 로직을 `app/src/fullstackLogic.js`에 옮겨 적었다.

## 로그인과 소유권 (`features/auth`, 로그인 계획 2026-11-17)

백엔드(2026-11-17)와 웹·앱 로그인 화면(로그인 화면 계획 2026-11-28, `test`에 병합 `7ab5c33`)이 있다. **`AUTH_ENABLED` 기본은 `false`**라서 켜기 전까지 웹·앱·MCP 는 지금처럼 토큰 없이 동작하고 소유권 필터도 걸리지 않는다. 필요한 키는 `SECRET_KEY`+`BLIND_INDEX_KEY`(어느 모드에서나, 없으면 서버가 시작하지 않는다)와 `AUTH_JWT_KEY`(켤 때만).

- **구성**: `google.py`(Google `id_token` 검증 - 공개키 캐시·재요청 쿨다운, `aud` 는 플랫폼의 클라이언트 ID 만), `services.py`(로그인·리프레시 회전·재사용 시 계열 폐기·`current_user` 의존성·개인 토큰·계정 삭제), `router.py`(`/api/auth/*`, `/api/me`). 서버는 Google 클라이언트 시크릿을 쓰지 않는다 (`id_token` 만 검증).
- **로그인 플랫폼은 한 곳에서 정한다**: `features/auth/scheme.py` 의 `LOGIN_PLATFORMS` 매핑(`web`·`android` → 그 플랫폼이 `aud`로 받는 클라이언트 ID 설정 이름들; 안드로이드는 안드로이드 ID 와 서버(웹) ID)이 허용 플랫폼·`aud`·문서의 기준이다. iOS 는 2026-11-16 에 뺐지만 한 줄로 되살릴 수 있다 — `LOGIN_PLATFORMS` 에 `'ios'` 한 줄 + `GOOGLE_CLIENT_ID_IOS` 설정(`shared/settings.py`, `.env.example`) + 푸시 기기용 `SUPPORTED_PUSH_PLATFORMS`(`features/notifications/scheme.py`)에 `ios`. 나머지 iOS 작업(앱 설정·스토어 로그인 옵션 확인)은 [`app-web/README.md`](./app-web/README.md)의 "iOS 제거".
- **토큰 흐름**: 웹 = 액세스 JWT(15분, 메모리) + 리프레시(`dwr_…`, 30일, `HttpOnly` 쿠키 `dw_refresh`, 쿠키로 오는 요청은 `Origin` 확인). 앱 = 액세스 + 리프레시를 본문으로 받아 안전한 저장소에. **MCP(stdio) = 개인 토큰(PAT, `dwp_…`, 기본 30일·최대 90일)을 `WIZARD_API_TOKEN` 으로** — `python scripts/auth_token.py create --email <주소> --name mcp`. 서버는 리프레시·개인 토큰을 SHA-256 해시로만 저장하고(고엔트로피라 HMAC 불필요), 사용자 찾기는 HMAC 블라인드 인덱스(`BLIND_INDEX_KEY`, 암호화 키와 별도)로 한다. MCP 서버는 모듈을 임포트하지 않고 REST 만 부르므로(위 절) 토큰 헤더만 붙이고, 로그인이 켜진 서버가 401 을 내면 토큰 만드는 방법을 한국어로 안내한다.
- **클라이언트 토큰 흐름 (로그인 화면 계획)**: 클라이언트는 공개 `GET /api/auth/config`(`auth_required`·`login_available`·`platforms`·`google_client_id_web`·`pat_default_days`·`pat_max_days`, 비밀 없음)로 로그인이 필요한지·할 수 있는지를 알고(401 로 추측하지 않는다, 404 인 옛 서버는 "끔"), Google 이 준 `id_token`만 `POST /api/auth/google`로 보낸다. 액세스 토큰은 양쪽 모두 **메모리에만** 둔다.
  - **웹**: `shared/ui/session.js`(토큰 보관·단일 갱신·구독, features 를 모른다)와 `shared/ui/tabSync.js`(`navigator.locks` 잠금 + `BroadcastChannel('dw-auth')`로 여러 탭의 갱신을 하나로 묶고 로그아웃·새 세션을 알림)를 `shared/ui/api.js`의 `request()`가 쓴다 — 토큰을 붙이고, 401 이면 갱신 한 번 뒤 한 번만 재시도하며(`/api/auth/google`·`refresh`·`logout`·`config` 제외), 토큰 없이 401 을 받은 탭은 설정을 다시 읽게 알린다(`onUnauthorized`). 리프레시는 서버가 굽는 `dw_refresh` httpOnly 쿠키라 JS 가 보지 않는다. 화면·흐름(`AuthProvider` 시작 확인·`RequireAuth` 경로 보호·`LoginPage`·`MePage`·`TokensCard`·`DeleteAccountCard`)은 `features/auth/ui/`가 가지고 `shared/ui/App.jsx`가 경로만 잇는다. 브라우저에는 값이 `1`뿐인 `dw-had-session` 힌트만 남긴다 (끈 서버에서 시작 때 갱신을 해 볼지 정함). `features/auth/ui/userData.js`가 로그아웃·계정 삭제 때 지우는 사용자별 저장값 이름 하나(`features/accounts/ui/pickedBlock.js`의 `PICKED_BLOCK_KEY`)를 가져온다.
  - **앱**: 같은 구조를 `app/src/auth/`에 옮겨 적었다 (앱은 `app/` 밖을 가져오지 않는다 - `session.js`·`logic.js`는 웹의 같은 이름과 같은 의미이고 한쪽을 고치면 다른 쪽도 고친다. 앱에는 탭이 없어 탭 동기화가 없다). 리프레시 원문은 안드로이드에서 `expo-secure-store`에만 두고(`tokenStore.js`, 쓰기가 실패하면 메모리에 둔다), 웹 번들은 웹처럼 쿠키를 쓴다. Google 로그인 호출은 `google.js` 한 파일 뒤에 있다 (안드로이드: `@react-native-google-signin/google-signin`, 개발 빌드 필요 / 웹 번들: `google.web.js`의 GIS). 앱 `Platform.OS`를 서버 `LOGIN_PLATFORMS` 이름으로 바꾸는 곳은 `platform.js` 한 곳이고 iOS 는 `null`(지원 안 함). 경로 보호는 루트 `app/_layout.js`가 `AuthProvider`의 상태(`authRoute`)로 하고, 로그아웃은 푸시 기기 등록 해제 → 서버 로그아웃 → 세션 → 사용자별 저장값 → Google 로그아웃 순서다. 로그인 뒤에는 이미 알림을 받던 기기만 새 사용자로 다시 등록한다 (권한 창 없음).
  - 계정 삭제는 서버가 AWS·GitHub 를 부르지 않으므로 화면도 서비스를 대신 멈추거나 지우지 않는다 (규칙 3): 409 는 살아 있는 서비스 링크만, 200 은 남은 ECR 저장소 이름과 직접 지우라는 안내를 보인다.
- **소유권 규칙**: 소유 열(`u_id`)은 **최상위 표에만** 있다 — `deploys`·`aws_accounts`·`github_installations`·`connections`·`notifications`·`push_devices`·`notification_settings`. 자식 표(`deploy_logs`·`deploy_issues`·`deploy_releases`·`deploy_env_vars`·`health_checks`·`incidents`·`recovery_actions`)는 부모 배포를 따라간다. 새 표를 만들면 어느 쪽인지 정해야 하고, `tests/test_ownership_deploys.py::test_ownership_table_coverage`(소유 열 또는 부모 FK 체인 검사)가 빠뜨림을 막는다. 모든 라우터는 `Depends(current_user)`가 걸려 있어야 하고(공개 경로 `PUBLIC_PATHS` 제외) `tests/test_auth_current_user.py`가 모든 라우트를 훑어 확인한다. 남의 자원은 403 이 아니라 404. 서버 안 백그라운드(파이프라인·헬스·감시·자동 복구)는 주인과 상관없이 모든 배포를 다룬다. `AUTH_ENABLED=false` 에서는 소유권을 보지 않는다.
- **GitHub 설치 연결 (켬 모드, 보안 관문 계획 Task 3)**: Setup URL 의 `installation_id` 는 위조할 수 있다(`docs/github-notes.md` G4e)라 "주장"으로만 쓴다. 설치 시작 때 붙인 서명 `state`(`gh_state`)가 돌아오면 Setup URL 레그(`GET /api/accounts/github/callback`)는 **저장하지 않고** `installation_id` 를 사용자(`u`)·블록(`c`)에 묶은 새 서명 `state`(`gh_claim`, 15분)로 브라우저를 GitHub `login/oauth/authorize` 로 보낸다. 돌아온 OAuth Callback URL 레그(`GET /api/accounts/github/oauth-callback`)가 `code` 를 사용자 토큰으로 바꾸고 `GET /user/installations` 에 그 `installation_id` 가 있을 때만 저장한 뒤 토큰을 폐기한다(`features/accounts/github_oauth.py`, 토큰은 메모리에서만). 확인하지 못한 모든 경우(GitHub 응답 불명·`code` 없음·목록에 없음)는 저장 없이 `github_unverified`. **한계**: 목록 포함은 "이 사용자에게 접근 권한이 있다"이지 "설치한 사람"의 증명이 아니다(조직 구성원도 보일 수 있음, G4c) — 서명 `state` 가 `installation_id` 를 이 사용자에게 묶는 것이 추가 장치다. 또 서명 `state` 는 가진 사람이 쓰는 토큰이라, 예전에는 공격자(허락된 로그인 사용자)가 자기 `state` 로 만든 authorize·콜백 주소를 피해자가 열기만 해도 피해자가 접근할 수 있는 설치가 공격자에게 묶일 수 있었다(우리 서비스에서 아직 아무도 연결하지 않은 설치와 연결했다가 끊은 설치, 공격자가 얻는 것은 그 설치의 비공개 레포 읽기 권한 - `installation_id` 는 순번 숫자라 짐작하기 쉽다). 이것을 **시작한 브라우저의 쿠키 nonce(D7)** 로 막았다: `GET /api/accounts/github/install-url` 은 이제 GitHub 주소가 아니라 우리 서버의 `GET /api/accounts/github/start?t=<티켓>`(5분짜리 서명 티켓, `typ="gh_ticket"`, `u`·`c` 만 싣고 nonce 는 싣지 않는다) 상대 주소를 돌려주고, 클라이언트(웹은 같은 창, 앱은 시스템 브라우저)가 그 주소를 **설치를 마칠 브라우저로** 연다(HTTP 클라이언트가 아니라 브라우저가 응답을 받아야 쿠키가 그 브라우저에 생긴다). `/start`(공개, 티켓 확인) 가 그 브라우저에 `dw_gh_nonce` 쿠키(HttpOnly, SameSite=Lax - GitHub 가 돌려보내는 교차 사이트 최상위 GET 에도 실려야 해서 Strict 는 못 쓴다, Path=/api/accounts/github, 15분, Secure 는 `AUTH_COOKIE_SECURE`)로 새 nonce 를 굽고, `gh_state` 에 nonce 의 HMAC-SHA256 해시 `nh`(앞 32자)만 실어 GitHub 설치 화면으로 302 한다. 두 콜백은 쿠키 nonce 를 같은 방식으로 해시해 `nh` 와 상수 시간(`hmac.compare_digest`)으로 비교하고, 쿠키가 없거나 다르면 어느 검사가 걸렸는지 가리지 않고 저장·GitHub 호출 없이 `github_error`; Setup URL 레그는 `nh` 를 `gh_claim` 에 이어 싣는다. 흐름이 끝나는 응답(저장·거절·오류, authorize 로 가는 중간 응답은 제외)은 쿠키를 지운다. 그래서 공격자가 자기 브라우저로 만든 authorize 주소나 훔친 `state` 는 피해자의 브라우저에 그 nonce 쿠키가 없어 저장되지 않는다. 끔 모드도 `state` 가 있으면 같은 확인을 한다(`state` 없는 콜백은 예전대로 받는다). 티켓·`gh_state`·`gh_claim`·액세스 토큰은 `typ` 가 달라 서로 대신 쓰지 못한다. **남는 한계**: (1) 쿠키는 브라우저당 하나라 설치를 두 번 연달아 시작하면 나중 것만 통한다(먼저 것은 `github_error`, 다시 [계정 추가]). (2) `/start` 를 연 호스트와 GitHub App 의 Setup URL·Callback URL 호스트가 같아야 쿠키가 간다 - 개발에서는 둘 다 Vite 주소, 앱은 API 주소가 Setup URL 호스트일 때만 끝까지 가고 아니면 `github_error`. (3) 공격자가 자기 `/start` 주소(티켓은 5분)를 피해자가 열게 하는 경우는 남는다 - 피해자가 GitHub 설치 화면에서 설치·저장까지 직접 해야 하고, 그 설치가 공격자 블록에 묶인다(티켓을 짧게 둔 것이 완화). (4) 쿠키가 GitHub 의 리다이렉트 요청에 실리는지를 포함해 **실제 GitHub 로 확인하지 않았다(P4)**. 끔 모드는 지금처럼 Setup URL 에서 바로 저장하고 새 콜백은 아무것도 하지 않는다. 설치 뒤 돌아온 요청의 쿼리(`code`·`state`)는 uvicorn 접근 로그에 남지 않게 `shared/access_log.py` 필터가 시작·콜백 세 주소(`/start` 의 티켓 포함)의 쿼리를 지운다(그래도 `code` 는 한 번 교환하면 못 쓰고 `state` 는 15분이 지나면 못 쓰게 했다). OAuth 레그는 저장 전에 state 의 `u` 가 지금 active 사용자인지 다시 확인하고, 확인 뒤 저장이 실패해도 `github_error` 로 돌려보낸다.
- **서버 AWS 계정 대신 쓰기 막기 (`aws_binding`, 켬 모드, 보안 관문 계획 Task 4·5·7)**: 배포의 `aws_binding`(`server`|`account`, `deploys` 열 — 기존 행은 `null`)이 "처음부터 서버 계정(소유자 개발 배포)"과 "계정이 있었는데 연결이 끊김"을 구분한다. 서버 세션을 만드는 곳(새 배포·다시 배포·자동 재배포·다시 켜기·이어서 배포·자동 복구·멈춤·삭제·`session_end.py`)은 모두 `Aws_Account_Service.services_aws_account_session_for_deploy` 하나를 거치고, `tests/test_aws_binding.py` 의 구조 시험(`test_no_direct_deploy_session_build`)이 다른 길로 `get_aws_session()` 등을 부르는 새 코드를 막는다(`getattr` 문자열·`importlib` 은 못 잡는다). 판정은 아래 표이고 **끔 모드는 지금과 같이 항상 서버 세션**이다.

  | `aws_account_id` | `aws_binding` | 켬 모드 결과 |
  |---|---|---|
  | 있음 | 무엇이든 | 그 계정의 위임 세션 - 켬 모드에서는 계정이 `verified` 일 때만. 아니면 새 작업(만들기·갱신·템플릿·자동 복구·증거 수집)은 `MESSAGE_AWS_NOT_VERIFIED` 로 거절, 멈춤·삭제·작업 종료는 역할이 남고 `last_verified_at` 이 있는 계정만 |
  | 없음 | `account` (연결이 끊김) | 항상 실패(`MESSAGE_AWS_UNLINKED`) — 멈춤·삭제·작업 종료도 서버 세션으로 내리지 않고, 리소스는 자동으로 지우지 않는다(하드 규칙 3) |
  | 없음 | `server` 또는 `null` | `users.server_aws_allowed` 가 참인 사용자만 서버 세션(소유자는 `assign-owner` 가 켠다). 아니면 만들기·갱신은 `MESSAGE_SERVER_AWS_DENIED`. 멈춤·삭제·작업 종료(요금을 줄이는 동작)는 허락이 없어도 서버 세션으로 한다. 주인 없는 행(`u_id` 없음)은 만들기·갱신 거절, 정리만. **`null` 은 옛 행이다**: 이 변경 전에 AWS 계정 연결이 끊긴 배포도 `aws_binding NULL`·계정 없음이라 "처음부터 서버 계정"과 구별되지 않아 서버 계정 배포로 읽힌다(허락된 소유자의 다시 배포는 서버 계정으로 돈다, `status` 의 "서버 계정 배포" 개수에도 섞인다). 소유자 혼자 쓰는 동안은 영향이 없다 |

  요청이 들어올 때의 거절(`POST /api/deploys` 400, `start`·`redeploy`·`env/continue` 409)과 AWS 계정 연결 해제 409(리소스가 남은 배포, D5)는 [`api-spec.md`](./api-spec.md) "AWS 묶음 검사". MCP 의 `GET /api/accounts/server-aws` 확인은 일찍 알려 주는 편의일 뿐 경계가 아니고 진짜 관문은 서버의 400·409 이다. 확인된 것은 가짜 세션·가짜 HTTP 로 한 시험뿐이고 실제 AWS 로는 확인하지 않았다.

  **알려진 한계 (옛 행)**: 켬 모드의 역할 등록은 이제 관문을 못 거친 역할을 저장하지 않지만, 이전 버전의 실패 분기가 이미 저장한 행 - `verified` 가 아니면서 검증을 거치지 않은 `role_arn` 이 있고 `last_verified_at` 도 찍힌 계정 - 은 멈춤·삭제·작업 종료(cleanup)의 `usable` 판정을 통과해 그 역할로 assume 한다(새 작업에는 쓰이지 않는다). 동작은 바꾸지 않았다. 실제 DB 에 이런 행이 있는지는 `python scripts/migrate_login.py status` 의 "확인 안 된 상태인데 역할이 남고 last_verified_at 이 있는 AWS 계정" 줄(개수만, 읽기 전용)로 본다. 0건이면 이 한계는 해당 없고, 1건 이상이면 소유자가 그 계정을 다시 확인(`reverify`)하거나 연결을 정리할지 정한다.
- **소유자가 직접 돌리는 스크립트는 사용자별로 나뉘지 않는다 (여러 사용자에게 열기 전 알아 둘 것, 스크립트는 아직 그대로)**: `session_end.py`·`cleanup.py` 는 서버 프로세스 밖에서 소유자가 돌리며 모든 사용자의 배포·`managed-by` 태그 리소스를 다룬다. `session_end.py` 의 계정 점검은 확인된 모든 사용자 AWS 계정에서 위임 역할로 `cf-templates` 파일을 지우고, `cleanup.py` 는 리소스를 지운 뒤에도 DB 의 `service_arn` 을 비우지 않아 낡은 값이 남는다(개발 계정만 다루며 태그로만 찾는다 — 하드 규칙 8). 사용자 계정 안의 리소스는 그 사용자 것이므로, 다른 사람에게 서버를 열면 이 두 스크립트를 쓰기 전에 대상 범위(사용자·계정)를 좁히는 방법을 정해야 한다.
- **`AUTH_ENABLED` 전환 순서** (실제 DB 는 아직 하지 않았다 - `docs/milestones.md` "소유자가 할 일"): 키 준비(`SECRET_KEY`·`BLIND_INDEX_KEY`·`AUTH_JWT_KEY`, 백업) → `.env` 에 `AUTH_ALLOWED_EMAILS`·`GOOGLE_CLIENT_ID_*` → 이전(`scripts/migrate_login.py`: backup → status → encrypt --yes → 서버 켜고 주인이 한 번 로그인 → assign-owner --email --yes) → `assign-owner` 한 번 더 → `AUTH_ENABLED=true`. 로그인 화면은 로그인 화면 계획에서 생겼고(첫 로그인은 끔 모드에서도 웹 `/login`), 켜기는 소유자가 한다 (루트 `README.md`의 "Google 로그인과 켜는 순서"). 보안 관문 두 개는 코드에서 닫혔다(위 "GitHub 설치 연결"·"서버 AWS 계정 대신 쓰기 막기"). 소유자가 남에게 열기 전에 할 일: 실제 GitHub 로 한 번 연결해 보는 P4(아래 실제 확인 안 된 항목 포함 - 쿠키 nonce(D7)가 GitHub 리다이렉트에 실리는지도 여기서 본다). GitHub 설치 소유 확인은 "접근 권한 있음"까지이고 설치자 증명이 아니다(G4c). `state` 는 시작한 브라우저의 쿠키 nonce 에 묶었다(D7, 위 "GitHub 설치 연결" 참고).
- 로그인한 사용자가 지우는 것·남기는 것(`DELETE /api/me`)은 [`api-spec.md`](./api-spec.md) "DELETE /api/me" — DB 기록만 지우고 AWS·GitHub 는 부르지 않는다 (하드 규칙 3).

## 로컬 MCP 서버 (`features/mcp`)

Claude 같은 MCP 클라이언트가 stdio 로 붙는 별도 프로세스(`python -m features.mcp`)다. 서버 모듈(`deploys`·`accounts` 등)을 **임포트하지 않고** `client.py`의 `Wizard_Client`가 REST API 를 HTTP 로 부른다 (주소 `WIZARD_API_URL`, 토큰 `WIZARD_API_TOKEN` 은 로그인이 켜졌을 때 Bearer 로 보내는 개인 토큰). 그래서 의존 방향은 `features/mcp -> shared/settings`(설정)와 `shared/masking`(`guard.py`의 마스킹) 둘뿐이고, 아무도 `mcp`를 부르지 않는다. 같은 REST 를 웹·앱과 함께 쓰므로 API 스펙은 바뀌지 않는다.

- `services.py`: 도구 로직 (첫 인자 `Wizard_Client`). 응답을 허용 목록 요약으로 줄이고, 로그·오류·해설은 `guard.py`로 마스킹·자른 뒤 "신뢰할 수 없는 데이터" 표시로 감싼다.
- `server.py`: 도구 13개 등록(읽기 8, 행동 5). 행동 도구는 `confirm_token` 이 없으면 미리보기를 만든 뒤, 클라이언트가 elicitation 을 지원하면 사용자에게 직접 묻고, 아니면 미리보기와 확인 토큰(`Confirm_Store`, 5분·1회용·도구와 인자에 묶임)을 돌려준다. 살아 있는 배포 한도(기본 3)는 서비스 한 곳에서 검사한다.
- 자동 조치는 늘리지 않는다 — 확인 없이 AWS 를 바꾸는 도구가 없다 (하드 규칙 3).
- `deploy` 도구는 사양(`cpu`·`memory`)·예정 시간(`planned_hours`)·자동 증설(`min_tasks`·`max_tasks`·`scale_metric`·`scale_target`) 인자를 받고, 미리보기에 `POST /api/pricing/estimate` 결과로 만든 비용 줄(시간당·한 달·예정 시간 금액, 증설 최대치, ARM64 비교, 포함되지 않는 것)을 붙인다. 가격을 못 얻으면 "가격을 가져오지 못했습니다" 한 줄을 넣고 미리보기는 그대로 만든다.
- 한계: elicitation 도 확인 토큰도 사람이 승인했다는 증거가 아니다 (에이전트형 클라이언트가 elicitation 에 스스로 답할 수 있고, 토큰 경로는 모델에게 주는 지시일 뿐이다). 실제 관문은 호스트의 도구별 승인 창이므로 행동 도구 5개를 자동 허용 목록에 넣지 않는다. 서버가 강제하는 것은 살아 있는 배포 한도(`deploy`·`start_deploy`·멈춘/실패한 배포의 `redeploy`)와 토큰 바인딩·만료뿐이다.

## 계층

```
Router → Service → CRUD → Model
```

| 계층 | 역할 | 규칙 |
|------|------|------|
| Router | 엔드포인트 | 로직 없음. `Depends(get_db)`, `response_model` 지정 |
| Service | 비즈니스 로직 | `commit` / `rollback` / `HTTPException` 은 여기서만 |
| CRUD | DB 처리 | `flush` 까지만. 예외를 삼키지 않는다 |
| Model | 테이블 정의 | SQLAlchemy 2.0 `Mapped` |

DB가 없는 기능(`repos`, `builds` …)은 `services.py`만 있다.

## 배포 파이프라인

`POST /api/deploys` → 기록 생성 → `Deploy_Pipeline.pipeline_start(d_id)`가 asyncio 태스크로 실행.

| # | status | 하는 일 | 담당 |
|---|--------|---------|------|
| 1 | `cloning` | `git clone --depth 1` → 커밋 해시. GitHub 연결 있으면 설치 토큰으로 (M6) | `repos`(+`accounts`) |
| 2 | `analyzing` | 매니페스트로 언어 판별(규칙), 인코딩 정리. 이어서 소스에서 환경변수 **이름**만 찾아 `deploy_env_vars`에 저장 (규칙으로 종류 분류, 모르는 것만 AI가 목록 중 하나 선택) | `repos` + `envvars` |
| 3 | `generating` | 정식: 템플릿+LLM 빈칸 (빌드 뒤 **root 가 아닌 사용자**로 실행: Node `node`, Python `app`(uid 10001). 1024 미만 포트는 root 만 열 수 있어 root 유지) / 실험: LLM 순수 생성 / 레포에 Dockerfile 있으면 그대로 (둘 다 사용자 변경 없음) | `dockerfiles` |
| 4 | `building` | `docker build --platform linux/amd64`. 실패 시 Dockerfile 자가수정 (정식 2회·실험 1회, Docker 엔진 연결 불가 오류는 제외) | `builds` + `dockerfiles` |
| 5 | `pushing` | ECR 리포지토리 생성, 로그인(매번 새 토큰), 푸시 | `builds` |
| 5b | `provisioning_db` | (PostgreSQL 앱이고 사용자가 만들기를 골랐을 때만) 서브넷 그룹·보안그룹·비밀·RDS 생성 → `available` 대기 → 컨테이너에 넣을 비밀 참조 만들기. 아직 안 골랐으면 `needs_input` 으로 멈춘다. 멈춘 DB(`snapshotted`)는 스냅샷에서 복원한다. 이미 `available` 이면 건너뛴다 | `databases` |
| ⏸ | `needs_input` | 첫 배포에서 값이 빈 필수 환경변수가 있으면 `deploying` 직전에 멈춰 사용자 입력을 기다린다. 실패가 아니라 대기다 — `PROGRESS_STATUSES`에 넣지 않아 재시작 복구(`pipeline_recover`)가 건드리지 않는다. `POST /env/continue`로 `deploying`부터 이어 간다 | `envvars` |
| 6 | `deploying` | Express Mode 서비스 생성(또는 갱신, 일반 설정 값은 `primaryContainer.environment`로) → 배포 완료까지 폴링 | `express` |
| 7 | `running` | 주소 저장 | |
| ✗ | `failed` | 멈춘다. 에러 해설(규칙 → LLM)을 저장한다. **리소스는 지우지 않는다** | `explains` |

- 블로킹 작업(git·docker·boto3)은 `asyncio.to_thread`로 돌린다.
- 로그는 작업 스레드에서 `Deploy_Log_Buffer`에 쌓이고 1초마다 DB에 쓴다. 화면은 `GET /logs?after=`로 새 줄만 가져간다.
- 환경변수 **값**은 로그·API 응답·AI 프롬프트·에러 글 어디에도 싣지 않는다. 스캐너는 `.env` 같은 제외 파일을 열지 않고, `.env.example`·compose는 이름만 읽는다. 로그에는 개수와 이름만 남긴다.
- 서비스 ARN은 **받자마자** 저장한다. 이후에 실패해도 정리할 수 있어야 한다.
- DB 와 멈춤·삭제 (M7): [멈춤]은 서비스를 내린 **뒤** DB 를 스냅샷 -> 삭제(`snapshotted`)한다. DB 만 못 멈추면 멈춤은 그대로 끝내고 경고를 남기며, 이때는 `services_deploy_stop_database` 나 작업 종료가 다시 멈춘다. [다시 켜기]는 이미지가 있으면 `provisioning_db`(복원)부터 시작하고, 서비스가 `running` 이 된 **뒤에만** 이전 멈춤 스냅샷을 정리한다 (복원·`running` 실패 시 아무것도 지우지 않음). 멈춤은 스냅샷 이름을 AWS 호출 전에 기록하고(`snapshotting`) 끊겨도 같은 이름으로 이어서 끝낸다. DB 삭제 요청이 간 뒤 실패하면 `snapshotted`(스냅샷 id 포함), 요청 전 실패면 `available` 로 둔다. 복원 요청이 받아들여진 뒤 실패하면 `restoring` 으로 남겨 다시 켜기가 이어서 기다리게 한다. 작업 종료는 떠 있는 DB 를 같은 길로 멈추고(`databases` 보고, `snapshotting` 은 이어서 끝냄), `creating`·`restoring` 인 DB 가 살아 있으면 지우지 않고 요금이 나간다고 알리며, 비밀·스냅샷은 남긴다. 삭제는 `snapshot`·`keep`·`drop` 정책대로 서비스·이미지 삭제 **뒤** DB 를 처리하며, DB 처리가 실패하면 배포를 `deleted` 로 표시하지 않고 다시 누르면 이어서 지운다.
- 서버가 재시작되면 진행 중이던 배포는 `failed`로 돌려놓는다 (`pipeline_recover`).
- (M6) 코드 변경 감지 폴링(`Watch_Service.services_watch_poll_loop`)은 `main.py`의 `lifespan()`에서 시작하는 별도 백그라운드 태스크다. `pipeline_recover`(한 번 await, 시작을 막음)와 다르게 서버가 떠 있는 동안 계속 돌고, 종료 시 `cancel()` + await로 정리한다.
- `[다시 배포]`는 처음부터 돌지 않는다. `error_step` 앞의 단계는 저장된 값(커밋, 판별 결과, Dockerfile, 이미지 주소)이 있으면 건너뛴다 (`pipeline_resume_from`). `pushing` 실패는 로컬 이미지가 남아 있을 때만 `building`도 건너뛴다 — `docker image inspect`로 확인한다.
- (M6) ECR 푸시·Express Mode 배포에 쓸 AWS 세션은 `Deploy_Pipeline.pipeline_get_aws_session(deploy.aws_account_id)` → `Aws_Account_Service.services_aws_account_build_session`이 만든다. `aws_account_id`가 없으면 지금까지처럼 개발 세션(M1~M5 그대로), 있으면 그 계정으로 `sts:AssumeRole`. `services_deploy_delete`도 같은 함수로 세션을 만든다 — 삭제가 항상 배포에 쓴 것과 같은 계정을 지우도록. ECS 실행·인프라 역할 ARN도 같은 기준으로 고른다: 연결된 계정이면 `pipeline_get_role_arns` → `services_aws_account_role_arns`가 그 계정의 역할(CFN 템플릿이 만든 것)을 주고, 없으면 `.env`의 `ECS_*_ROLE_ARN`.

### 원격 빌더 흐름 (`features/builds/remote.py`, `BUILDER=remote`, 2026-12-20 - 실제 AWS 미검증)

설계는 [`superpowers/specs/2026-12-17-remote-builder-design.md`](./superpowers/specs/2026-12-17-remote-builder-design.md), 호출 모양은 [`aws-notes.md`](./aws-notes.md) "원격 빌더 호출". 파이프라인 시작에서 `open` 이 작업(`Builder_Job`, 모듈 전역 `JOBS[d_id]`)을 **등록만** 하고, 인스턴스는 첫 `build`·`image_config`·`push` 호출에서 **그때 켠다** (배포 단계만 도는 이어하기는 켜지 않는다). 서버는 빌드 폴더 tar.gz 와 단계 객체를 S3 `jobs/<작업 번호>/` 에 올리고, 인스턴스의 에이전트가 서명 주소로 단계를 받아 `docker build`·`inspect`·`push` 를 하며 로그·결과를 올린다. 서버 쪽 S3 접근은 서버 역할이 아니라 단계마다 새로 assume 한 작업 역할(`DeployWizardBuilderJob`)로 한다. ECR 로그인 토큰은 빌드가 **끝난 뒤** `push` 단계 객체에만 담는다 (UserData·첫 단계에는 없다). 정리는 파이프라인의 `close`(성공·실패 모두), 서버 시작 때의 정리(`main.py`, 태그가 맞는 빌더 인스턴스를 전부 끈다), `session_end.py`·`cleanup.py`, 인스턴스 안의 자체 종료 타이머(`BUILDER_MAX_MINUTES`, 기본 90)가 한다. 올리기가 끝나면 파이프라인이 곧바로 `close` 해 인스턴스를 배포 시간 내내 켜 두지 않는다 (에이전트도 올리기 단계 뒤에는 0 으로 끝나 UserData 의 마지막 `shutdown` 이 돈다). 빌더 인프라 오류(`Builder_Unavailable`: 켜기·자리·사망·시간 초과·결과 읽기)는 Dockerfile 자가수정·"화면 빌드 실패" 문구로 이어지지 않는다 - docker 종료 코드 실패만 로컬과 같게 `Proc_Error`.

### 화면 + 백엔드 함께 배포 (`features/stacks`, M8)

설계는 [`superpowers/specs/2026-12-09-fullstack-design.md`](./superpowers/specs/2026-12-09-fullstack-design.md). **실제 AWS 로는 아직 돌리지 않았다** (가짜 시험과 내 PC 의 Docker 확인 `scripts/stack_local_check.py` 뿐). `deploys.app_mode='fullstack'`일 때만 아래 흐름이고, 비어 있거나 `single`이면 앱 하나를 배포한다 (`single`은 백엔드를 주 앱으로 고르고, 비어 있으면 `repos` 판별 규칙의 첫 앱 그대로 - 화면이 레포 루트에 있는 모양에서는 그 첫 앱이 화면일 수 있다). 새 상태값은 없다.

- **주소 하나**: 컨테이너 하나에 nginx(공개 포트 `18080`, 상태 확인 `/__dw_health`는 백엔드의 상태 확인 경로로 전달)와 백엔드. `/api/…`는 접두사를 떼고 백엔드로, 개발 서버 중계와 같은 접두사도 백엔드로, 그 밖은 화면 파일(없는 경로는 `index.html`). 둘 중 하나가 죽으면 `templates/start.sh`가 컨테이너를 끝낸다.
- **파일**: `services.py`(함께 배포 판정·요약, 빌드용 복사본 만들기와 주소 바꾸기, 컨테이너 환경변수), `scan.py`(화면 코드에서 API 호출 방식 읽기), `proxy.py`(Vite·CRA 중계 설정 읽기), `render.py`(화면·합치기 Dockerfile, nginx 설정), `scheme.py`, `ui/`. 규칙만 쓰고 LLM 은 백엔드 Dockerfile 빈칸(`dockerfiles`)에서만 쓴다.
- **빌드용 복사본**: `work/stack_<d_id>/front`·`back`. `.git`·`.env*`·키 파일·`node_modules`·레포의 `Dockerfile`·`*.dockerignore`를 빼고, 심볼릭 링크는 따라가지 않으며, `.npmrc`·`.yarnrc*`는 인증값이 없을 때만 넣는다. `localhost` 주소는 화면 복사본에서만 `/api`로 바꾼다. 환경변수·DB 감지는 `.env.example` 계열을 더한 별도 복사본(`stack_<d_id>_scan`)을 읽고 지운다.
- **세 번 빌드** (`building` 한 단계 안): ① 화면 `deploy-wizard-<d_id>-front` (실패하면 "화면 빌드에 실패했어요"로 멈추고 자동 수정하지 않는다) → ② 백엔드 `…-back` (지금의 Dockerfile 생성·자가수정 그대로, 레포의 Dockerfile 은 쓰지 않는다) → ③ 합치기 `deploy-wizard-<d_id>:<커밋>` (백엔드 이미지 + nginx + 화면 파일). ECR 에는 ③만 올린다.
- **열 4개** (`deploys`): `app_mode`(`single`|`fullstack`), `front_dir`, `back_port`·`back_health_path`(합친 이미지 안 백엔드의 값. `port`·`health_check_path`는 밖에 여는 `18080`·`/__dw_health`).
- **환경변수·DB**: 백엔드에만 들어간다. 화면 빌드에는 API 주소 변수에 `/api`만 넣는다. 사용자의 `PORT`는 컨테이너에 넣지 않는다 (자동 복구의 갱신도 같다).
- **다시 배포**: 판정(`analyzing`)이나 화면 빌드에서 실패한 함께 배포는 클론부터 다시 해 고친 커밋을 받는다. 레포 모양이 바뀌어 함께 배포를 못 하게 되면 `analyzing`에서 실패한다 (조용히 백엔드만 올리지 않는다). `single`은 백엔드를 가려내지 못했고 올라갈 첫 앱이 정적 화면이면 `analyzing`에서 실패하고, 그 실패는 클론부터 다시 한다.

## 공개 갤러리 (`features/gallery`, M11)

설계는 [`superpowers/specs/2026-12-12-gallery-design.md`](./superpowers/specs/2026-12-12-gallery-design.md). 주인이 공개를 켠 배포를 누구나 보고 의견을 남기는 화면이다.

- **표**: `gallery_listings`(배포당 한 줄, `hidden_at`), `feedbacks`(의견·답글 한 단계), `feedback_reports`·`listing_reports`(신고자당 한 번), `gallery_blocks`(운영자가 막은 사용자). 목록 줄이 지워지면 의견·신고도 함께 지운다 (`Gallery_Crud.crud_listing_delete`).
- **공개 읽기 경로**: `GET /api/gallery`·`/api/gallery/{g_l_id}` 는 토큰 없이 열리고(`PUBLIC_PATHS`), 허용 목록 스키마(`Gallery_Card`·`Gallery_Detail`)로만 답한다. 카드 상태(running·stopped·unresponsive)와 주소는 읽을 때 배포의 상태·endpoint 로 정하고(`Deploy_Service.services_deploy_gallery_info`), 목록에 따로 저장하지 않는다. 공개 GET 상한은 `limiter.py`(클라이언트 키별, 메모리).
- **정리 두 가지**: (1) `Gallery_Service.services_gallery_forget_user` - 계정 삭제 때 그 사용자의 목록(하위 포함)·쓴 의견·신고·차단을 지운다. flush 만 하고 커밋은 `Auth_Service.services_auth_account_delete` 의 한 트랜잭션이 한다(배포·계정·알림 정리와 함께 되돌려진다). (2) `Gallery_Service.services_gallery_sweep` - 배포가 없거나 `deleting|deleted` 인 목록을 하위 행과 함께 지운다. `main.py` 의 `lifespan()` 이 서버를 켤 때 한 번 부르고(`main_gallery_sweep`, 실패해도 경고만 남기고 시작은 막지 않는다), 멈춤·실패 배포의 목록은 두어 카드에 멈춤 배지로 보인다.
- **의존 방향**: `gallery -> deploys` 는 services 만(`services_deploy_gallery_info`·`services_deploy_get_owned`), `gallery -> auth` 도 services 만(현재 사용자·차단 대상 확인). 반대로 `auth -> gallery` 는 **계정 삭제의 `services_gallery_forget_user` 한 곳뿐**이고 순환 임포트라 함수 안에서 지연 임포트한다. 배포 삭제 훅은 두지 않는다 - 죽은 목록은 읽을 때 걸러지고 서버 시작 때 치운다.

## 운영 감시와 자동 복구 (D1)

`main.py`의 `lifespan()`이 서버를 켤 때 `ensure_columns` -> `pipeline_recover` -> `Recovery_Service.services_recovery_resume`(끊긴 인시던트 정리) 순으로 한 번씩 await 하고, 그 뒤에 폴링 루프와 헬스 감시 루프를 띄운다. 끌 때는 두 루프를 cancel 한 다음 인시던트 태스크와 알림 태스크를 cancel 한다.

```
헬스 감시 루프 (60초) ─ 점검 ─ health_checks 저장 ─ 훅 ─▶ 인시던트 열기 (연속 실패 3번, DB 만 쓰고 바로 돌아옴)
                                                          │ 백그라운드 태스크 (INCIDENT_TASKS, 자기 세션)
                                                          ▼
                              원인 수집(describe + 최근 점검) → 규칙 표 설명 → incident_opened 알림
                                                          │
                          auto_recover 꺼짐 ─▶ needs_action + 알림     켜짐 ─▶ Recovery_Service (같은 태스크 안)
                                                                              재시작 → (안 되면) 되돌리기 → 검증
                                                                              resolved + incident_recovered / needs_action + 알림
```

- **감시 루프**: `Health_Service.services_health_monitor_loop`가 `HEALTH_INTERVAL_SECONDS`(60초)마다 `running`이면서 주소가 있는 배포를 점검한다. 동시 점검 수 제한, 점검마다 제한 시간, 한 배포의 오류가 다른 배포나 루프를 멈추지 않는다. 점검하는 사이 멈추거나 지워진 배포는 기록하지 않는다. 가끔 `HEALTH_RETENTION_DAYS`(7일)보다 오래된 기록을 지운다. 점검 대상 주소는 배포 자신의 `endpoint + health_check_path`뿐이다. `HEALTH_MONITOR_ENABLED=false`면 루프를 띄우지 않는다 — 그러면 예정 사용 시간 초과 알림(아래 "비용 확인")도 같이 멈춘다. 정상이 처음 확인되면 현재 릴리스의 `healthy_since`를 채운다 (되돌리기 대상이 되려면 필요).
- **인시던트 처리 태스크**: 훅은 모니터의 세션 안이라 DB 만 쓰고 끝낸다. AWS 조회·설명·알림·복구는 `Incident_Service.services_incident_spawn`이 띄운 태스크가 자기 세션으로 한다. 참조를 `INCIDENT_TASKS`에 쥐고 있고 서버를 끌 때 cancel 한다. 상태 전환은 조건부 UPDATE 라 모니터의 해제와 태스크의 마무리가 서로 덮어쓰지 않는다. 배포마다 하나의 끝나지 않은 인시던트(`open` `recovering` `needs_action`)만 둔다.
- **복구 한도**(코드가 AWS 호출 직전마다 다시 확인): 인시던트당 2회(재시작 1 + 되돌리기 1), 배포당 24시간 6회, 배포별 잠금, 조치 뒤 120초 기다린 다음 300초 안에 3번 연속 정상이어야 성공. 자세한 순서와 규칙은 [`api-spec.md`](./api-spec.md) "자동 복구". 복구 중 사용자가 배포를 바꾸면 기록을 덮어쓰지 않고 `needs_action`.
- **Express 배포 경보**: Express Mode 가 서비스마다 걸어 둔 오류율 경보(`RollbackAlarm`)가 켜져 있으면 AWS 가 새 배포를 bake 중에 취소한다(2026-12-06 실제 확인). 그래서 자동 복구는 이 배포의 헬스체크를 멈추고(`Health_Service.paused_d_ids`, 메모리), 경보가 꺼지길 기다렸다(최대 900초, 끝내 켜져 있으면 보내지 않고 `needs_action`) 갱신하고, 갱신 직전 시각 이후의 배포만 기다린 뒤 헬스체크를 다시 켜고 검증한다. AWS 가 그래도 취소하면 "취소됐고 이미지는 그대로"라고 적는다. 알려진 빈틈: 나쁜 버전이 5xx 를 내는 동안의 보통 재배포(고친 커밋)도 같은 경보에 걸릴 수 있다 - 파이프라인은 헬스체크를 멈추지 않는다.
- **루프 방지**: 되돌린 배포는 나쁜 커밋을 `deploys.bad_commit_sha`에 기억한다. 감시 폴링·웹훅이 같은 커밋을 보면 다시 배포하지 않고 표시만 한다.
- **알림**: `Notification_Service`가 앱 안 줄(항상) -> 메일 -> 푸시 순으로 보내고 채널마다 줄을 남긴다. 헬스 감시 경로의 복구 알림과 파이프라인·폴링·웹훅의 알림은 백그라운드 태스크(`NOTIFICATION_TASKS` 또는 `INCIDENT_TASKS`)로 띄워 느린 SMTP·Expo 가 흐름을 붙잡지 않게 한다. 인시던트 처리 태스크 안의 알림은 같은 태스크에서 보낸다 (제한 시간 있음). 채널 하나가 실패해도 다른 채널과 호출한 쪽은 멈추지 않는다.
- **서버 재시작**: `services_recovery_resume`이 `recovering` 인시던트는 `needs_action`(진행 중이던 조치는 `failed`)으로, 처리 중이던 `open`은 배포가 `running`이고 `auto_recover`가 켜져 있으면 처리를 다시 띄우고 아니면 `needs_action`으로 정리한다.
- **아직 없는 것**: 컨테이너 로그·ECS 이벤트 수집(AWS 호출 미검증), 운영 에이전트(`docs/app-web` D12, 읽기 도구 + 조치 도구 둘을 LLM이 고르는 루프), (로그인별 알림은 구현됨 - "로그인과 소유권"). 지금 원인 설명은 규칙 표뿐이다.
- **미검증**: 같은 이미지로 서비스를 갱신하면 새 배포가 생기는 것은 확인했지만(2026-12-06) 그 배포로 건강하지 않던 작업이 정상이 되는지, 경보가 꺼진 상태에서 이미지 갱신으로 되돌리기가 성공하는지(`docs/aws-notes.md` "운영 복구"), 실제 SMTP 서버와 Expo 푸시 서버로의 발송. 시험은 전부 가짜(점검기·갱신기·잠자기·메일·푸시)로 돌렸다.

## 월 사용량 요약 (`features/usage_reports`, 2026-12-06)

매월 지난달에 서비스가 떠 있던 시간과 추정 금액을 알림(앱 안 줄 -> 메일 -> 푸시)으로 보낸다. 설계는 [`superpowers/specs/2026-12-06-usage-report-design.md`](./superpowers/specs/2026-12-06-usage-report-design.md).

- **가동 구간 기록** (`features/deploys`가 가진다): 표 `deploy_run_periods`(`Deploy_Run_Period`: 배포를 지울 때 `crud_deploy_delete_forgettable`이 같이 지운다 - SQLite 는 외래키를 지키지 않아 DB 연쇄 삭제가 아니다, `u_id`, `started_at`, `ended_at`, `cpu`, `memory`). `Deploy_Crud.crud_deploy_update`의 훅이 `running_since`가 서는 순간 구간을 열고, 지는 순간 닫고, 서비스가 떠 있는 채로 사양(cpu·memory)이 바뀌면 닫고 새로 연다. 서버가 켜질 때 `lifespan()`이 `pipeline_recover()` 다음에 `services_deploy_run_periods_backfill`로 `running_since`가 있는데 열린 구간이 없는 배포(상태와 상관없이 - 실패했어도 서비스가 살아 있으면 포함)를 `running_since`부터 채운다. 합산(`services_deploy_run_periods_usage`)은 범위로 잘라 (배포, 주인, 사양)별 시간을 낸다.
- **월 루프** (`Usage_Report_Service.services_usage_report_loop`, `main.py`가 `health_task` 다음에 띄우고 끌 때 cancel): `USAGE_REPORT_INTERVAL_SECONDS`(기본 3600)마다 `send_due`를 돌린다. 지난달은 UTC 달 경계(지난달 1일 0시 ~ 이번 달 1일 0시)다. 사용자마다 줄(서비스·사양·시간·추정 금액)을 만든다. 매시간 도는 확인이라 값싼 조건(그 종류를 켰는지, 이달 요약이 이미 나갔는지)을 먼저 보고 둘 중 하나라도 걸리면 만들지 않으며, 보낼 사람이 있을 때만 가격 파일(`features/pricing`)을 한 번 읽어 금액을 낸다 - 가격 파일을 못 읽거나 프리셋이 아닌 사양이면 그 줄은 금액 없이 시간만 보인다. 한 사용자가 실패해도 다음으로 넘어간다. `USAGE_REPORT_ENABLED=false`면 루프를 띄우지 않는다.
- **발송**: 알림 종류 `usage_report`(**기본 꺼짐**, 사용자가 알림 설정에서 켠다). `Notification_Service.services_notification_send_report`가 마스킹한 제목·본문·푸시 줄로 `fan_out`을 부른다 (배포 번호 없음, 제목 `YYYY년 M월 사용량 요약`). 같은 달은 제목 + `u_id`로 중복을 막아 서버를 다시 켜도 한 번만 나간다. 누르면 배포 목록으로 간다.
- **한계**: 추정일 뿐 실제 청구액이 아니다 (온디맨드 가격 목록 기준, 트래픽·ALB LCU·전송·로그 요금 제외). 추정은 서비스마다 작업(task) 1개를 기준으로 한다 (증설한 만큼은 반영하지 않는다). 기록은 기능을 켠 날부터 쌓인다 - 켜는 시점에 `running_since`가 있던 배포(실패했지만 서비스가 살아 있는 것 포함)는 그 시각부터 채워 세지만, 기능 이전에 이미 멈춘 배포의 구간은 없다. 늦은 전달: 사용자가 그 종류를 달 중간에 켜거나 SMTP 가 달 중간에 생기면 지난달 요약이 다음 한 시간 확인 때 한 번 도착한다 (이미 나간 채널은 다시 보내지 않고 모자란 채널만). `scripts/cleanup.py`(강한 정리)는 DB 의 `running_since`와 열린 구간을 지우지 않아 다음 요약이 부풀 수 있다 (소유자 개발 계정만 해당). 달 경계는 UTC 라서 한국 시간 기준 달과 9시간 어긋난다. 인증을 켰을 때 주인 없는 구간(`u_id` 없음)은 보내지 않는다. 실제 SMTP·실제 달 경계는 확인하지 않았다 ([`milestones.md`](./milestones.md) "월 사용량 요약").

## 비용 확인 (`features/pricing`)

배포를 만들기 전에 "얼마가 드는가"를 보여 주고, 떠 있는 동안 예정한 시간을 넘기면 알린다. 화면은 웹 `ui/`에 있다 - `CostPanel`이 `/api/pricing/*`를 불러 그린다 (앱(Expo)에는 아직 없다). 계약은 [`api-spec.md`](./api-spec.md) "Pricing", 설계는 [`superpowers/specs/2026-11-16-cost-confirm-design.md`](./superpowers/specs/2026-11-16-cost-confirm-design.md).

```
AWS 공개 가격 파일 (AmazonECS, AWSELB; 인증 없음, 리전별 index.json)
        │  Pricing_Service.services_pricing_table  (httpx, 읽기 실패 시 낡은 캐시, 그것도 없으면 None)
        ▼
data/cache/pricing-<리전>.json   ← 단가 표 + 저장 시각, PRICING_CACHE_HOURS(24시간) 안이면 그대로 쓴다
        ※ 오프라인 보호: 갱신에 실패한 리전은 10분 동안 다시 가져오지 않고(낡은 캐시 또는 None), 같은 리전의 동시 호출은 잠금으로 한 번만 가져오며, 두 파일은 동시에 받는다 (연결 5초·읽기 10초·전체 20초, 파일당 5MB 상한). 캐시가 깨졌거나(NaN·음수·0·다른 리전) 정확히 24시간이 지났으면 없는 것으로 본다
        │
        ▼  services_pricing_estimate (순수 함수)
   Cost_Estimate ──▶ POST /api/pricing/estimate (표가 없으면 503)
        └──────────▶ advice 의 cost (분석 결과 캐시를 건드리지 않고 복사본에 매번 채운다, 표가 없으면 숫자 None)
        └──────────▶ MCP deploy 미리보기 (REST 로 부른다)
```

- **계산**: 시간당 = Fargate(vCPU 수 x vCPU 단가 + GB 수 x GB 단가) + ALB 고정 시간당. 기간별 금액은 1시간·1일(24)·1주(168)·한 달(730시간). 사양은 프리셋 4개(256/512, 512/1024, 1024/2048, 2048/4096)만 받는다. 사양을 안 정하면 서비스 생성이 실제로 보낼 사양으로 계산한다 — `.env`의 `ECS_CPU`/`ECS_MEMORY`가 둘 다 있고 프리셋 쌍이면 그 값(가정에 `.env` 설정이라고 적는다), 아니면 기본 사양 256/512 ("실제 배포에서 아직 확인하지 않은 값"이라고 밝힌다). 같은 판단을 두 곳이 따로 하지 않도록 `shared/specs.py`가 쌍 목록과 `.env` 검사를 맡는다. 증설을 고르지 않으면 작업 1개 기준이며, AWS 기본 오토스케일이 작업 수를 늘릴 수 있다는 사실(최대 수는 확인 전)을 가정에 적는다. 가정은 "서비스마다 ALB 가 하나씩 생긴다"(공유 여부 미확인이라 가장 비싼 경우).
- **들어 있지 않은 것**: ALB 사용량(LCU) 요금, 데이터 전송, CloudWatch Logs, ECR 저장. 응답의 `not_included`에 그대로 적는다. 금액은 온디맨드 USD 추정치이고 실제 청구서가 아니다.
- **ARM64**: 시간당 금액과 절감률을 비교용으로만 보여 준다. 이 마법사는 항상 `linux/amd64`로 빌드하므로(하드 규칙 9) ARM64 로 배포하지 않는다.
- **자동 증설 = 사용자가 고른 AWS 설정**: 만들 때 `min_tasks`·`max_tasks`·`scale_metric`·`scale_target`을 모두 정하면 Express 서비스를 **처음 만들 때만** `scalingTarget`으로 보낸다 (`cpu`·`memory`도 마찬가지, 이미 있는 서비스의 재배포·복구는 보내지 않는다). 늘고 주는 것은 AWS 가 하며 우리 시스템이 자동으로 조치하는 것이 아니다 (하드 규칙 3 의 자동 조치에 해당하지 않음). 최대 작업 수 상한 `MAX_TASKS_CAP`(기본 4)은 **사용자가 고른 증설 설정에만** 적용된다. 증설을 고르지 않으면 `scalingTarget`을 보내지 않아 AWS 기본 오토스케일이 동작하며, 그 기본 최대 작업 수는 미확인이라 이 상한이 막아 주지 못한다 (소유자 결정: 기본 `scalingTarget`을 대신 보내지 않는다).
- **예정 사용 시간 알림 (알림만)**: `deploys.running_since`가 `running`이 될 때 비어 있으면 채워지고(재배포는 이어서 센다), 멈춤·삭제·서비스 없는 실패에서 비워진다. 헬스 감시 루프(60초)가 점검 뒤 `Health_Service.services_health_plan_notify`를 불러, `planned_hours`가 있고 `running_since`로부터 그 시간이 지났고 `plan_notified_at`이 비어 있는 `running` 배포에 `plan_exceeded` 알림을 한 번 보내고 `plan_notified_at`을 채운다. **멈추거나 지우지는 않는다.** 예정 시간을 PATCH 로 바꾸면 알림이 다시 켜진다. 헬스 점검 쪽 실패와 서로 막지 않도록 따로 감싼다. 옛 설정 보정: `notification_settings.kinds_version`(NULL = 옛 설정)을 둔다. 처음 읽을 때 `kinds_version`이 비어 있으면, 저장된 목록이 예전 기본값(`plan_exceeded`만 빠진 여섯 가지)과 같을 때만 `plan_exceeded`를 더하고, 일부를 일부러 꺼 둔 목록은 그대로 둔 채 `kinds_version=2`로 올린다 (한 번만, 다시 건드리지 않는다). `kinds`를 PATCH 하면 `kinds_version=2`가 같이 저장되어, 이후 여섯 가지만 보내 `plan_exceeded`를 끈 선택은 다시 켜지지 않는다. 새 줄은 일곱 가지와 `kinds_version=2`로 시작한다. 열이 생기기 전부터 떠 있던 배포는 `running_since`가 비어 있어 알림 대상이 아니다.
- **미검증**: 프리셋 4개를 Express 가 모두 받는지, 사양을 안 정했을 때의 실제 기본 크기, `scalingTarget` 허용 범위, 기본 오토스케일의 최대 작업 수, ALB 가 서비스마다 하나인지 (`docs/aws-notes.md`). 시험은 전부 가짜 가격 파일·가짜 Express 로 돌렸다.
- **설계만 있고 만들지 않은 것**: 시간대 스케줄 자동 절전, 유휴 휴면, Kubernetes (스펙 7절).

## 웹 운영 화면 (계획 E)

인시던트·알림·배포 설정 화면은 서버를 바꾸지 않고 기존 API(`docs/api-spec.md`)만 부른다. 화면 모양은 [`ui-spec.md`](./ui-spec.md) "4. 운영 화면". 여기서는 코드가 어디에 놓이는지만 적는다.

```
features/incidents/ui/       api.js(getOne 만) · constants.js · health.js · timeline.js
                             IncidentDetailPage · IncidentCard · IncidentBadge · IncidentExplain · IncidentTimeline · HealthBar · ProblemBanner
features/notifications/ui/   api.js · constants.js · logic.js · useUnreadCount.js
                             NotificationsPage · NotificationSettingsPage · NotificationItem · BellLink
features/deploys/ui/         (기존) + DeploySettingsPage · HealthDot · StopDialog, api.js 에 patchSettings · getHealthHistory
shared/ui/                   time.js · polling.js · usePolling.js · SettingSwitch.jsx (api.js 의 request 가 error.status 를 단다)
tests/web/                   node:test 로직 테스트 (npm run test:web)
```

- **기능 사이**: `deploys/ui` 와 `incidents/ui` 는 서로의 컴포넌트를 가져다 쓴다(`DeployDetailPage` → `IncidentCard`, `IncidentDetailPage` → `StopDialog`·`deployApi`). 모듈 순환은 없고, 앞서 `ExplainCard`·`EnvVarsCard` 를 `DeployDetailPage` 가 가져다 쓴 것과 같은 방식이다. 읽지 않은 수(`useUnreadCount`)는 `usePolling` 위에서 30초 기준으로 돌고, 실패가 이어지면 5분 상한까지 늘린다(`backoffDelay(30000, n, 300000)`). 주소의 id 검사는 `shared/ui/isValidId.js`, 없는 항목 안내는 `shared/ui/NotFoundNotice.jsx` 가 맡는다.
- **한 기능 안의 방향**: 화면(`*Page.jsx`) → 컴포넌트(`*.jsx`) → 순수 로직·상수(`constants.js` `health.js` `timeline.js` `logic.js`) → `api.js` → `shared/ui/api.js`의 `request`. 순수 로직은 React·`fetch`를 가져오지 않아 Node 에서 그대로 시험된다. 상태·종류 글자는 기능마다 `constants.js` 한 곳에만 둔다.
- **기능 사이의 UI 가져오기** (`ui/ → 다른 기능의 ui`, 위 의존 방향에서 허용): 인시던트 상세(`features/incidents/ui`)는 `features/deploys/ui`의 `StopDialog`와 `deployApi`(다시 배포·멈춤·헬스 이력)를 쓰고, 목록·상세의 배너·카드·점은 반대로 `incidents/ui`의 `ProblemBanner`·`IncidentCard`를 가져온다. 서버 쪽 `services` 규칙과 달리 화면은 컴포넌트와 `api.js`를 직접 가져온다. 인시던트 화면이 쓰는 `incidentApi`에는 `getOne`뿐이다 (인시던트는 서버가 만들고 닫는다).
- **폴링**: 인시던트 상세(5초, 끝나면 멈춤)와 상단 바 읽지 않은 수(30초)는 `usePolling`, 간격 계산은 `polling.js`의 `backoffDelay`. `usePolling`의 규칙: 번호(`seq`)로 늦게 온 응답을 버리고 `clearTimeout`으로 정리, 숨겨진 탭에서는 멈춤, 실패하면 간격을 두 배씩 늘려 최대 30초, 인시던트 상세는 404 를 다시 부르지 않는다. 배포 목록·상세는 기존 `setTimeout` 루프라서 이 규칙이 적용되지 않는다: `alive` 표시와 `clearTimeout`만 쓰고 간격은 고정이다(목록 3초/15초, 읽기 실패 뒤 10초. 상세 진행 중 1.5초, `running` 15초이고 실패해도 `running`이면 15초 뒤 재시도, 읽기가 404 면 멈추고 없는 배포 안내). 숨겨진 탭 멈춤도 없다. 알림·설정 화면은 폴링하지 않는다.
- **자동 조치 없음**: 웹은 서버가 한 재시작·되돌리기를 읽기 전용 기록으로 보여 줄 뿐이고, 모든 변경은 사용자가 누른 버튼(멈춤은 확인 대화상자 뒤)이다 (규칙 3).
- **시험**: `tests/web/*.test.js`를 `npm run test:web`(`node --test "tests/web/*.test.js"`, Node 22)으로 돌린다. 시간·헬스 칸·타임라인·알림 로직·`backoffDelay`·`api.js`(가짜 `fetch`)가 대상이다. 화면 파일은 Vite 별칭(`@shared` `@features`)을 쓰므로 별칭을 쓰는 모듈을 가져오는 테스트는 먼저 `tests/web/useAlias.mjs`를 불러 `aliasHooks.mjs` 별칭 훅을 등록한다 (순수 로직 파일은 상대 경로라서 필요 없다). 화면 컴포넌트와 브라우저 동작은 자동 테스트가 없다.

## 자동화 원칙 (기획서 03장)

자동으로 하는 것은 **되돌리기**(재배포 실패)와 **운영 복구**(2026-11-09 사용자 결정: 실행 중인 서비스의 재시작, 이전 정상 버전으로 되돌리기) 두 가지뿐. 만들고, 사양을 바꾸고, 키우고, 지우는 것은 전부 사용자에게 묻는다. 운영 복구는 배포별 `auto_recover`가 켜져 있을 때만 하고, 모든 시도를 기록하며 원인과 고칠 곳을 알린다. 설계: [`app-web/`](./app-web/README.md).

| 상황 | 자동으로 | 사용자에게 |
|------|----------|-----------|
| 실행 중 서비스 이상 (연속 헬스 실패) | 재시작 → 안 되면 이전 정상 버전으로 되돌리기 (`auto_recover` 켜진 배포만, 백엔드 구현 완료 - 실제 AWS 미검증) | 원인·고칠 곳 알림(메일·푸시). 못 고치면 [다시 배포] [멈춤] [그대로 두기] |
| 빌드 실패 | Dockerfile 자가수정 (우리가 만든 파일만) | — |
| 배포 실패 | 멈춘다 | 해설 + [다시 배포] [리소스 정리] [그대로 두기] |
| 재배포 실패 | Express Mode의 카나리·알람 롤백에 맡긴다 *(M1에서 동작 확인 필요)* | 해설 |
| 예정 사용 시간 초과 | 알림만 (멈추거나 지우지 않는다) | 멈추거나 삭제하세요 / 예정 시간 늘리기 |
| 리소스 삭제 | 하지 않는다 | 확인 대화상자 |

## 데이터베이스

기본은 SQLite 파일(`data/wizard.db`). 1인 도구라 서버 DB가 필요 없고, 어디서 멈춰도 돌아가는 상태를 유지하기 쉽다. `DB_URL`만 바꾸면 MySQL로 옮길 수 있다.

- (로그인) `users`(`u_id`, 암호화 열 + 블라인드 인덱스) · `refresh_tokens`(`r_t_id`, 해시만) · `api_tokens`(`a_t_id`, 개인 토큰 해시) — 위 "로그인과 소유권". 최상위 표에는 `u_id`(nullable)가 붙었다. `aws_accounts.role_arn`·`aws_account_id`, `github_installations.account_login`, `push_devices.expo_token` 은 암호화 열이다
- `deploys` — 배포 하나. 레포·브랜치·커밋, 판별 결과, 상태, Dockerfile, AWS 리소스 식별자, 주소, 에러와 해설, (M6) 연결된 `aws_account_id`/`github_installation_id`, `auto_redeploy`, `watch_*`
- (M7) `deploy_databases` — 배포 하나당 DB 하나 (`d_db_id`, `d_id` FK 유일, SQLite 라 CASCADE 가 안 듣는다 - 배포·계정 삭제 때 코드가 직접 지운다). 식별자·엔진(`postgres`)·`env_style`(`url|parts`)·`env_names`·`state`·`delete_policy`·SG/서브넷 그룹/비밀 ARN·엔드포인트·`snapshot_id`·`need_json`. 비밀번호 값은 어디에도 저장하지 않는다(Secrets Manager 비밀에만). `deploys`에는 `db_mode`(`create|none|NULL`=아직 안 물음)·`db_delete_policy`·`live_snapshot`(재배포 중 DB 질문을 취소했을 때 되돌릴 서비스의 실제 값, JSON)이 더해졌다
- `deploy_logs` — 배포 로그 한 줄 (`d_id` FK, `ondelete=CASCADE`)
- `deploy_issues` — 실패 이력 한 건 (`d_id` FK, `ondelete=CASCADE`) - 다시 배포해도 지워지지 않는다
- `deploy_env_vars` — 배포별 환경변수 한 건 (`d_e_id` PK, `d_id` FK `ondelete=CASCADE`, `(d_id, name)` 유일). 이름·종류·필수 여부·찾은 위치·상태(`detected` `set` `skipped`)를 두고, 값은 일반 설정(`config`)만 `plain_value`에 둔다. 시크릿 종류 값은 저장하지 않는다 (`secret_ref` 열은 보안 저장소 검증 전까지 비어 있다). API는 값을 돌려주지 않는다 (`has_value`만)
- `aws_accounts` (M6) — 연결된 AWS 계정. `role_arn`, 암호화된 `external_id_encrypted`, 검증 상태
- `github_installations` (M6) — 연결된 GitHub App 설치. 토큰은 저장하지 않는다 (매번 새로 발급)
- (D1) `deploys`에 열 넷이 더해졌다: `auto_recover`(기본 켜짐), `health_state`, `last_health_at`, `bad_commit_sha`
- (비용 확인) `deploys`에 열 아홉이 더해졌다 (모두 nullable): `cpu`, `memory`, `min_tasks`, `max_tasks`, `scale_metric`, `scale_target`, `planned_hours`, `running_since`, `plan_notified_at`
- (M8) `deploys`에 열 넷이 더해졌다 (모두 nullable): `app_mode`, `front_dir`, `back_port`, `back_health_path` — 위 "화면 + 백엔드 함께 배포"
- (D1) `health_checks` — 점검 한 건 (`h_c_id`, `d_id` FK CASCADE). 7일 지나면 지운다
- (D1) `incidents` — 인시던트 (`i_id`, `d_id`). `kind`·`status`·`summary`·`explain`(JSON)·`evidence`
- (D1) `recovery_actions` — 자동 조치 한 건 (`r_a_id`, `i_id` FK, `action` `restart|rollback`, `result` `running|ok|failed`)
- (D1) `deploy_releases` — running 에 닿을 때마다 한 줄 (`d_r_id`, `d_id`, `commit_sha`, `image_uri`, `state` `current|previous|old|failed`, `healthy_since`)
- (D1) `notifications`(`n_id`) · `push_devices`(`p_d_id`) · `notification_settings` — 알림 줄, 푸시 기기, 설정. `u_id`는 로그인을 켠 모드에서 주인, 끈 모드·옛 기록은 null (`notification_settings`는 사용자마다 한 줄, 옛 한 줄은 `id=1`)

테이블은 시작할 때 `create_all`로 만든다 — SQLite `create_all`은 없는 테이블만 만들고, 있는 테이블에 컬럼을 추가하지 않는다. (D1) 그래서 `lifespan()`이 `create_all` 뒤에 `shared/database.py`의 `ensure_columns`를 부른다: `ENSURE_COLUMNS`에 적힌 열(`deploys`의 D1·비용 확인·로그인·M7·M8 열과 다른 표의 몇 열)이 실제 표에 없으면 `ALTER TABLE ... ADD COLUMN`으로 더한다 (여러 번 불러도 안전, NOT NULL 열은 기본값이 있어야 한다). 새 열을 늘릴 때는 모델과 `ENSURE_COLUMNS`를 같이 고친다. 열을 지우거나 바꾸는 일은 여전히 못 한다 — 그런 일이 잦아지면 alembic을 붙인다. 시험에서는 옛 모양의 표로 보정이 되는 것을 확인했지만, 실제 `data/wizard.db`에서의 첫 실행은 아직 해 보지 않았다.

### 키와 백업 (로그인 계획 Task 8)

- 키는 `.env`에 따로 둔다: `SECRET_KEY`(Fernet, 암호화 열·`external_id_encrypted`) + `SECRET_KEYS_OLD`(회전 중 옛 키, 쉼표), `BLIND_INDEX_KEY`(HMAC 블라인드 인덱스 - `email_bidx`·`expo_token_bidx` 등), `AUTH_JWT_KEY`(액세스 JWT). 앞의 둘은 서버가 늘 요구한다. 잃으면 암호화된 값은 되살릴 수 없다 — `.env`는 DB 백업과 함께, 저장소 밖에 보관한다.
- 암호화 열은 `Encrypted_Text`(`shared/crypto_types.py`)로 저장 계층에서만 암호화·복호화한다. 평문이 남은 옛 DB 는 읽을 때 이전 안내 오류를 내고, `lifespan()`이 `bootstrap_schema` 바로 뒤에 `shared/migrate.py`의 `migrate_check_startup`으로 평문 수를 세어 하나라도 있으면 서버 시작을 멈춘다 (새 DB·빈 표는 통과).
- 옛 DB 이전은 `scripts/migrate_login.py`만 한다 (`shared/migrate.py`의 동기 함수 - raw SQL, 값 원문을 돌려주지 않고 개수만): `backup`(sqlite3 백업 API → `data/backups/wizard-YYYYmmdd-HHMMSS.db`, `integrity_check` 확인) → `status` → `encrypt --yes`(열·인덱스 보정, `push_devices.expo_token_bidx` 채우기와 같은 토큰 중복 정리 - 주인 있는 줄 → 최근 줄을 남기고 못 읽는 줄은 건드리지 않는다, 평문만 암호화, 끝나면 `secure_delete`+`VACUUM`으로 옛 원문이 파일에 남지 않게) → 로그인 → `assign-owner --email --yes`(`u_id IS NULL`인 행만, `notification_settings`처럼 `u_id`가 유일한 표는 한 줄만; 연결 블록과 계정·설치의 주인이 다르면 보고만). 쓰는 명령은 모두 기본이 보기만이고 `--yes`일 때 검사한 백업을 먼저 만든다. 되돌려지는 것은 값 변경(DML)뿐이다 - 열·인덱스 더하기(`create_all`·`ADD COLUMN`·`CREATE INDEX`)는 바로 반영되고 여러 번 해도 안전하다. `encrypt --yes`는 지금 키로 못 읽는 값(키가 다르다)이 있으면 쓰지 않고 거절하고, 저장 뒤 `VACUUM`이 실패해도 변경은 되돌려지지 않으며 같은 명령을 다시 실행하면 정리만 다시 한다. 서버 시작 검사(`migrate_check_startup`)는 못 읽는 값이 있으면 멈추지 않고 경고만 남긴다. `rotate-keys`는 되돌리는 명령이 없다(`restore --from`). `restore`·`encrypt --yes`·`rotate-keys --yes`는 IPv4 `127.0.0.1:8081`에 서버가 떠 있으면 거절한다 (다른 포트의 서버·`deploy_cli.py`·`session_end.py` 는 검사하지 못하니 직접 멈춘다).
- `session_end.py`·`cleanup.py`는 이전 전 DB 에서 연결 계정을 읽지 못하면 죽지 않고 개발 계정 몫은 처리한 뒤, 끝에 이전 안내를 내고 2 로 끝난다.

## 보안 메모

- 레포 주소는 `https://github.com/소유자/레포`만 받고, git 인자는 리스트 + `--`로 넘긴다.
- **빌드는 남의 코드를 실행하는 일이다.** 기본(`BUILDER=local`)은 서버(또는 내 컴퓨터)의 Docker에서 돌린다. Docker 작업은 `features/builds/builder.py` 를 거치며 분리 설계는 [`build-isolation.md`](./build-isolation.md). `BUILDER=remote` 는 빌드 전용 인스턴스로 옮기는 코드로, **실제 AWS 로는 아직 안 돌렸다** (아래 "원격 빌더 흐름"). 클론은 `core.symlinks=false` 라 레포가 서버 파일을 가리키는 링크를 만들지 못한다. 남이 쓰게 하기 전에 원격 빌더를 실제로 확인해야 한다.
- 인증은 `AUTH_ENABLED`(기본 `false`)에 따른다. 꺼져 있으면 지금처럼 인증이 없고 로컬 전용이다 — 외부에 열지 않는다. 켜려면 위 "로그인과 소유권"의 순서와 소유자 결정 두 가지가 먼저다.
- AWS 키는 받지도 저장하지도 않는다. 프로파일 이름만 `.env`에 둔다. (M6) 연결된 계정도 마찬가지 — 장기 키 대신 `role_arn`+`external_id`로 그때그때 `sts:AssumeRole` 임시 자격증명을 받는다.
- (M6) `external_id`처럼 연결별로 다른 비밀값은 `shared/secrets.py`(Fernet, `SECRET_KEY`)로 암호화해 저장한다. GitHub App 개인키·웹훅 시크릿처럼 앱 전체에 하나뿐인 값은 `.env`에 그대로 둔다(`ANTHROPIC_API_KEY`와 같은 성격). GitHub 설치 액세스 토큰은 아예 저장하지 않는다 — 클론할 때마다 새로 발급.
- (M6, CloudFormation 템플릿) `features/accounts/cloudformation/deploy_wizard_role.yaml`은 **미검증**이다 — 실제 두 번째 AWS 계정으로 테스트하기 전까지 신뢰하지 않는다 (`docs/aws-notes.md`).
- (M6) 웹훅은 `X-Hub-Signature-256`(HMAC-SHA256) 검증이 필수다 — `GITHUB_WEBHOOK_SECRET`이 없거나 서명이 안 맞으면 무조건 401. 검증 없이 열면 누구나 가짜 푸시로 배포를 일으킬 수 있다.
