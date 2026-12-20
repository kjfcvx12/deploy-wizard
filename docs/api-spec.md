# API 스펙

Base URL: `http://localhost:8081` · 전부 JSON · 인증은 `AUTH_ENABLED`에 따른다(기본 `false` = 지금처럼 인증 없음, 로컬 전용. 아래 "인증 공통") · 대화형 문서 `/docs`

에러는 FastAPI 기본 형태다. `detail`은 한국어이며 화면에 그대로 보여 준다.

```json
{ "detail": "해당 id의 배포가 없습니다" }
```

## 인증 공통 (로그인 계획 Task 4)

- **`AUTH_ENABLED=false` (기본)**: 지금처럼 토큰 없이 모든 API 가 동작한다(소유권 필터 없음). 웹·앱·MCP stdio 서버가 로그인 화면 전까지 그대로 쓴다. 보내온 `Authorization` 헤더는 무시한다 — 단 `/api/me`·`/api/auth/tokens*`는 꺼진 모드에서도 로그인 사용자가 있어야 한다.
- **`AUTH_ENABLED=true`**: 아래 공개 경로를 뺀 모든 `/api/*`에 `Authorization: Bearer <토큰>`이 필요하다. 토큰은 액세스 JWT(`POST /api/auth/google`·`/refresh`가 준 것) 또는 개인 토큰(`dwp_…`, MCP 용). 사용자가 없거나 `active`가 아니면 401. 개인 토큰은 사용자의 이메일이 `AUTH_ALLOWED_EMAILS`에 아직 있어야 한다.
- `SECRET_KEY`·`BLIND_INDEX_KEY`는 **어느 모드에서나** `.env`에 있어야 한다(암호화 열·블라인드 인덱스를 늘 쓴다). 없으면 서버가 시작하지 않는다(`서버를 시작하려면 .env 에 … 가 필요합니다` + 생성 명령). 켤 때는 `AUTH_JWT_KEY`도 있어야 한다(`로그인을 켜려면 .env 에 AUTH_JWT_KEY 가 필요합니다`).
- **공개 경로** (`features/auth/services.py`의 `PUBLIC_PATHS`): `/api/health`, `/api/watches/webhook`(서명 검증), `/api/accounts/github/start`(서명된 5분 티켓)·`/api/accounts/github/callback`·`/api/accounts/github/oauth-callback`(서명된 `state` + nonce 쿠키로 보호, 아래 Accounts), `/api/accounts/aws/template`(사용자 정보 없는 정적 파일), `/api/auth/google`, `/api/auth/refresh`, `/api/auth/logout`, `/api/auth/config`(로그인 설정, 비밀 없음), `/api/gallery`·`/api/gallery/{g_l_id}`·`/api/gallery/{g_l_id}/screenshot`(갤러리 공개 읽기, 아래 Gallery). 그 밖의 경로는 `tests/test_auth_current_user.py`가 모든 라우트를 훑어 인증 의존성이 걸려 있는지 확인한다 — 새 라우트도 빠지면 시험이 실패한다.
- 401 응답에는 언제나 `WWW-Authenticate: Bearer` 헤더가 붙고 `detail`은 `로그인이 필요합니다`. 남의 자원은 403 이 아니라 **404**(존재를 숨긴다).

### 소유권 (로그인 계획 Task 5)

- 최상위 표(`deploys`·`aws_accounts`·`github_installations`·`connections`·`notifications`·`push_devices`·`notification_settings`)에 주인 `u_id`가 있다 (알림 쪽은 Task 7, 아래 Notifications). 자식 표(로그·이슈·릴리스·환경변수·헬스·인시던트·복구 시도)는 부모 배포를 따라간다.
- `AUTH_ENABLED=true`: 목록은 내 것만, `d_id`·`i_id`를 받는 경로는 남의 것이면 없는 것과 같이 **404**. 배포 만들기·분석·브랜치 조회 본문의 `aws_account_id`·`github_installation_id`도 내 것이어야 한다 (남의 것·없는 것 404, 그 자격증명은 쓰이지 않는다). 새 배포의 주인은 만든 사용자.
- `AUTH_ENABLED=false`: 주인을 보지 않는다 (주인 없는 옛 기록도 전부 보인다). 단 본문의 `aws_account_id`·`github_installation_id`는 있는 것이어야 한다 — 없는 id 는 배포 만들기(`POST /api/deploys`)·분석(advice)·브랜치 조회(remote) 모두 404.
- 서버 안 백그라운드(파이프라인·헬스 점검·감시·자동 복구)는 주인과 상관없이 모든 배포를 다룬다.
- 계정 라우터(`/api/accounts/*`, 로그인 계획 Task 6): `AUTH_ENABLED=true`면 AWS 계정·GitHub 설치·연결 블록 목록은 내 것만, `a_id`·`g_id`·`c_id`를 받는 경로는 남의 것이면 **404** — AWS(AssumeRole·S3·IAM)·GitHub 호출 전에 막는다. 블록에 잇는 계정·설치(`PATCH /connections/{c_id}` 본문)도 내 것이어야 한다. 새로 만든 계정·블록·설치의 주인은 만든 사용자. 공개로 남는 것은 `/aws/template`(정적 파일)과 `/github/callback`·`/github/oauth-callback`(서명된 `state`).
- 연결 정보 암호화: `aws_accounts.role_arn`·`aws_accounts.aws_account_id`·`github_installations.account_login`은 DB 에 Fernet 암호문으로 저장된다(`Encrypted_Text`). API 응답은 지금처럼 주인에게만 평문으로 보인다(필드 변화 없음). `installation_id`는 평문(웹훅·콜백이 이 값으로 찾는다). 이전 전 평문이 남은 DB 를 읽으면 `암호화 전 값이 DB 에 남아 있습니다. 서버를 끄고 python scripts/migrate_login.py backup → encrypt --yes 를 실행하세요` 오류가 난다(값을 섞어 읽지 않는다).

### 개인 토큰 (PAT, MCP 용)

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| POST | `/api/auth/tokens` | 본문 `Api_Token_Create`. 원문 `token`은 이 응답에만 나간다. 로그인(액세스 토큰)으로만 — 개인 토큰으로 부르면 403 | 201 `Api_Token_Issued` |
| GET | `/api/auth/tokens` | 내 토큰 중 폐기 전 것 (만료된 것 포함), 최근 것부터. 원문 없이 끝 4자리만 | 200 `list[Api_Token_Read]` |
| DELETE | `/api/auth/tokens/{a_t_id}` | 폐기. 남의 것·없는 것·이미 폐기한 것은 404 | 200 `{"message": "개인 토큰을 폐기했습니다"}` |

- `Api_Token_Create`: `{ "name": "mcp", "expires_in_days": 30 }` — `name` 앞뒤 공백 제거 후 1~50자(밖이면 422), `expires_in_days`는 생략하면 `AUTH_PAT_DEFAULT_DAYS`(30), 1 미만 422, `AUTH_PAT_MAX_DAYS`(90) 초과 400 `개인 토큰 기간은 최대 90일입니다`.
- `Api_Token_Read`: `{ "a_t_id": 1, "name": "mcp", "last4": "AbCd", "expires_at": "…", "last_used_at": null, "created_at": "…" }` · `Api_Token_Issued` = `Api_Token_Read` + `"token": "dwp_…"`.
- 서버는 SHA-256 해시와 끝 4자리만 저장한다. `last_used_at`은 1분에 한 번까지만 갱신한다. 폐기·만료된 토큰은 401.
- 웹 로그인 화면 전에 MCP 토큰 받기: `python scripts/auth_token.py create --email <주소> --name mcp [--days 30]` (표준 출력에 원문 한 번) · `list --email <주소>` · `revoke --id <a_t_id>`. DB 는 `DB_URL`. 사용자는 먼저 Google 로그인으로 만들어져 있어야 한다. MCP 서버는 `.env`(또는 MCP 등록의 `-e WIZARD_API_TOKEN=…`)의 `WIZARD_API_TOKEN`에 이 토큰을 두면 Bearer 로 보낸다. 로그인이 켜진 서버가 401 을 내면 MCP 는 `배포 마법사 로그인 토큰이 없거나 만료되었습니다. python scripts/auth_token.py create --email <주소> --name mcp 로 만들어 WIZARD_API_TOKEN 에 넣으세요` 로 안내한다 (토큰 원문은 싣지 않는다). 로그인이 꺼진 서버는 토큰이 없어도 그대로 동작한다.

## Auth (로그인 - 백엔드, 실제 Google 로그인 미확인)

Google `id_token`으로 로그인해 액세스 토큰(JWT, 900초)과 리프레시 토큰(`dwr_…`, 30일, 회전)을 받는다. 로그인은 `AUTH_ALLOWED_EMAILS`(쉼표)에 있는 이메일만 된다. 다른 라우터의 인증은 위 "인증 공통"을 따른다.

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/auth/config` | 공개(인증·DB 없음, 켠 모드에서도 `Authorization` 불필요). 클라이언트가 로그인이 필요한지·가능한지 알아보는 값. 비밀(`AUTH_JWT_KEY`·`SECRET_KEY`·`BLIND_INDEX_KEY`·허용 이메일)은 싣지 않는다 | 200 `Auth_Config_Read` |
| POST | `/api/auth/google` | 본문 `{id_token, platform}`. Google 서명·`aud`(그 플랫폼의 클라이언트 ID)·`iss`·`exp`·`email_verified` 검증 → 사용자를 찾거나(`google_sub`) 만들고 새 계열로 토큰 발급. 있는 사용자는 이메일·이름·사진을 갱신 | 200 `Auth_Token` |
| POST | `/api/auth/refresh` | 본문 `{refresh_token}`(앱) 또는 쿠키 `dw_refresh`(웹, 본문 생략·`null`). 쓴 토큰은 폐기하고 같은 계열의 새 토큰 발급. **이미 폐기된 토큰이 다시 오면 그 계열 전체를 폐기하고 401.** 같은 토큰으로 동시에 두 번 오면 하나만 200 | 200 `Auth_Token` |
| POST | `/api/auth/logout` | 그 토큰의 계열 폐기 + 쿠키 삭제. 토큰이 없거나 몰라도 200 | 200 `{"message": "로그아웃했습니다"}` |
| GET | `/api/me` | 헤더 `Authorization: Bearer <액세스 토큰 또는 개인 토큰>` 필수 (`AUTH_ENABLED`와 무관) | 200 `User_Read` |
| DELETE | `/api/me` | 계정 삭제 (A-04) - 본문 `{"confirm": true}` 필수. 로그인(액세스 토큰)으로만, 개인 토큰은 403. 아래 "DELETE /api/me" | 200 `Auth_Delete_Read` |

- `platform`: `web` | `android`. 그 밖(`ios` 포함)은 422. 플랫폼마다 받는 `aud`가 다르다 — `web`은 `GOOGLE_CLIENT_ID_WEB`만, `android`는 `GOOGLE_CLIENT_ID_ANDROID`와 `GOOGLE_CLIENT_ID_WEB`(설정된 것만) 둘 다 받는다. Google 문서에 따르면 안드로이드 네이티브 로그인은 `id_token`의 `aud`를 서버(웹) 클라이언트 ID 로 발급하고 안드로이드 클라이언트 ID 는 `azp`에 싣는다 (이 값은 실제 로그인 때 구글 문서로 한 번 더 확인 필요). `azp`는 보지 않는다 — `aud`·서명·발급자·만료·`email_verified`로 충분하다. 받을 ID 가 하나도 설정되지 않았으면 503. 웹 로그인은 안드로이드 ID 를 `aud`로 받지 않는다(401). iOS 는 `features/auth/scheme.py`의 `LOGIN_PLATFORMS`에 한 줄 + `GOOGLE_CLIENT_ID_IOS` 설정 + 푸시 기기용 `SUPPORTED_PUSH_PLATFORMS`(`features/notifications/scheme.py`)로 더한다.
- **웹 (`platform="web"` 또는 쿠키로 온 refresh)**: 리프레시는 본문에 싣지 않고(`refresh_token: null`) `Set-Cookie: dw_refresh=…; HttpOnly; SameSite=strict; Path=/api/auth; Max-Age=2592000`(`AUTH_COOKIE_SECURE=true`이면 `Secure`). **앱**: 본문 `refresh_token`에 싣고, 앱이 안전한 저장소에 둔다.
- **쿠키로 온 refresh·logout 과 `platform="web"` 로그인은 `Origin` 헤더가 `CORS_ORIGINS`에 있어야 한다.** 없거나 밖이면 403 (Google 검증도 토큰 사용도 하지 않는다). `android` 로그인은 `Origin`을 보지 않는다. 본문에 `refresh_token`이 있으면 쿠키보다 본문을 쓰고(이때는 `Origin` 확인이 없고 쿠키 토큰도 회전하지 않는다), 응답도 본문으로 준다.
- 같은 Google 계정의 첫 로그인이 동시에 오면 한쪽은 유일 키에 막히지만, 되돌린 뒤 다시 읽어 있는 사용자로 이어 가므로 둘 다 200 이다. `AUTH_JWT_KEY`가 없으면 로그인·refresh 는 커밋 전에 503 으로 끝나 사용자·토큰 회전이 남지 않는다 (옛 리프레시 토큰이 그대로 살아 있다).
- 서버는 리프레시 토큰을 SHA-256 해시로만 저장한다. 원문은 발급 응답에 한 번만 나간다. 사용자 이메일·이름·사진·`google_sub`는 DB 에 암호화해 둔다.

### DELETE `/api/me` (계정 삭제)

본문 `{"confirm": true}` 만 받는다 (`true` 가 아닌 값·본문 없음·깨진 JSON 은 모두 400). **DB 기록만 지운다. AWS·GitHub 는 한 번도 부르지 않는다** (Hard rule 3) — CloudFormation 스택·IAM 역할·GitHub 앱 설치는 사용자가 직접 지운다.

- **막는 경우 (409)**: 살아 있는 배포가 하나라도 있으면 아무것도 지우지 않는다. 살아 있는 배포 = 상태가 `queued`·`cloning`·`analyzing`·`generating`·`building`·`pushing`·`provisioning_db`·`deploying`·`needs_input`·`running`·`deleting`, 또는 `failed` 인데 `service_arn` 이 남은 것 (MCP 의 "살아 있는" 정의와 같다). `detail` 문자열 끝에 `#<d_id> <서비스 이름>`이 쉼표로 나열된다 (서비스 이름이 없으면 레포 주소). 먼저 멈추거나(`POST /api/deploys/{d_id}/stop`) 삭제(`DELETE /api/deploys/{d_id}`)한 뒤 다시 부른다.
- **지우는 것 (한 트랜잭션, 하나라도 실패하면 전부 되돌림)**: 남은 배포 기록(`stopped`·`deleted`·서비스 없는 `failed`)과 딸린 로그·이슈·릴리스·환경변수·헬스체크·인시던트·복구 기록, 연결 블록·AWS 계정·GitHub 설치 기록, 알림·푸시 기기·알림 설정. 지울 배포는 id 목록이 아니라 지우는 순간의 조건(내 것이고 살아 있지 않음)으로 고르고, 맨 처음에 쓰기 잠금을 잡은 뒤 살아 있는 배포를 확인하므로(그 사이 "다시 켜기" 같은 쓰기가 끼어들 수 없다) 확인 뒤에 살아난 배포는 지워지지 않는다. 삭제 뒤에도 살아 있는 배포가 보이면 409 로 전부 되돌린다.
- **참조 정리**: 지우는 AWS 계정·GitHub 설치를 가리키던 다른 기록은 주인이 누구든(주인 없는 옛 배포, 다른 사용자의 배포·블록 포함) 그 참조만 `null` 로 떼고 남긴다. id 가 다시 쓰여도 남의 자격증명에 닿지 않게 하려는 것이다.
- **남는 ECR 저장소**: `stopped`·서비스 없는 `failed` 배포가 남긴 ECR 저장소(`repository_name`, 없으면 `image_uri` 의 저장소 부분)는 지우지 않는다(자동 삭제 금지). 기록이 사라지면 목록을 잃으므로 지우기 전에 모아 응답 `leftover_ecr_repositories`(중복 없이 정렬)로 돌려준다. 이미 `deleted` 인 배포의 저장소는 뺀다. 이 목록이 비어 있지 않으면 `message` 에 안내가 붙는다. (저장소가 남은 멈춘 배포가 있을 때 막는 쪽으로 바꿀지는 소유자 결정 사항 - 지금은 막지 않는다.)
- **남는 DB 자원 (M7)**: 배포 DB 기록(`deploy_databases`)이 남긴 DB·스냅샷·비밀도 자동으로 지우지 않고 막지도 않는다. 기록이 사라지기 전에 모아 응답 `leftover_database_resources`(배포 번호순)로 돌려준다. 한 줄 = `#<d_id> <레포 주소> DB(<상태>[, 스냅샷 <스냅샷 id>][, 비밀 남음])`. 담는 것: 상태가 `deleted`·`detected` 가 아닌 줄, 그리고 `deleted` 라도 스냅샷 id 가 남은 줄(삭제 방식 `snapshot` 은 최종 스냅샷과 비밀을 남긴다). `detected`(만든 적 없음)·스냅샷 없이 지운 `deleted` 는 뺀다. **비밀 ARN·값과 DB 주소는 넣지 않는다** (스냅샷 id 만). 비어 있지 않으면 `message` 에 "AWS 콘솔의 RDS·Secrets Manager 에서 직접 확인하고 지워 주세요" 안내가 붙는다.
- **사용자 행은 남기고 개인 정보를 지운다**: `status="deleted"`, `name`·`picture_url` 은 `null`, `google_sub`·`email` 은 상수 `"deleted"`(암호화 저장), 두 블라인드 인덱스는 `blind_index("deleted", u_id)` 로 바꾼다. 같은 Google 계정으로 다시 로그인하면 **새 사용자**(새 `u_id`, 이전 기록 없음)가 된다.
- 리프레시 토큰·개인 토큰은 모두 폐기된다. 이미 받은 액세스 토큰은 만료 전이어도 다음 요청부터 401 이다 (`status != active`).
- 응답: `{"message": "계정을 삭제했습니다. AWS CloudFormation 스택과 GitHub 앱 설치는 직접 지워 주세요. 남아 있는 ECR 이미지 저장소(a, b)도 AWS 콘솔에서 직접 지워 주세요", "deleted": {"deploys": n, "accounts": n, "notifications": n, "gallery": n}, "leftover_ecr_repositories": ["a", "b"], "leftover_database_resources": ["#7 https://github.com/o/r DB(snapshotted, 스냅샷 dw-stop-7-20261207010101, 비밀 남음)"]}` (`accounts` 는 연결 블록 + AWS 계정 + GitHub 설치 기록 수, `notifications` 는 알림 + 기기 + 설정 줄 수. `gallery` 는 지운 갤러리 목록 + 의견 수(내 목록과 거기 달린 남의 의견, 남의 목록에 쓴 내 의견·답글. 내 신고와 차단 기록도 함께 지우지만 개수에는 넣지 않는다). 남는 저장소·DB 자원이 없으면 목록은 `[]` 이고 `message` 는 앞 문장만).

### `Auth_Config_Read`
```json
{ "auth_required": true, "login_available": true, "platforms": ["android", "web"], "google_client_id_web": "123-abc.apps.googleusercontent.com", "pat_default_days": 30, "pat_max_days": 90 }
```
`auth_required` = `AUTH_ENABLED`. `platforms` = `LOGIN_PLATFORMS` 중 받을 Google 클라이언트 ID 가 하나라도 설정된 것(정렬). `login_available` = `platforms`가 비어 있지 않고 `AUTH_JWT_KEY`가 있음. `google_client_id_web` = `GOOGLE_CLIENT_ID_WEB`(앞뒤 공백 제거, 없으면 `null`) — 클라이언트 ID 는 공개 값이다. `pat_default_days`·`pat_max_days` = `AUTH_PAT_DEFAULT_DAYS`·`AUTH_PAT_MAX_DAYS`.

### `Auth_Token`
```json
{ "access_token": "eyJ…", "expires_in": 900, "refresh_token": "dwr_…", "user": { "u_id": 1, "email": "me@example.com", "name": "홍길동", "picture_url": "https://…" } }
```
웹 응답은 `refresh_token: null` (쿠키로 간다). 액세스 토큰: HS256(`AUTH_JWT_KEY`), 클레임 `sub`(u_id 문자열)·`typ="access"`·`iss="deploy-wizard"`·`aud="deploy-wizard-api"`·`iat`·`exp`.

### `User_Read`
```json
{ "u_id": 1, "email": "me@example.com", "name": "홍길동", "picture_url": "https://…" }
```
`name`·`picture_url`은 `null`일 수 있다.

### 상태 코드와 `detail`

| 코드 | 언제 | `detail` |
|------|------|----------|
| 401 | Google `id_token`이 틀림·만료·`aud`/`iss` 불일치·이메일 미확인 | `Google 로그인 정보를 확인할 수 없습니다. 다시 로그인해 주세요` |
| 403 | 허용 목록 밖의 이메일 또는 탈퇴한 사용자 | `로그인이 허용된 계정이 아닙니다` |
| 422 | `platform`이 `web`·`android`가 아님, 본문 타입이 틀림 (`/api/auth/*` 전체) | FastAPI 검증 오류 목록 - 단, 보낸 값을 되돌려 주는 `input` 항목은 뺀다 (`id_token`·리프레시 토큰이 응답에 실리지 않게) |
| 503 | Google 공개키를 못 받음 / 그 플랫폼의 클라이언트 ID 미설정 / `AUTH_JWT_KEY` 없음 | `Google 로그인 서버에 연결할 수 없습니다. 잠시 뒤 다시 시도해 주세요` / `Google 로그인이 아직 설정되지 않았습니다 (GOOGLE_CLIENT_ID_* 확인)` / `로그인 설정이 완료되지 않았습니다 (AUTH_JWT_KEY 확인)` |
| 401 | refresh: 토큰 없음·모름·만료·폐기됨(재사용 → 계열 폐기)·동시 요청에서 짐·탈퇴한 사용자 | `로그인이 만료되었습니다. 다시 로그인해 주세요` |
| 403 | 쿠키로 온 refresh·logout, 또는 `platform="web"` 로그인의 `Origin`이 없거나 허용 목록 밖 | `허용되지 않은 출처입니다` |
| 401 | 보호 경로(`AUTH_ENABLED=true`)·`/api/me`·`/api/auth/tokens*`: 토큰 없음·틀림·만료·다른 용도(`typ`)·폐기된 개인 토큰·없는/탈퇴한 사용자 (응답 헤더 `WWW-Authenticate: Bearer`) | `로그인이 필요합니다` |
| 403 | `/api/auth/tokens*`를 개인 토큰으로 부름 | `개인 토큰으로는 개인 토큰을 관리할 수 없습니다. 로그인해서 관리해 주세요` |
| 403 | `DELETE /api/me`를 개인 토큰으로 부름 | `개인 토큰으로는 계정을 삭제할 수 없습니다. 로그인한 앱이나 웹에서 삭제해 주세요` |
| 400 | `DELETE /api/me`: 본문이 `{"confirm": true}` 가 아님 | `계정을 삭제하려면 confirm 에 true 를 보내야 합니다` |
| 409 | `DELETE /api/me`: 살아 있는 배포가 있음 | `먼저 멈추거나 삭제해야 하는 서비스가 있습니다: #3 my-app, #5 other` |
| 503 | `DELETE /api/me`: 다른 작업이 DB 쓰기 잠금을 쥐고 있음 (`database is locked`, 아무것도 지워지지 않음 - 잠시 뒤 다시 시도) | `지금 다른 작업이 DB를 쓰고 있습니다. 잠시 뒤 다시 시도해 주세요` |
| 500 | `DELETE /api/me`: 삭제 중 실패 (전부 되돌려 아무것도 지워지지 않음) | `계정 삭제 실패 :…` |
| 400 | `POST /api/auth/tokens`: `expires_in_days`가 상한 초과 | `개인 토큰 기간은 최대 90일입니다` |
| 404 | `DELETE /api/auth/tokens/{a_t_id}`: 남의 것·없음·이미 폐기 | `개인 토큰을 찾을 수 없습니다` |

## Deploy

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/deploys` | 전 배포 조회 (삭제된 것 제외, 최신순). 인증 켬이면 내 것만 | 200 `Deploy_Read[]` |
| GET | `/api/deploys/remote?repo_url=&github_installation_id=` | 레포의 브랜치 목록과 기본 브랜치 (`git ls-remote`). `github_installation_id`(M6, 선택) 주면 그 설치 토큰으로 private 레포도 조회 | 200 `Repo_Remote` |
| POST | `/api/deploys` | 배포 생성 → 파이프라인 시작 | 201 `Deploy_Read` |
| GET | `/api/deploys/{d_id}` | 특정 배포 조회 | 200 `Deploy_Read` |
| GET | `/api/deploys/{d_id}/logs?after=` | `d_l_id > after`인 로그 (최대 500줄) | 200 `Deploy_Log_Read[]` |
| GET | `/api/deploys/{d_id}/issues` | 문제 이력 - 다시 배포해도 지워지지 않는 지난 실패들 (최신순) | 200 `Deploy_Issue_Read[]` |
| GET | `/api/deploys/{d_id}/health` | 공개 주소에 GET을 보내 본다 (AWS 권한 불필요) | 200 `Deploy_Health` |
| GET | `/api/deploys/{d_id}/health-history?hours=24` | 서버가 1분마다 남긴 헬스체크 이력 - 최근 `hours`시간(1~168), 최신 1440건을 오래된 것부터 | 200 `Health_Check_Read[]` |
| PATCH | `/api/deploys/{d_id}/settings` | 배포별 설정 변경 - 보낸 항목만 바뀐다 (아래 "Settings") | 200 `Deploy_Read` |
| POST | `/api/deploys/{d_id}/redeploy` | 다시 배포. 서비스가 있으면 새 이미지로 갱신. 켬 모드에서 AWS 연결이 끊겼거나 서버 계정 허락이 없으면 409 (아래 "AWS 묶음 검사", 상태는 그대로) | 200 `Deploy_Read` |
| POST | `/api/deploys/{d_id}/env/continue` | 이어서 배포 - 환경변수 입력을 마친 `needs_input` 배포를 `deploying` 단계부터 다시 돌린다 (아래 "Env"). `needs_input`이 아니면 409 → `queued`. 켬 모드 AWS 묶음 검사에 걸려도 409 (상태 그대로) | 200 `Deploy_Read` |
| POST | `/api/deploys/advice` | 배포 전 분석 - 레포를 읽기만 하고 사양 수준·필요한 것·확신도를 돌려준다. 배포 기록·AWS 호출 없음 (아래 "Advice") | 200 `Deploy_Advice` |
| POST | `/api/deploys/{d_id}/stop` | 멈춤 - ECS 서비스만 삭제(요금 중단), 이미지·기록 유지. `running`만 가능(아니면 409) → 서비스를 내리면 곧바로 `stopped`. 켬 모드에서 연결이 끊긴 배포는 409 `MESSAGE_AWS_UNLINKED` (서버 계정 배포는 허락이 없어도 멈출 수 있다). DB 가 있으면 스냅샷 -> DB 삭제는 **백그라운드**로 이어 하고(몇 분) 기다리지 않고 응답한다 - 응답 `database.state` 는 `snapshotting`, 진행·결과는 배포 로그. 그 DB 작업이 도는 동안 같은 배포의 멈춤·DB 멈춤 다시 시도·다시 켜기·다시 배포·삭제는 409 `DB 멈춤이 진행 중이에요 ...` | 200 `Deploy_Read` |
| POST | `/api/deploys/{d_id}/start` | 다시 켜기 - 남겨 둔 이미지로 배포 단계만 다시. `stopped`만 가능(아니면 409) → `queued`. 켬 모드 AWS 묶음 검사에 걸려도 409 (상태 그대로) | 200 `Deploy_Read` |
| POST | `/api/deploys/{d_id}/database` | DB 선택 - 분석이 찾은 PostgreSQL 을 만들지(`create`)·만들지 않을지(`none`)·취소할지(`cancel`) 답한다 (아래 "DB(RDS)"). `needs_input` 이고 감지만 된(`detected`) DB 가 있을 때만 (아니면 409) | 200 `Deploy_Database_Answer` |
| POST | `/api/deploys/{d_id}/database/stop` | DB 멈춤 다시 시도 - 멈춘 배포인데 DB 가 아직 켜져 있을 때(서비스를 멈출 때 DB 를 못 멈췄거나 멈추다 끊김) 스냅샷을 남기고 DB 를 내린다. 멈춘 배포(`stopped`)이고 DB 가 `available`·`snapshotting` 일 때만 (만들다 실패한 `failed` 기록은 AWS 에 인스턴스가 `available` 로 살아 있을 때만) 아니면 409. 작업은 백그라운드 | 200 `{message, snapshot_id: null}` (작업을 시작했다는 안내 - 결과는 배포 로그) |
| DELETE | `/api/deploys/{d_id}?db_policy=&confirm_drop=` | ECS 서비스·ECR 리포지토리 삭제 후 기록을 `deleted`로 (`stopped`에서도 가능). 지울 AWS 리소스가 없으면 AWS 를 부르지 않고 `deleted`. 켬 모드에서 리소스가 남았는데 연결이 끊긴 배포는 409 `MESSAGE_AWS_UNLINKED` (기록 그대로 - 그 AWS 계정 콘솔에서 직접 정리). DB 가 있으면 `db_policy` 로 DB 를 어떻게 할지 고른다 (아래 "DB(RDS)"). 지울 DB 가 있으면 서비스·ECR 을 지운 뒤 배포를 `deleting` 으로 두고 DB 처리는 백그라운드로 하며 바로 응답한다 (끝나면 `deleted`, 실패하면 원래 상태로 돌아가 같은 삭제를 다시 누르면 이어서 지운다) | 200 `{message, deleted[], database?}` (지울 DB 가 있으면 `{message, deleted[], status: "deleting", database: {state: "deleting", policy}}`) |

| 상태 코드 | 언제 |
|-----------|------|
| 400 | `DELETE`: `db_policy` 가 `snapshot`·`keep`·`drop` 이 아님 (`DB 삭제 방식이 올바르지 않습니다 (snapshot·keep·drop 중 하나)`) / `DELETE` 로 지울 DB 가 있는데 `drop` 인데 `confirm_drop=true` 가 없음 (`DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요. 정말 지우려면 한 번 더 확인하고 confirm_drop=true 를 함께 보내 주세요`, 아무것도 지우지 않는다) / 레포 주소·브랜치 형식이 틀림, 레포 조회 실패, 설정 변경 본문이 비어 있음 / **켬 모드에서 `aws_account_id` 없이 만들려는데 서버 계정 허락이 없음** (`이 서버에서는 AWS 계정을 연결해야 배포할 수 있습니다. 계정 화면에서 AWS 계정을 연결한 블록을 골라 주세요` (운영자용 명령 안내는 사용자에게 보이지 않고 서버 로그에만 남는다), 배포 행이 생기지 않는다) |
| 404 | 없는 `d_id`, 이미 삭제된 배포, **남의 배포**(인증 켬) / 본문·쿼리의 `aws_account_id`·`github_installation_id`가 없거나 남의 것 (`해당 id의 AWS 계정이 없습니다` / `해당 id의 GitHub 설치가 없습니다`) |
| 409 | `POST /database`: `needs_input` 이 아님 (`입력이 필요한 상태의 배포만 DB를 고를 수 있습니다`) 또는 고를 DB 가 없음 (`고를 DB가 없습니다 (이 배포에서 DB가 필요하다고 찾지 못했거나 이미 만들었습니다)`) / `POST /database/stop`: 멈춘 배포가 아님 (`멈춘 배포의 DB만 따로 멈출 수 있습니다`) 또는 멈출 DB 가 없음 (`멈출 DB가 없습니다 (이미 멈췄거나 DB가 없는 배포입니다)`) / 진행 중인 배포에 다시 배포·삭제 요청 / 켬 모드 AWS 묶음 검사 실패 (아래) / 다시 배포·다시 켜기·이어서 배포 때 이전 작업이 아직 정리 중이라 파이프라인을 시작하지 못함 (`잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)`, 상태는 원래대로) |
| 500 | AWS 삭제 실패 등 |
| 501 | 시크릿 종류 환경변수에 값을 보냄 (저장 미지원 - 아래 "Env") |

### POST `/api/deploys`

```json
{ "repo_url": "https://github.com/kjfcvx12/middle_project_4", "branch": "kjfcvx12" }
```

- `repo_url`: `https://github.com/소유자/레포` 형식만. 끝의 `/`와 `.git`은 허용.
- `branch`: 생략하면 레포의 기본 브랜치.
- `aws_account_id`(M6, 선택): 생략하면 개발 세션으로 배포(M1~M5 동작). `/api/accounts/aws`로 연결한 계정의 `a_id`.
- 응답의 `aws_binding`(보안 관문 Task 4, 읽기 전용): 만들 때 `aws_account_id` 가 없으면 `server`, 있으면 `account`. 그 계정 연결을 떼도 `account` 로 남는다(`aws_account_id` 만 `null`) - 연결이 끊긴 배포와 처음부터 서버 계정인 배포를 구분한다. `null` 은 이 열이 생기기 전의 배포(연결 있으면 account, 없으면 server 로 읽는다). 켬 모드에서는 이 값으로 서버 세션 사용을 막는다 (아래 "AWS 묶음 검사").
- `github_installation_id`(M6, 선택): 넣으면 클론·브랜치 조회에 그 설치의 토큰을 쓴다 (private 레포 가능). 생략하면 지금까지처럼 public 클론.
- 비용 확인용 옵션(모두 선택, 생략하면 지금까지처럼 기본 사양·증설 없음·계획 없음). 타입은 엄격하다 - 정수 칸에 글자·불리언·소수를 넣으면 422:
  - `cpu`·`memory`(문자열): `GET /api/pricing/options`의 사양 프리셋 조합이어야 한다. 둘 다 생략하거나 둘 다 보낸다 (한쪽만·프리셋이 아닌 조합은 400 `사양이 올바르지 않습니다 ...`).
  - `planned_hours`(숫자): 0보다 크고 8760 이하의 유한한 수 (아니면 400 `예정 사용 시간은 ...`).
  - `min_tasks`·`max_tasks`(정수)·`scale_metric`(`AVERAGE_CPU`|`AVERAGE_MEMORY`|`REQUEST_COUNT_PER_TARGET`)·`scale_target`(정수, CPU·메모리는 1~100, 요청 수는 1~100000): 자동 증설. 4개를 모두 보내거나 모두 생략한다. `1 ≤ min ≤ max ≤ MAX_TASKS_CAP`(기본 4). 위반하면 400 + 한국어 `detail`. 4개가 다 있을 때만 Express 서비스를 만들 때 `scalingTarget`으로 보낸다.
  - 이 값들은 서비스를 **처음 만들 때** 적용된다. 이미 떠 있는 서비스를 다시 배포(`redeploy`)할 때는 사양·증설을 바꾸지 않는다.
- DB(RDS) 옵션(모두 선택, 아래 "DB(RDS)"): `db_mode`(`create`|`none`) - 미리 고르면 분석이 PostgreSQL 을 찾았을 때 묻지 않고 따른다 (`create` 면 만든다, `none` 이면 DB 없이 배포). 생략하면 찾았을 때 `needs_input` 으로 멈춰 묻는다. `db_delete_policy`(`snapshot`|`keep`|`drop`) - 나중에 삭제할 때 DB 를 어떻게 할지, 생략하면 `snapshot`. 값이 이 밖이면 422.
- `app_mode`(M8, 선택, `single`|`fullstack`): 화면 + 백엔드 함께 배포를 고른 값. 분석(`/api/deploys/advice`)의 `fullstack.available` 이 참일 때 `fullstack` 을 고를 수 있고, 고르는 것은 `fullstack.rewrites` 의 주소를 빌드용 복사본에서 `/api` 로 바꾸는 데 동의하는 것이다. `single`·생략(`null`)은 앱 하나만 배포한다. 값이 이 밖이면 422. `fullstack` 은 컨테이너 하나(nginx + 백엔드)로 배포하며 `port`·`health_check_path` 는 늘 `18080`·`/__dw_health` 이고, `PORT` 환경변수는 컨테이너에 넣지 않는다. 레포가 바뀌어 함께 배포를 못 하게 되면 `analyzing` 에서 `failed` 로 멈춘다 (백엔드만 올리지 않는다). 화면 빌드 실패는 `building` 에서 멈추고 자동 수정하지 않으며, 그 로그의 이름은 환경변수 목록에 넣지 않는다. 함께 배포는 `analyzing`·화면 빌드 실패 뒤의 [다시 배포]가 클론부터 해서 새 커밋을 받는다. 값 없는 `PORT` 줄은 `required: false` 로 보이고 `env_pending`·`env/continue` 에서 세지 않는다. `single` 은 화면 1 + 백엔드 1 레포에서 백엔드를 고르고, 함께 배포할 수 있는 레포면 환경변수·DB 감지에서 화면 폴더를 뺀다. 앱이 여럿인데 백엔드를 가려내지 못하면(Go·Java 백엔드, 서버에서 그리는 화면, 앱 3개 이상 등) 규칙의 첫 앱을 배포하되, 그 앱이 정적 화면이면 `analyzing` 에서 `failed` 로 멈춘다(그 뒤 [다시 배포]는 클론부터). 앱이 하나면 그 앱을 배포한다. 생략하면 지금까지처럼 규칙이 고른 앱 하나다 (화면일 수 있다).

### AWS 묶음 검사 (켬 모드, 보안 관문 Task 5)

배포가 쓰는 AWS 세션은 만드는 곳마다 하나의 판정을 거친다 (`Aws_Account_Service.services_aws_account_session_for_deploy`). **끔 모드(`AUTH_ENABLED=false`)는 지금과 같다** - 연결이 없거나 끊겨도 서버 세션을 쓴다.

| `aws_account_id` | `aws_binding` | 켬 모드 결과 |
|---|---|---|
| 있음 | 무엇이든 | 그 계정의 위임 세션 |
| 없음 | `account` (연결이 끊김) | 항상 실패 - `MESSAGE_AWS_UNLINKED` (`이 배포가 쓰던 AWS 계정 연결이 해제됐습니다. 서버 계정으로 대신 실행하지 않습니다 - 리소스가 남아 있다면 그 AWS 계정의 콘솔에서 직접 정리하고, 새 연결로 배포를 새로 만들어 주세요`). 멈춤·삭제·작업 종료여도 서버 세션으로 내리지 않는다 |
| 없음 | `server` 또는 `null` (`null` = 이 변경 전 옛 행, 이 변경 전에 연결이 끊긴 배포도 여기 섞인다 - 서버 계정 배포로 읽힌다) | 서버 세션 - 사용자의 `server_aws_allowed` 가 참일 때만. 아니면 `MESSAGE_SERVER_AWS_DENIED`. **멈춤·삭제·작업 종료(요금을 줄이는 동작)는 허락이 없어도** 서버 세션으로 한다 (서버 계정에 떠 있는 것은 서버 계정에서만 내릴 수 있다). 주인 없는 행(`u_id` 없음)은 만들기·갱신이 거절되고 정리만 된다 |

- 요청 시점: `POST /api/deploys` 는 400(위 표), `redeploy`·`start`·`env/continue` 는 **상태를 `queued` 로 바꾸기 전에** 검사해 409 (상태 그대로, 파이프라인 시작 없음), `stop`·`delete` 는 409 (끊긴 연결만).
- **자동 재배포**(푸시 웹훅·폴링)는 위 `redeploy` 와 같은 요청 시점 판정에서 막힌다 - 배포 상태는 그대로(`failed` 로 바꾸지 않는다), 같은 사유는 배포 로그에 `warn` 한 줄만 중복 없이 남긴다.
- 파이프라인은 시작 직후(클론 전)에 같은 판정을 한 번 더 한다 - `start`·`env/continue`·`queued` 로 이미 들어간 실행(요청 때 놓친 경우)이 대상이다. 막히면 AWS 를 부르지 않고 `failed` + 위 한국어 문구(`error_msg`). 자동 복구(재시작·되돌리기)는 파이프라인이 아니라 복구 시도이므로 시도가 `failed`, 인시던트는 `needs_action`.
- 연결이 끊긴 배포는 자동으로 지우지 않는다 - 남은 리소스는 그 AWS 계정의 콘솔에서 직접 정리하라고 안내만 한다. 서버는 끊긴 배포의 기록을 지우는 길도 열지 않는다 (소유자 결정 D4: 안내만).

### `Deploy_Read`

```json
{
  "d_id": 2,
  "repo_url": "https://github.com/kjfcvx12/middle_project_4",
  "branch": "kjfcvx12",
  "commit_sha": "089917e2486d0e09f188474cb23fe93eec652751",
  "language": "python",
  "support_level": "official",
  "app_dir": "backend",
  "status": "failed",
  "dockerfile": "FROM python:3.12-slim\n...",
  "dockerfile_source": "template_rule",
  "fix_count": 0,
  "service_name": null,
  "service_arn": null,
  "image_uri": null,
  "port": 8000,
  "health_check_path": "/",
  "endpoint": null,
  "error_step": "pushing",
  "error_msg": "Unable to locate credentials",
  "explain": {
    "summary": "AWS 자격증명을 찾지 못했거나 만료되었습니다.",
    "cause": "이 컴퓨터에 AWS 자격증명이 설정되어 있지 않거나, 임시 자격증명의 수명이 끝났습니다.",
    "actions": ["aws login 으로 로그인합니다 (액세스 키를 만들지 않아도 됩니다).", "..."],
    "source": "rule",
    "cached": false
  },
  "aws_account_id": null,
  "aws_binding": "server",
  "github_installation_id": null,
  "auto_redeploy": true,
  "watch_commit_sha": null,
  "watch_checked_at": null,
  "env_pending": 0,
  "auto_recover": true,
  "health_state": "unknown",
  "last_health_at": null,
  "open_incident_id": null,
  "open_incident_status": null,
  "cpu": null,
  "memory": null,
  "min_tasks": null,
  "max_tasks": null,
  "scale_metric": null,
  "scale_target": null,
  "planned_hours": null,
  "running_since": null,
  "plan_notified_at": null,
  "db_mode": null,
  "db_delete_policy": null,
  "database": null,
  "app_mode": null,
  "front_dir": null,
  "created_at": "2026-09-21T06:10:00",
  "updated_at": "2026-09-21T06:11:02"
}
```

`env_pending`: 값이 비어 있는 필수 환경변수 수 (`required`이고 `status`가 `detected`인 것). DB 열이 아니라 조회할 때마다 센다. 환경변수가 없으면 0. `needs_input` 배포를 화면에 알리는 용도다.

`auto_recover`: 배포별 자동 복구 스위치 (기본 `true`). `health_state`: `healthy` `unhealthy` `unknown` — 마지막 헬스체크 요약이며 아직 한 번도 확인하지 않았으면 `unknown`. `last_health_at`: 마지막 헬스체크 시각(없으면 null). `open_incident_id`: 아직 끝나지 않은(`open`·`recovering`·`needs_action`) 인시던트 번호, 없으면 null (배포마다 끝나지 않은 인시던트는 하나뿐). `open_incident_status`: 그 인시던트의 `status`(`open` `recovering` `needs_action`), 없으면 null. 둘 다 DB 열이 아니라 조회할 때마다 같은 조회로 채운다. 앞의 셋은 `deploys` 열이다 (옛 DB는 서버 시작 때 `ensure_columns`가 열을 더한다). 같은 때 더해지는 네 번째 열 `bad_commit_sha`(자동 되돌리기가 기억해 둔 나쁜 커밋, 감시가 같은 커밋을 다시 배포하지 않게 하는 내부용)는 응답에 싣지 않는다.

`cpu` `memory` `min_tasks` `max_tasks` `scale_metric` `scale_target` `planned_hours`: 만들 때 고른 사양·자동 증설·예정 사용 시간 (고르지 않았으면 모두 null = 기본 사양). `running_since`: `running`이 된 시각(UTC, 시간대 표시 없음). `running`이 될 때 비어 있으면 지금 시각으로 채우고(이때 `plan_notified_at`도 비운다), 멈춤·삭제·서비스 없는 실패 때 비운다. 살아 있는 서비스의 재배포·재시작·복구는 시간을 이어서 센다. 멈춤 후 다시 켜면 처음부터 다시 센다. `plan_notified_at`: 예정 사용 시간을 넘겼다는 알림을 보낸 시각 (아직 안 보냈으면 null, `running_since`를 새로 채울 때와 `planned_hours`를 바꿀 때 비운다). 모두 `deploys` 열이며 옛 DB는 서버 시작 때 `ensure_columns`가 더한다.

`db_mode`(`create`|`none`|null=아직 안 물음)·`db_delete_policy`(`snapshot`|`keep`|`drop`|null): 사용자가 고른 값 (`deploys` 열, 옛 DB는 `ensure_columns` 가 더한다). `database`: `deploy_databases` 줄의 요약 - DB 가 필요하다고 찾은 배포에만 있고 아니면 null. 목록·상세 어디서나 같고, 목록은 한 번의 쿼리로 모아 읽는다 (아래 "DB(RDS)" `Database_Read`).

`app_mode`(`single`|`fullstack`|null=안 고름): 만들 때 고른 값. null 도 앱 하나를 배포하지만 `single` 과 달리 백엔드를 고르지 않고 레포 판별 규칙의 첫 앱을 쓴다. `front_dir`: 함께 배포의 화면 폴더(레포 기준), 파이프라인이 채우며 그 전과 앱 하나 배포는 null. 둘 다 `deploys` 열이고, 같이 더해지는 `back_port`·`back_health_path`(합친 이미지 안 백엔드의 값)는 응답에 싣지 않는다 (옛 DB는 `ensure_columns` 가 더한다).

### 값 목록

| 필드 | 값 |
|------|-----|
| `status` | `queued` `cloning` `analyzing` `generating` `building` `pushing` `provisioning_db` `needs_input` `deploying` `running` `failed` `stopped` `deleting` `deleted` |
| `support_level` | `official` `experimental` |
| `dockerfile_source` | `template_llm` `template_rule` `llm_raw` `llm_fix` `repo` |
| `explain.source` | `rule` `llm` `none` |
| `Deploy_Log_Read.level` | `info` `cmd` `warn` `error` |
| `Deploy_Health.health` | `healthy` `unhealthy` `unknown` |

### `Deploy_Log_Read`

```json
{ "d_l_id": 41, "d_id": 2, "step": "building", "level": "info", "message": "#8 DONE 12.4s", "created_at": "..." }
```

화면은 마지막으로 받은 `d_l_id`를 `after`로 넘겨 새 줄만 받는다. 로그는 저장 전에 토큰이 마스킹된다.

### `Deploy_Issue_Read`

```json
{
  "d_i_id": 3,
  "d_id": 2,
  "step": "pushing",
  "error_msg": "Unable to locate credentials",
  "explain": { "summary": "AWS 자격증명을 찾지 못했거나 만료되었습니다.", "cause": "...", "actions": ["..."], "source": "rule" },
  "created_at": "2026-09-21T06:11:02"
}
```

실패마다 하나씩 쌓인다 (`pipeline_fail`, 서버 재시작 복구 포함). `deploys.error_step`/`error_msg`/`explain`은 항상 최신 실패만 보여주고, 지난 실패들은 여기서 본다.

### `Repo_Remote`

```json
{ "default_branch": "main", "branches": ["main", "kjfcvx12", "oxo"] }
```

### PATCH `/api/deploys/{d_id}/settings`

```json
{ "auto_redeploy": false, "auto_recover": true, "planned_hours": 6 }
```

- 세 항목 모두 선택. `auto_redeploy`·`auto_recover`는 보내지 않은(또는 `null`) 항목을 그대로 둔다. 하나도 없으면(빈 본문) 400 `변경할 설정을 하나 이상 보내 주세요`.
- `planned_hours`(예정 사용 시간): 숫자를 보내면 바뀌고 **`null`을 보내면 계획을 지운다**. 보내지 않으면 그대로. 값은 생성 때와 같은 검사(0 초과 8760 이하, 아니면 400 한국어). 보낼 때마다 `plan_notified_at`을 null로 비워 시간 초과 알림을 다시 켠다.
- 사양(`cpu`·`memory`)과 증설 값은 여기서 바꿀 수 없다 (422) - 확인을 거친 재배포 몫이다.
- 모르는 항목은 422 (`extra=forbid`) - `status` 같은 값은 여기서 못 바꾼다.
- 없는 `d_id`, 삭제된 배포는 404. 응답은 바뀐 `Deploy_Read`.

### GET `/api/deploys/{d_id}/health-history`

`hours`는 1~168 (기본 24, 범위 밖은 422). `HEALTH_INTERVAL_SECONDS`(기본 60초)마다 `running` 이면서 주소가 있는 배포의 `endpoint + health_check_path`에 GET을 보내 남긴 기록이며, `HEALTH_RETENTION_DAYS`(기본 7일)보다 오래된 것은 지워진다. 응답은 시간순(오래된 것부터), 기간 안에 1440건을 넘으면 최신 1440건. 없는 배포는 404.

### `Health_Check_Read`

```json
{ "h_c_id": 9001, "d_id": 2, "ok": false, "status_code": 502, "latency_ms": 5000, "detail": "HTTP 502", "checked_at": "2026-11-09T03:12:00" }
```

`ok`: 상태코드 400 미만이면 정상 (`GET /health`와 같은 기준). `status_code`/`latency_ms`는 응답이 없으면 null. `detail`은 실패 사유 한 줄(`HTTP 503`, `시간 초과`, `연결 실패` 등, 마스킹 후 저장, 응답 헤더·본문은 넣지 않는다). `checked_at`은 UTC. 리다이렉트는 같은 호스트 안에서만 따라간다.

### `Deploy_Health`

```json
{ "d_id": 2, "health": "healthy", "status_code": 200, "detail": null }
```

## DB(RDS) (M7 - 코드 완료, 실제 AWS 미확인)

분석이 앱이 PostgreSQL 을 쓴다고 판단하면(규칙만, LLM 없음) `deploy_databases` 에 `detected` 줄이 생기고, 파이프라인이 이미지를 올린 뒤 `provisioning_db` 단계에서 RDS 를 만든다. 만들기 전에 사용자에게 묻는다 - 배포를 만들 때 `db_mode` 로 미리 골랐으면 묻지 않는다. DB 는 배포 [멈춤] 때 스냅샷을 남기고 내려가며 [다시 켜기] 때 스냅샷에서 복원된다. 비밀번호·비밀 ARN·접속 주소 전체는 API 응답에 나오지 않는다.

### `Database_Read` (`Deploy_Read.database`)

```json
{
  "d_id": 2, "engine": "postgres", "state": "available",
  "endpoint": "dw-db-2.abc.ap-northeast-2.rds.amazonaws.com", "port": 5432,
  "delete_policy": "snapshot", "snapshot_id": null, "env_names": ["DATABASE_URL"]
}
```

- `state`: `detected` `creating` `available` `snapshotting` `snapshotted` `restoring` `deleting` `deleted` `failed`. `delete_policy`: `snapshot` `keep` `drop`.
- `endpoint`: RDS 호스트만 (접속 주소 전체·비밀번호 없음). `snapshot_id`: 가장 최근 스냅샷 이름 (멈춤 `dw-stop-…`·삭제 `dw-final-…`), 없으면 null. `env_names`: 앱이 읽는 변수 **이름**만.
- 응답에 절대 나오지 않는 것: 비밀 ARN(`secret_arn`)·비밀번호·접속 URL·보안 그룹/서브넷 그룹 이름·감지 원문(`need_json`).

### POST `/api/deploys/{d_id}/database`

```json
{ "mode": "create", "delete_policy": "snapshot" }
```

- `mode`: `create` DB 를 만든다 / `none` DB 없이 배포한다 / `cancel` 취소한다. `delete_policy`(선택, `snapshot`|`keep`|`drop`): 보내면 기록하고(`database.delete_policy`·`db_delete_policy`) 안 보내면 만들 때 고른 값·기록된 값 그대로. 본문이 이 밖이면 422.
- `create`·`none`: `db_mode` 를 적고 `queued` 로 바꿔 `provisioning_db` 단계부터 다시 돌린다 (`none` 이면 그 단계는 건너뛴다). 켬 모드 AWS 묶음 검사에 걸리면 409 (상태 그대로), 이전 작업이 아직 정리 중이면 409 `잠시 후 다시 눌러 주세요 ...` (`needs_input` 으로 되돌리고 `db_mode`·`db_delete_policy` 도 이전 값으로 되돌린다).
- `cancel`: 배포를 `failed` 로 만들지 않고 DB 는 만들지 않는다. **떠 있는 서비스(`service_arn`)가 없으면 `stopped`** (배포 로그 `info` `DB 선택을 취소해 배포를 멈췄어요`, 안내 "DB와 서비스 요금은 나가지 않아요 (이미지 저장 비용만 남아요)", 이미지는 남으니 [다시 켜기]가 DB 를 다시 묻는다). **서비스가 있으면 멈추지 않고** 다시 배포 전 상태(`running`, 서비스를 남긴 실패였으면 `failed` + 그때의 `error_step`·`error_msg`)로 돌려 옛 이미지가 계속 서비스하게 한다 (다시 배포하다 DB 를 물은 경우 - `stopped` 로 두면 요금이 나가는데 [멈춤]도 못 누른다. 파이프라인이 이미 덮어 쓴 `commit_sha`·`image_uri`·`port`·`health_check_path`·`dockerfile`·`dockerfile_source` 등은 다시 배포를 시작할 때 `deploys.live_snapshot`(내부용, 응답에 없음)에 남겨 둔 서비스의 현재 값으로 되돌린다 - 그래야 자동 복구 재시작·되돌리기가 서비스가 실제로 쓰는 이미지를 쓴다. 남겨 둔 값이 없거나 믿을 수 없으면(옛 방식으로 시작해 이어서 돈 실행, ECS 에 새 이미지를 보낸 뒤 실패한 실행) 기록은 그대로 두되 상태를 `failed`(`error_step`=`deploying`, `error_msg`=`DB 선택을 취소했지만 실행 중인 서비스의 이미지를 기록과 맞추지 못했어요. [다시 배포]로 다시 맞추세요`)로 바꾸고 `warn` 로그를 남긴다 - `running` 으로 두면 자동 복구·폴링이 서비스가 쓴 적 없는 새 이미지를 올릴 수 있다. 서비스는 바꾸지 않는다. 되돌렸는데 취소한 커밋이 서비스의 커밋과 다르면 `bad_commit_sha` 에 적어 감시(폴링·웹훅)가 같은 커밋을 다시 배포하지 않게 하고(더 새 커밋이 오면 풀린다) 로그에 `취소한 커밋(<7자리>)은 새 커밋이 올라오기 전까지 자동 재배포하지 않아요` 를 남긴다. 로그 `DB 선택을 취소해 기존 서비스를 그대로 두었어요`, 안내에 기존 서비스가 계속 실행되고 요금도 계속 난다고 적는다). 그 경우를 뺀 나머지는 `error_msg` 가 없다.
- 응답 `Deploy_Database_Answer`: `{ "deploy": Deploy_Read, "message": "사용자에게 보일 안내 한 줄" }`.
- 다른 사람의 배포·없는 배포는 404, 로그인 없이는 401.

### DELETE `/api/deploys/{d_id}?db_policy=&confirm_drop=`

- `db_policy`: `snapshot`(기본) DB 는 지우고 최종 스냅샷을 남긴다 (스냅샷 보관 요금이 계속 난다) / `keep` DB·스냅샷·비밀을 그대로 둔다 (DB 요금이 계속 난다) / `drop` DB 와 스냅샷·비밀까지 영구 삭제한다. 안 보내면 `database.delete_policy` (기록된 값). 이 밖의 값은 400.
- **`drop` 은 한 번 더 확인해야 한다**: 지울 DB 가 있는데 정책이 `drop`(보낸 값이든 기록된 값이든)이면 `confirm_drop=true` 가 있어야 하고 없으면 400 (아무것도 지우지 않는다). 지울 DB 가 없으면(`detected`·`deleted`·DB 줄 없음) 필요 없다. 화면·MCP 는 사용자에게 두 번 확인을 받은 뒤에만 `confirm_drop=true` 를 보낸다.
- 응답 `database`(DB 를 처리할 때만): DB 처리(스냅샷·삭제·대기)는 몇 분 걸려 요청 안에서 기다리지 않는다. 서비스·ECR 을 지운 뒤 배포를 `deleting` 으로 기록하고 `{ "message", "deleted": [서비스·이미지], "status": "deleting", "database": { "state": "deleting", "policy": 적용할 방식 } }` 로 곧바로 응답한다. 결과(남긴 스냅샷 이름 등)는 배포 로그와 DB 기록(`snapshot_id`)에 남는다 - 화면은 "삭제를 시작했습니다 (몇 분 걸림)"를 보이고, `snapshot` 이면 "스냅샷 보관 요금이 계속 난다"도 알려야 한다. 끝나면 배포가 `deleted`(목록·조회에서 사라짐). DB 처리가 실패하면 배포는 원래 상태(`running` 이었으면 `stopped`)로 돌아가고 배포 로그에 `warn` 이 남는다 - 같은 요청을 다시 하면 이어서 지운다. AWS 가 DB 삭제를 이미 받아들인 뒤의 실패면 DB 기록은 `deleting` 으로 남아(되돌리지 않는다) 다시 지우면 삭제 요청을 또 보내지 않고 이어서 끝내며, 그 배포의 [다시 켜기]·[다시 배포]는 409 `DB 삭제가 끝나지 않았어요. [삭제]를 다시 눌러 마저 지운 뒤에 쓰세요`. 지울 DB 가 없으면(`detected`·`deleted`·DB 줄 없음) 이전처럼 동기로 끝나고 `database` 는 없다.
- DB 작업이 도는 동안 같은 배포의 삭제는 409 (`DB 삭제가 진행 중이에요 ...`, 배포가 `deleting` 이면 `진행 중인 배포는 삭제할 수 없습니다`).

### POST `/api/deploys/{d_id}/database/stop`

멈춘 배포인데 DB 가 아직 켜져 있을 때([멈춤] 때 DB 를 못 멈췄다는 `warn` 로그가 남는다) 화면의 [DB 멈춤 다시 시도]가 부른다. 스냅샷을 만들고 `available` 이 되면 DB 를 지운다 (스냅샷이 안 되면 DB 는 그대로 둔다). 몇 분 걸려 **백그라운드**로 돌고 요청은 곧바로 `200 {message: "DB 멈춤을 시작했어요 ...", snapshot_id: null}` 로 끝난다 - 진행 줄과 결과(성공 `info` `DB를 멈췄어요 (스냅샷 ...)`, 실패 `warn`)는 배포 로그에 남는다. 이미 도는 DB 작업이 있으면 409 (`DB 멈춤이 진행 중이에요 ...`). 만들다 실패한(`failed`) 기록도 AWS 에서 인스턴스를 확인해 `available` 일 때만 멈춘다 (아니면 409). 다른 사람의 배포는 404.

### MCP

- `deploy` 도구: 인자 `db_mode`(`create`|`none`)·`db_delete_policy`(`snapshot`|`keep`|`drop`) 를 `POST /api/deploys` 본문에 그대로 넘긴다 (값이 있을 때만). 미리보기에 분석이 찾은 DB 줄·만들어지는 것·"DB 삭제 시: ..." 줄이 나오고 토큰은 이 값에 묶인다.
- `delete_deploy` 도구: 인자 `db_policy`. DB 가 있으면 미리보기가 정책의 결과를 그대로 보이고, 결과에 `database`(정책·남은 스냅샷·지운/남긴 개수)가 나온다. **`drop` 은 확인 토큰을 두 번 거친다** - 첫 확인(`confirm_step` `1/2`, 빨간 경고) 뒤에 두 번째 미리보기(`2/2`, "DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요")가 나오고, 두 번째 토큰으로만 `DELETE ...&confirm_drop=true` 를 보낸다. 직접 확인(elicitation)을 지원하는 클라이언트는 두 번 묻는다.
- `analyze_repo` 결과에 `database`(분석 한 줄)가 더해진다.

## Explains (배포 오류 목록)

| 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|
| GET | `/api/explains/catalog` | 배포 오류 해설 목록 - 규칙표(`EXPLAIN_RULES`·`EXPLAIN_RULES_DB`)에서 그대로 나온다. 읽기 전용, 패턴·사용자 데이터 없음. 켬 모드는 로그인 필요 | 200 `Explain_Catalog_Item[]` |

### `Explain_Catalog_Item`
`id`(요약의 SHA-1 앞 10자 - 규칙 순서가 바뀌어도 같은 항목은 같은 값), `summary`, `cause`, `actions[]`.

## Env (환경변수 - 1단계 백엔드, 실제 AWS 검증 전)

배포가 `analyzing`에서 소스를 읽어 환경변수 **이름**만 찾아 `deploy_env_vars`에 넣는다 (값은 읽지 않는다). 사용자가 값을 넣거나 건너뛴다. 첫 배포에서 값이 빈 필수 변수가 남아 있으면 `deploying` 직전에 `needs_input`으로 멈추고, 사용자가 `POST /env/continue`를 눌러야 이어 간다. 이미 서비스가 있는 재배포는 멈추지 않고 경고 로그만 남긴다.

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/deploys/{d_id}/env` | 배포의 환경변수 목록 (이름순). 값은 싣지 않는다 | 200 `Env_Read[]` |
| PUT | `/api/deploys/{d_id}/env/{name}` | 값 입력 · 종류 지정 · 건너뛰기. 없는 이름이면 사용자가 직접 추가한 것(`source: "user"`, 필수)으로 만든다 | 200 `Env_Read` |
| DELETE | `/api/deploys/{d_id}/env/{name}/value` | 저장된 값만 지운다. 변수 행은 남는다 | 200 `Env_Read` |
| POST | `/api/deploys/{d_id}/env/continue` | 이어서 배포 (위 Deploy 표). 값이 빈 필수 변수가 남았으면 409 | 200 `Deploy_Read` |

남의 배포(인증 켬)의 환경변수 경로는 모두 404 `해당 id의 배포가 없습니다` — 이름 형식 검사(400)보다 먼저 본다.

### PUT `/api/deploys/{d_id}/env/{name}` 본문 `Env_Update`

```json
{ "value": "INFO", "kind": "config", "skip": null }
```

세 필드 모두 선택이다. 보낸 것만 바뀐다.

- `value`: 값 (최대 2000자). **쓰기 전용** - 어떤 응답에도 다시 나오지 않는다. 일반 설정(`config`)만 저장한다.
- `kind`: `database` `cache` `external_api` `secret` `config` `unknown` 중 하나. `unknown`인 변수는 종류를 먼저 고른 뒤에만 값을 넣을 수 있다. 시크릿 종류(`database` `cache` `external_api` `secret`)로 바꾸면 이미 저장된 일반 값은 지워지고 상태가 `detected`로 돌아간다.
- `skip`: `true`면 `skipped`(이번에는 값 없이 간다 - 첫 배포 멈춤 조건에서 빠진다). `false`면 건너뛰기를 취소한다 (값이 있으면 `set`, 없으면 `detected`). `value`와 함께 보낼 수 없다.

### `Env_Read`

```json
{
  "d_e_id": 3, "d_id": 2, "name": "LOG_LEVEL", "required": true, "has_default": false,
  "kind": "config", "source": "code", "source_hint": "app/main.py:12",
  "status": "set", "has_value": true, "needs_redeploy": false
}
```

| 필드 | 값 |
|------|-----|
| `kind` | `database` `cache` `external_api` `secret` `config` `unknown` |
| `source` | `code` `compose` `example` `runtime_error` `user` |
| `status` | `detected`(값 없음) `set`(값 있음) `skipped` |
| `has_value` | 값이 저장돼 있는지만 알려 준다. **값 자체는 어디에도 돌려주지 않는다** |
| `needs_redeploy` | PUT·DELETE 응답에서만 의미가 있다. 서비스가 이미 떠 있는 배포에서 값이 바뀌었으면 `true` (바뀐 값은 다시 배포해야 반영된다). 건너뛰기만 바꾼 경우는 `false`. 함께 배포(`fullstack`)의 `PORT` 는 컨테이너에 넣지 않아 늘 `false` |

`source_hint`는 `파일:줄` 위치다 (코드 줄 내용은 아니다). compose·예시 파일에서 찾았거나 직접 추가했으면 줄 번호가 없거나 `null`이다.

### 상태 코드와 `detail`

| 코드 | 언제 | `detail` |
|------|------|----------|
| 400 | 이름이 `[A-Za-z_][A-Za-z0-9_]*` 100자 이내가 아님 | `환경변수 이름이 올바르지 않습니다` |
| 400 | `kind`가 목록에 없음 | `환경변수 종류가 올바르지 않습니다` |
| 400 | `value`가 2000자 초과 | `값은 2000자까지 입력할 수 있습니다` |
| 400 | `value`와 `skip: true`를 함께 보냄 | `건너뛰기와 값은 함께 보낼 수 없습니다` |
| 400 | 종류가 `unknown`인데 `value`를 보냄 | `종류를 먼저 골라 주세요` |
| 404 | 없는(또는 삭제된) `d_id` | `해당 id의 배포가 없습니다` |
| 404 | DELETE `/value`에서 없는 이름 | `해당 환경변수가 없습니다` |
| 409 | `/env/continue`인데 `needs_input`이 아님 | `입력이 필요한 상태의 배포만 이어서 배포할 수 있습니다` |
| 409 | `/env/continue`인데 값이 빈 필수 변수가 남음 | `필수 환경변수에 값이 없습니다 :A, B` (이름만 나열) |
| 409 | `/env/continue`인데 이전 작업이 아직 정리 중이라 시작하지 못함 (상태는 `needs_input` 그대로) | `잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)` |
| 501 | 시크릿 종류(`database` `cache` `external_api` `secret`)에 `value`를 보냄 | `시크릿 값 저장은 아직 지원하지 않습니다 (사용자 AWS 보안 저장소 검증 후 지원)` |
| 500 | 저장 실패 | `환경변수 저장 실패 :<예외 종류>` / `환경변수 값 삭제 실패 :<예외 종류>` / `이어서 배포 실패 :...` (값은 에러에 싣지 않는다) |

**시크릿 값은 아직 받지 않는다 (결정 D8 검증 대기).** 시크릿은 사용자 AWS의 보안 저장소에 두기로 했지만, Express Mode가 컨테이너에 `secrets`를 넘기는 방식과 CloudFormation 템플릿(v3) 권한이 검증되지 않았다 (규칙 2). 그래서 시크릿 종류는 종류 지정·건너뛰기만 되고 값은 501이다. 일반 설정(`config`)만 `primaryContainer.environment`로 컨테이너에 들어간다.

### 파이프라인과의 관계

- `analyzing`: 소스에서 이름 찾기 → 규칙으로 종류 분류 → 모르는 것만 AI가 목록 중 하나를 고름 (AI를 못 쓰면 `unknown`으로 둔다. 정식 언어는 AI 없이도 끝까지 간다). 로그에는 개수만 남긴다 (`환경변수 N개를 찾았습니다 (필수 M개)`).
- `needs_input`: 첫 배포에서 값이 빈 필수 변수가 있으면 `deploying` 직전에 멈춘다. 실패가 아니라 대기라 `error_step`/`error_msg`는 비어 있고 로컬 이미지는 그대로다. 경고 로그는 이름만 적는다 (`환경변수 입력이 필요합니다 :A, B`). 서버를 다시 켜도 그대로 남는다 (`pipeline_recover`가 건드리지 않는다).
- `POST /env/continue`: 상태를 `queued`로 바꾸고 `deploying` 단계부터 돌린다. 이미지가 지워졌으면(작업 종료 뒤) 처음부터 다시 만든다. `[다시 배포]`는 `needs_input`에서 멈춘 지점이 아니라 `cloning`부터 다시 한다.
- 배포가 환경변수 때문에 실패하면(`KeyError: 'X'`, `Missing required environment variable X`, `X is not defined`) 에러 글에서 대문자 이름만 뽑아 `source: "runtime_error"`, 필수, 종류 `unknown`으로 목록에 올리고 "필요한 환경변수가 설정되지 않았습니다." 해설을 보여 준다.

## Advice (배포 전 분석 - 1단계 백엔드)

레포를 임시 폴더에 얕게 클론해 읽기만 하고 바로 지운다. 배포 기록·AWS 호출·DB 쓰기가 없다. 같은 레포·같은 커밋이면 서버 메모리 캐시(최대 100개)에서 돌려준다. 판정은 규칙이 하고 AI는 환경변수 종류를 고를 때만 쓴다.

### POST `/api/deploys/advice`

```json
{ "repo_url": "https://github.com/kjfcvx12/private-test", "branch": "main", "github_installation_id": 1 }
```

본문은 `POST /api/deploys`와 같다 (`repo_url` 필수, `branch`·`aws_account_id`·`github_installation_id` 선택). `github_installation_id`를 주면 그 설치의 토큰으로 private 레포도 읽는다. `aws_account_id`는 받기만 하고 쓰지 않는다 (AWS 호출이 없다). 둘 다 내 것이어야 한다 — 없거나 남의 것이면 404 (레포를 읽지 않는다).

### `Deploy_Advice`

```json
{
  "tier": "medium",
  "confidence": "medium",
  "cpu": null,
  "memory": null,
  "cost": {
    "monthly_min": 26.79, "monthly_max": 26.79, "currency": "USD", "basis_date": "2026-11-11", "note": "트래픽에 따라 늘어납니다",
    "hourly_usd": 0.0367,
    "components": [
      { "name": "Fargate (vCPU·메모리)", "hourly_usd": 0.0142, "note": "0.25 vCPU / 0.5 GB" },
      { "name": "ALB (고정 시간당)", "hourly_usd": 0.0225, "note": "트래픽에 따른 LCU 요금은 제외" }
    ],
    "not_included": ["트래픽에 따른 LCU 요금 (ALB 사용량)", "데이터 전송 요금 (인터넷으로 나가는 트래픽)", "로그 저장·조회 요금 (CloudWatch Logs)", "ECR 이미지 저장 요금"],
    "arm64_hourly_usd": 0.0338, "spec_label": "0.25 vCPU / 0.5 GB", "spec_is_default": true
  },
  "reasons": ["sqlalchemy, psycopg2-binary 라이브러리를 사용해 중간 사양으로 잡았습니다 (requirements.txt)"],
  "needs": [
    { "kind": "database", "supported": false, "message": "마법사가 아직 만들어 주지 못합니다", "count": null },
    { "kind": "env_vars", "supported": true, "message": null, "count": 3 }
  ],
  "unknowns": ["환경변수 FOO의 종류를 알 수 없습니다"],
  "language": "python",
  "support_level": "official",
  "app_dir": ".",
  "commit_sha": "089917e2486d0e09f188474cb23fe93eec652751",
  "database": "PostgreSQL을 쓰는 앱으로 보여요. RDS PostgreSQL을 만들어요 (db.t4g.micro, 요금은 확인 화면에서 보여드려요, 멈추면 스냅샷만 남아요)",
  "fullstack": {
    "available": true, "reason": null,
    "back_dir": "backend", "back_language": "python", "front_dir": "frontend", "framework": "vite",
    "rewrites": [{ "path": "frontend/src/api/api.jsx", "line": 5, "before": "http://localhost:8081" }],
    "build_vars": ["VITE_API_URL"],
    "proxy": ["/auth"],
    "warnings": ["함께 배포에서는 백엔드의 Dockerfile 을 쓰지 않아요"]
  }
}
```

| 필드 | 값 |
|------|-----|
| `tier` | `small` `medium` `large`. 정적 사이트 → small, 무거운 라이브러리(torch, pandas, puppeteer 등) → large, DB·캐시·워커 라이브러리나 의존성 40개 초과 → medium, 나머지 small (정적 사이트 판정이 먼저) |
| `confidence` | `high` `medium` `low`. 의존성 파일을 못 읽었거나 종류를 모르는 환경변수가 2개 이상이면 low, 1개이거나 실험 지원 언어면 medium, 나머지 high |
| `needs[].kind` | `database` `cache` `worker` `env_vars` `disk_write` `static_site`. `supported: false`는 마법사가 아직 만들어 주지 못하는 것 (`message`로 이유). `env_vars`는 `count`가 있고 1개 이상일 때만 나온다 |
| `database` | 감지한 DB 한 줄(한국어). PostgreSQL 이면 `RDS PostgreSQL을 만들어요 (db.t4g.micro, 요금은 확인 화면에서 보여드려요, ...)` (금액 숫자는 아직 없다), 다른 DB 이거나 연결 정보를 못 찾으면 `DB를 자동으로 만들 수 없어요 - <이유>`, DB 를 안 쓰는 것으로 보이면 `null`. 규칙만 쓴다. (`needs[]` 의 `database` 항목은 이 감지에 맞춘다: PostgreSQL 이면 `supported: true` + `마법사가 PostgreSQL을 만들어 줍니다`, 다른 DB 면 `supported: false` + 같은 이유. 감지 없이 DB 라이브러리만 보이면 기존 `supported: false` 그대로) |
| `fullstack` | 화면 + 백엔드 함께 배포 판정 (M8, 규칙만). 레포의 앱이 하나이거나 판정 자체가 실패하면 `null`. `available: false` 면 `reason` 에 한 줄 이유(파일·줄 포함)가 있고 나머지는 읽은 만큼만 채워진다. `back_dir`·`back_language`·`front_dir`·`framework`(`vite`|`cra`|`next`)는 레포 기준. `rewrites[]` = `/api` 로 바꿀 하드코딩 주소 `{path, line, before}`, `build_vars[]` = 빌드 때 `/api` 를 넣을 변수 이름, `proxy[]` = nginx 가 똑같이 전달할 개발 서버 중계 접두사 (CRA `proxy` 가 있으면 `"package.json 의 proxy"` 한 항목이 더 붙는다), `warnings[]` = 안내. `available: true` 면 위의 `language`·`support_level`·`app_dir`·`needs`·`database` 는 **백엔드 앱**을 화면 폴더 빼고 읽은 값이다. 빌드용 복사본을 못 만들면 분석은 그대로 성공하고 `available: false` 가 된다 |
| `cpu` `memory` | **항상 `null`.** Express Mode가 허용하는 CPU·메모리 조합을 실제 배포로 확인하기 전이다 (결정 D10) |
| `cost` | AWS 공개 가격 파일에서 읽은 단가로 **기본 사양(0.25 vCPU / 0.5 GB)** 의 온디맨드 추정치를 응답 직전에 채운다. 분석 결과 캐시에는 넣지 않고 매 요청마다 다시 계산한다(가격이 바뀌어도 낡은 값이 나가지 않게). `monthly_min` = `monthly_max` = 한 달(730시간) 금액, `hourly_usd` = 시간당, `components[]` = `{name, hourly_usd, note}`(Fargate·ALB), `not_included[]` = 빠진 요금(LCU·데이터 전송·로그·ECR), `arm64_hourly_usd` = ARM64일 때 시간당(가격이 없으면 `null`), `spec_label`·`spec_is_default` = 어떤 사양으로 계산했는지. **가격을 못 얻으면** 숫자와 `basis_date`·`hourly_usd`·`arm64_hourly_usd`·`spec_label`·`spec_is_default`는 `null`, `components`·`not_included`는 `[]`이고 `note`만 채운다 |

### 상태 코드와 `detail`

| 코드 | 언제 | `detail` |
|------|------|----------|
| 400 | 주소 형식이 틀림 | `https://github.com/소유자/레포 형식의 주소만 받습니다.` |
| 400 | 브랜치 형식이 틀림 | `브랜치 이름이 올바르지 않습니다.` |
| 400 | 커밋 조회 실패 | `레포를 조회할 수 없습니다 :<마스킹된 사유>` |
| 400 | 클론 실패 | `레포를 가져올 수 없습니다 :<마스킹된 사유>` |
| 404 | `aws_account_id`·`github_installation_id`가 없거나 남의 것 | `해당 id의 AWS 계정이 없습니다` / `해당 id의 GitHub 설치가 없습니다` |
| 400 | 지원하는 프로젝트가 아님 | `매니페스트 파일을 찾지 못했습니다. 지원하는 형식의 프로젝트가 아닙니다.` |
| 500 | 그 밖의 분석 실패 | `분석 실패 :<마스킹된 사유>` |

`disk_write`는 소스에서 파일을 쓰는 코드 흔적(`open(..., "w")`, `write_text`, `fs.writeFile` 등)을 정규식·AST로 찾는 **추정**이다. 테스트 파일은 건너뛰며, 임시 파일·로그 쓰기를 잘못 잡을 수 있다.

## Pricing (비용 확인 - 백엔드)

AWS 공개 가격 파일(인증 없음)에서 Fargate·ALB 시간당 단가를 읽어 추정한다. 단가는 서버 파일 캐시(`PRICING_CACHE_HOURS`, 기본 24시간)에 두고, 읽기에 실패하면 낡은 캐시를 쓴다. 리전은 서버 설정(`AWS_REGION`)을 따른다. AWS 호출·DB 쓰기는 없다. 금액은 전부 USD 온디맨드 **추정치**다. 사용자 데이터가 없어 소유권 필터는 없고, 인증 켬이면 로그인만 필요하다.

| Method | Endpoint | 설명 | 응답 |
|--------|----------|------|------|
| GET | `/api/pricing/options` | 사양 프리셋 4개와 사용 기간 선택지 | 200 `Pricing_Options` |
| POST | `/api/pricing/estimate` | 사양·사용 시간·최대 작업 수로 비용 추정 | 200 `Cost_Estimate` |

### GET `/api/pricing/options`

```json
{
  "specs": [{ "label": "0.25 vCPU / 0.5 GB", "cpu": "256", "memory": "512", "vcpu": 0.25, "memory_gb": 0.5 }],
  "plans": [{ "label": "4시간", "hours": 4 }, { "label": "하루", "hours": 24 }, { "label": "일주일", "hours": 168 }, { "label": "계속", "hours": null }],
  "max_tasks_cap": 4,
  "scale_metrics": [
    { "value": "AVERAGE_CPU", "label": "CPU 사용률" },
    { "value": "AVERAGE_MEMORY", "label": "메모리 사용률" },
    { "value": "REQUEST_COUNT_PER_TARGET", "label": "요청 수" }
  ]
}
```

`specs`는 항상 4개(0.25/0.5, 0.5/1, 1/2, 2/4 vCPU/GB). `plans`의 마지막 `hours: null`은 "계속"(기간을 정하지 않음). `max_tasks_cap`은 최대 작업 수 상한(`MAX_TASKS_CAP`, 기본 4)이고, `scale_metrics`는 자동 증설 기준 지표 3개(`value`는 AWS 값, `label`은 화면에 보일 이름 — 서버가 한 곳에서 정한다)다.

### POST `/api/pricing/estimate` 본문 `Estimate_Request`

```json
{ "cpu": "1024", "memory": "2048", "planned_hours": 24, "max_tasks": 3 }
```

| 필드 | 타입 | 설명 |
|------|------|------|
| `cpu` `memory` | 글자, 선택 | 둘 다 비우면(생략·`""`·공백만) 기본 사양 — 서버 `.env`의 `ECS_CPU`/`ECS_MEMORY`가 둘 다 있고 프리셋 쌍이면 그 값(`spec_is_default`는 true, `assumptions`에 `.env` 설정이라고 적는다), 아니면 256/512. 값을 주면 `options`의 프리셋 조합이어야 한다. 한쪽만 주면 400 |
| `planned_hours` | 숫자, 선택 | 사용할 시간. 0보다 크고 8760 이하. 주면 `planned_usd`를 채운다 |
| `max_tasks` | 정수, 선택 | 자동 증설 최대 작업 수. 1 이상 `MAX_TASKS_CAP`(기본 4) 이하. 주면 `max_hourly_usd`·`max_monthly_usd`를 채운다 |
| `database` | 불리언, 선택 (기본 `false`) | `true` 면 RDS PostgreSQL(`db.t4g.micro`·단일 AZ·저장소 20GB gp3) 줄 4개를 `components`에 더하고 합계·기간별 금액·`max_*`·`arm64_*`에 켜져 있을 때의 DB 요금을 포함한다. 불리언만 받는다(글자·숫자는 422). RDS 가격 파일(`AmazonRDS`)은 `database=true` 일 때만 읽고(캐시 파일 `pricing-rds-<리전>.json`, `PRICING_CACHE_HOURS`), 못 읽어도 503 이 아니라 DB 줄만 가격 미확인이다 |

### `Cost_Estimate`

```json
{
  "basis_date": "2026-11-11", "region": "ap-northeast-2", "currency": "USD",
  "cpu": "1024", "memory": "2048", "spec_label": "1 vCPU / 2 GB", "spec_is_default": false,
  "components": [{ "name": "Fargate (vCPU·메모리)", "hourly_usd": 0.0568, "note": "1 vCPU / 2 GB" }, { "name": "ALB (고정 시간당)", "hourly_usd": 0.0225, "note": "트래픽에 따른 LCU 요금은 제외" }],
  "hourly_usd": 0.0793,
  "periods": [{ "label": "1시간", "hours": 1, "usd": 0.08 }, { "label": "1일", "hours": 24, "usd": 1.9 }, { "label": "1주", "hours": 168, "usd": 13.32 }, { "label": "한 달", "hours": 730, "usd": 57.87 }],
  "planned_hours": 24, "planned_usd": 1.9,
  "max_tasks": 3, "max_hourly_usd": 0.1928, "max_monthly_usd": 140.77,
  "arm64_hourly_usd": 0.0678, "arm64_saving_percent": 14.5,
  "assumptions": ["금액은 AWS 가격 목록(2026-11-11 기준)의 온디맨드 USD 추정치입니다"],
  "not_included": ["트래픽에 따른 LCU 요금 (ALB 사용량)"]
}
```

`planned_*`·`max_*`는 해당 입력이 없으면 `null`. `arm64_*`는 ARM64 단가가 없으면 `null`. 한 달은 730시간. 서비스마다 ALB가 하나씩 생긴다고 보고 계산한다(가장 비싼 경우).

`components[]` 항목의 필드: `hourly_usd`(가격을 모르면 **`null`**, 0 이 아니다), `monthly_usd`(DB 줄만 채움, 아니면 `null`), `stopped_only`(멈춰 있는 동안만 나가는 줄이면 `true` - 켜져 있을 때의 합계·기간별 금액에 넣지 않는다), `note`. `total_is_partial`(기본 `false`)은 가격 미확인 줄 때문에 합계가 부분 합계이면 `true`. `stopped_monthly_usd`(기본 `null`)는 `database=true` 이고 스냅샷 가격을 알 때만 채우는, 멈춰 있는 동안의 월 금액(스냅샷 20GB 상한 + 비밀 $0.40)이다.

`database=true` 일 때 `components` 뒤에 붙는 줄(이 이름 그대로): `RDS (PostgreSQL)`(시간당 단가 x 730), `RDS 저장소`(GB-월 x 20), `DB 스냅샷(멈춤 중)`(`stopped_only: true`, 크기를 저장소와 같은 20GB로 본 **상한**), `비밀 저장(Secrets Manager)`(월 $0.40 고정 상수, 가격 파일을 읽지 않는다). 멈춰 있는 동안의 금액(스냅샷 + 비밀, 인스턴스·저장소 없음)은 `stopped_monthly_usd` 필드와 같은 값을 적은 `assumptions` 의 `멈춰 있는 동안(...)` 문장에 있다. 가격 파일에 RDS 인스턴스·저장소 항목이 없으면 그 줄은 `hourly_usd: null`·`note: "가격 미확인 ..."` 이고 `total_is_partial: true` 이며 합계에는 알고 있는 값만 들어간다. 스냅샷 항목만 없으면 합계는 그대로 완전하고 `stopped_monthly_usd` 는 `null`, `assumptions` 의 멈춤 문장만 `스냅샷 가격 미확인` 이다.

### 상태 코드와 `detail`

| 코드 | 언제 | `detail` |
|------|------|----------|
| 400 | 프리셋이 아니거나 한쪽만 줌 | `지원하지 않는 사양입니다. CPU와 메모리를 정해진 사양 중에서 함께 골라 주세요` |
| 400 | `planned_hours`가 숫자가 아니거나(NaN·무한대) 0 이하 또는 8760 초과 | `사용 시간이 올바른 숫자가 아닙니다` / `사용 시간은 0보다 크고 8760시간(1년) 이하여야 합니다` |
| 400 | `max_tasks`가 범위 밖 | `최대 작업 수는 1 이상 {상한} 이하여야 합니다 (요금이 크게 늘지 않도록 정한 상한)` |
| 422 | JSON 타입이 틀림 (`max_tasks`가 불리언·소수·글자, `planned_hours`가 불리언·글자, `cpu`가 숫자 등) | FastAPI 기본 검증 오류 목록 |
| 503 | 가격 파일을 못 읽고 쓸 캐시도 없음 | `가격 정보를 가져오지 못했습니다. 잠시 뒤 다시 시도하세요` |

## Accounts (M6 - 진행 중)

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/accounts/connections` | 전 연결 블록 조회 (블록 = AWS 계정 하나 + GitHub 설치 하나). 블록이 하나도 없는데 AWS 계정만 있으면 여기서 블록이 생긴다. 블록이 있을 때 어느 블록에도 안 이어진 계정은 그대로 둔다(`GET /aws`에 보이고 블록에서 고를 수 있다) | 200 `Connection_Read[]` |
| POST | `/api/accounts/connections` | 빈 블록 생성 (`{label}`) | 201 `Connection_Read` |
| POST | `/api/accounts/connections/{c_id}/aws` | 블록의 AWS 연결 시작 - 블록 이름으로 계정을 만들어 잇고 external_id 발급. 이미 있으면 409 | 201 `Aws_Account_Setup` |
| PATCH | `/api/accounts/connections/{c_id}` | 블록에 이미 연결한 AWS 계정(`{aws_account_id}`)·GitHub 설치(`{github_installation_id}`)를 잇거나 뗀다(`null`). 보내지 않은 쪽은 그대로. 여러 블록이 같은 계정·설치를 가리킬 수 있다. 없는 id는 404 | 200 `Connection_Read` |
| DELETE | `/api/accounts/connections/{c_id}` | 블록 삭제 - 그 블록의 AWS 계정 연결도 삭제(다른 블록이 같이 쓰는 계정은 남긴다), GitHub 설치는 남긴다. 켬 모드에서 그 계정에 리소스가 남은 배포가 있으면 `DELETE /aws/{a_id}` 와 같은 409 (블록도 남는다). 계정 연결을 같이 지웠고 남은 DB 자원이 있으면 응답에 `leftover_database_resources` 를 그대로 싣는다 (없으면 `[]`) | 200 `dict` |
| POST | `/api/accounts/aws` | AWS 계정 연결 시작 - external_id 발급 (화면은 블록 경로를 쓴다). 서버 자신의 AWS 자격이 끊기면(aws login 만료 등) 503 + 사용자용 문장 | 201 `Aws_Account_Setup` / 503 |
| GET | `/api/accounts/aws` | 전 AWS 계정 조회 | 200 `Aws_Account_Read[]` |
| GET | `/api/accounts/server-aws` | 이 사용자가 서버의 AWS 계정으로 연결 없이 배포해도 되는가 (`users.server_aws_allowed`). 끔 모드는 항상 `true`. 로그인(또는 개인 토큰) 필요 - 토큰 없으면 401. 새 배포 폼·MCP 가 "연결 없음" 선택지를 미리 막는 데 쓴다 | 200 `{"allowed": bool}` |
| GET | `/api/accounts/aws/template` | CloudFormation 템플릿 다운로드 | 200 yaml 파일 |
| GET | `/api/accounts/aws/{a_id}` | 특정 AWS 계정 조회 | 200 `Aws_Account_Read` |
| PATCH | `/api/accounts/aws/{a_id}/role-arn` | 역할 ARN 등록 + 검증 (`sts:AssumeRole`). assume 실패는 400 `AWS 역할을 확인하지 못했습니다 :…`(`invalid`). 접근 거부(`AccessDenied`)면 문구 끝에 원인 후보(신뢰 계정 TrustedAwsAccountId · ExternalId · 번호/스택 상태) 안내가 붙는다. **켬 모드는 assume 이 된 뒤 관문 둘을 더 통과해야 `verified`** (끔 모드는 지금과 같다 - 관문 없음): (a) 역할의 계정 id 가 서버 자신의 AWS 계정과 같으면 `users.server_aws_allowed` 가 참인 사용자만. 아니면 400 `이 역할은 서버 자신의 AWS 계정에 있어 연결할 수 없습니다 …` (b) 틀린 ExternalId(난수)로 한 번 더 assume - **성공하면** 역할이 ExternalId 를 안 본다는 뜻이라 400 `이 역할은 ExternalId 를 요구하지 않아 연결할 수 없습니다. 역할의 신뢰 정책(Trust policy)이 sts:ExternalId 조건으로 … 템플릿으로 만든 역할을 쓰세요`. 두 거절 모두 이 역할을 **저장하지 않는다**: 계정에 역할이 없거나 거절된 ARN 이 저장된 것과 같을 때(`reverify`)만 `status=invalid`·`last_error` 를 적고(저장된 역할은 멈춤·삭제를 위해 남는다), 이미 잘 연결된 다른 ARN 이 있으면 그것을 건드리지 않고 400 만 돌려준다. **첫 assume 실패도 같다**: 켬 모드에서 `AccessDenied`·형식 오류(STS 가 돌려주는 `ValidationError` 포함)면 400 `AWS 역할을 확인하지 못했습니다 :…`(같은 기록 규칙), 스로틀·만료·5xx 같은 확정 아닌 오류면 503 `역할을 확인하는 중 AWS 가 일시적으로 응답하지 못했습니다…` 이고 아무것도 저장하지 않는다(끔 모드는 옛 동작 그대로: 붙인 ARN 을 `invalid` 로 저장하고 400). 서버 계정 조회 실패, 시험 assume 의 `AccessDenied` 아닌 오류도 503 `서버 AWS 계정을 확인하지 못해…` / `역할이 ExternalId 를 요구하는지 확인하지 못해…` - 닫힌 실패이고 저장된 상태는 바꾸지 않는다. **켬 모드는 `verified` 가 아닌 계정을 새 작업에 쓰지 않는다**: `POST /api/deploys`(400)·`redeploy`·`start`·`env/continue`(409)는 `이 AWS 계정 연결이 확인되지 않은 상태입니다 …`, 파이프라인의 세션·역할 ARN 도 같은 이유로 거절. 자동 복구(재시작·롤백)와 증거 수집, 템플릿 상태·템플릿 파일 정리(`template-status`·`template-cleanup`)도 `verified` 가 아닌 계정은 같은 문구로 거절한다(복구·증거 수집은 못 쓴다는 기록만 남기고 넘어간다). 멈춤·삭제·작업 종료(와 그 미리보기)는 전에 확인된 적(`last_verified_at`)이 있고 역할이 남은 계정에 한해 계속 된다. 이 예외는 이전 버전의 실패 분기가 남긴 옛 행에는 넓다 - 검증을 거치지 않은 `role_arn` 이 `last_verified_at` 과 함께 남은 행은 멈춤·삭제에 쓰일 수 있다(`docs/architecture.md` 참고). 이유: 서버 자격증명으로 assume 되는 역할을 사용자 배포에 쓰면 서버 계정 허락 플래그를 우회한다 **시도 제한 (2026-11-29)**: 역할 ARN 이 `arn:aws:iam::<12자리>:role/…` 모양이면 거기서 계정 번호를 꺼내 `POST …/connect` 와 **같은 사용자별 시도 제한**(서로 다른 번호 10개/시간, 기록도 공유)을 건다 - 소유 404 다음, `sts:AssumeRole` 전에 429 (`Retry-After`, 한국어 문구, 번호·ExternalId 없음). 같은 번호 반복은 세지 않는다. 번호를 꺼낼 수 없는 모양이면 제한 없이 예전 그대로(검증에서 400). `POST …/reverify`(저장된 역할 재확인)는 제한하지 않는다 | 200 `Aws_Account_Read` · 429 |
| POST | `/api/accounts/aws/lookup` | **같은 계정 번호로 이미 연결한 내 계정 찾기** (2026-11-29, 소유자 결정: 막지 않고 안내만). 본문 `{"aws_account_id": "<12자리 숫자>"}` (아니면 422, 로그인 안 했으면 401). 현재 사용자 **자기** 행(`u_id`)만 본다 - 끔 모드는 주인 없는 행(`u_id` 가 비어 있는 것)만 - 남의 계정은 같은 번호여도 `null`. `aws_account_id` 는 암호화 열이라 읽은 뒤 파이썬에서 비교하고, 값이 비어 있어도 저장된 역할 ARN(`arn:aws:iam::<번호>:role/…`)에서 번호를 꺼내 본다(그래서 번호도 ARN 도 없는 `pending` 행은 세지 않는다). 여럿이면 `verified` 먼저, 그다음 최신. 이유: IAM 역할 이름이 계정 전체에서 하나로 정해져 있어 같은 번호로 새 스택을 만들 수 없고, 기존 스택을 새 ExternalId 로 업데이트하면 **기존 연결이 끊어진다** - 화면이 시작 전에 알린다. AWS 를 부르지 않는다. 끔 모드는 주인 없는 행만 보므로 계정 목록(`GET /aws`, 끔 모드에서는 전부)보다 좁다. 해독되지 않는 행(키가 바뀜·손상·암호화 전 평문)은 500 이 아니라 그 행만 건너뛴다(오류 문구는 싣지 않는다). **속도 제한은 일부러 두지 않는다**(호출자 자기 행만 읽고 AWS 를 부르지 않아 시도 제한으로 막을 위험이 없다). 응답에 번호·역할 ARN·ExternalId 는 없다 | 200 `Aws_Account_Lookup_Read` (`{"existing": null | {a_id, label, status}}`) |
| POST | `/api/accounts/aws/{a_id}/connect` | **계정 번호로 연결 확인** (퀵 생성 뒤). 본문 `{"aws_account_id": "<12자리 숫자>"}` (번호가 있는데 모양이 틀리면 422). **번호를 비우거나(`null`·`{}`) 생략하면** 스택의 콜백이 알려 준 번호를 쓴다 - 아직 안 왔으면 AWS 를 부르지 않고 `pending` 행을 200 으로 돌려준다(소유 404 는 그대로). 서버가 `arn:aws:iam::<번호>:role/DeployWizardCrossAccountRole` 을 만들어 `PATCH …/role-arn` 과 **같은 검증**을 한다(소유 404 - AWS 호출 전, 켬 모드 관문, 확정 거절 400, 일시 오류 503, 모두 위와 같은 기록 규칙). 다른 점 하나: 첫 `sts:AssumeRole` 이 `AccessDenied`/`AccessDeniedException` 이면(스택이 아직 안 만들어졌거나 번호가 틀림) **아무것도 기록하지 않고** 지금 행(`pending`)을 200 으로 그대로 돌려준다 - 화면이 5초마다 다시 부른다. 이 지름길은 저장된 역할(`role_arn`)이 아직 없는 행에만 쓴다 - 이미 역할이 저장된(`verified` 포함) 행의 AccessDenied 는 `PATCH …/role-arn` 과 똑같이 처리한다(400, 같은 ARN 이면 `invalid` 기록, 다른 ARN 이면 잘 연결된 역할을 건드리지 않음). 성공하면 `verified`. 응답·로그·오류에 ExternalId 는 없다. **시도 제한 (2026-11-29)**: 사용자마다 **서로 다른 계정 번호를 1시간에 10개까지**만 시도할 수 있다(끔 모드는 사용자 `null` 하나로 센다). 같은 번호를 되풀이해 부르는 것(5초 폴링)은 한 번으로 세고, 이미 받아들인 번호는 다 찬 뒤에도 계속 된다(마지막으로 부른 때부터 1시간 유지). 11번째 새 번호는 **429**(`Retry-After` 초 단위, 한국어 문구에 번호·ExternalId 없음)이고 **AWS(STS)를 부르지 않으며 그 시도는 기록하지 않는다**. 검사 순서: 본문 422 → 소유 404 → 시도 제한 429 → AWS (남의 `a_id`·없는 `a_id` 는 제한을 쓰지 않는다). `PATCH …/role-arn` 과 같은 기록을 쓴다. 거절·일시 오류(400/503)도 AWS 를 불렀으니 시도로 센다. 기록은 이 프로세스의 메모리에만 있다(`features/accounts/limiter.py`, 사용자 5000명·사용자당 번호 10개 상한, 오래 안 쓴 사용자부터 버림) - 서버가 여러 프로세스면 프로세스마다 따로 세고(최대 프로세스 수 x 10), 재시작하면 비워진다 | 200 `Aws_Account_Read` · 429 |
| POST | `/api/accounts/aws/callback` | **스택의 함수가 계정 번호를 알림** (인증 없음 - `PUBLIC_PATHS`). 본문 `{"setup_id": <a_id>, "external_id": "…", "account_id": "<12자리>"}`. 항상 **204**(틀린 ExternalId·없는 진행 번호·잘못된 본문·기능 꺼짐 모두 같아서 존재를 알려 주지 않는다). ExternalId 가 맞고 아직 역할을 안 붙인 등록이면 번호를 **힌트로 메모리에 1시간** 보관할 뿐 연결하지 않는다(연결은 번호 없는 `connect` 가 역할을 assume 해 본 뒤에만). 본문 1KB 초과 413, 호출 제한 주소별 분당 30회·진행 번호별 분당 5회(429). `AWS_CALLBACK_URL` 이 비면 보관하지 않는다. 설계: [`superpowers/specs/2026-12-20-stack-callback-design.md`](./superpowers/specs/2026-12-20-stack-callback-design.md) |
| POST | `/api/accounts/aws/{a_id}/reverify` | 저장된 role_arn 으로 다시 검증 - 위 role-arn 과 같은 검증·관문·400/503 (역할이 비어 있으면 400 `아직 등록된 역할 ARN이 없습니다`) | 200 `Aws_Account_Read` |
| GET | `/api/accounts/aws/{a_id}/template-status` | 사용자 계정 스택의 템플릿 버전(위임 역할의 `template-version` 태그)과 최신 버전 비교. 역할 미등록·조회 실패 400 | 200 `Aws_Account_Template_Status` |
| DELETE | `/api/accounts/aws/{a_id}/template-files` | 사용자 계정 S3(`cf-templates-*`)에 남은 `deploy_wizard_role.yaml`만 삭제. 역할 미등록 400, 역할에 권한 없음(옛 템플릿 스택) 403 | 200 `{message, deleted}` |
| DELETE | `/api/accounts/aws/{a_id}` | 연결 삭제 (쓰던 배포는 연결만 해제, `aws_binding` 은 `account` 로 남는다). **켬 모드에서 그 계정을 쓰는 (`deleted` 가 아닌) 배포에 `service_arn` 또는 `repository_name` 이 남아 있으면 409** `이 AWS 계정을 쓰는 배포에 아직 AWS 리소스(서비스·이미지)가 남아 있습니다. 배포를 먼저 삭제한 뒤 연결을 해제하세요` (끊으면 우리가 그 리소스를 내릴 수 없어 요금이 계속 나간다 - 소유자 결정 D5). 끔 모드는 지금처럼. **남은 DB 자원은 막지 않고 알린다**: 응답 `{"message", "leftover_database_resources": [...]}` - 그 계정을 쓰던 배포의 DB 기록 중 `DELETE /api/me` 와 같은 규칙으로 고른 줄 (비어 있으면 `[]`, 있으면 `message` 가 안내로 바뀐다) | 200 `dict` |
| GET | `/api/accounts/github/install-url` | GitHub App 설치 시작 주소. GitHub 주소가 아니라 **우리 서버의 상대 주소 `/api/accounts/github/start?t=<티켓>`** 을 준다(티켓 = HS256 JWT, `typ="gh_ticket"`, `u`=현재 사용자(끔 모드 `null`), `c`=`?c_id=`(없으면 `null`), 5분, nonce 는 싣지 않는다). 클라이언트는 이 주소를 설치를 마칠 브라우저로 열기만 한다(웹은 같은 창 이동, 앱은 API 주소를 붙여 시스템 브라우저로) - 응답을 받는 브라우저가 nonce 쿠키를 가져야 하기 때문이다(D7). 서명 키(티켓·`state` 공통)는 `AUTH_JWT_KEY`, 없으면(끔 모드) `SECRET_KEY`에서 HMAC-SHA256(용도 이름 `deploy-wizard:github-install-state`)으로 파생한 키 — 새 환경변수 없이 동작. 둘 다 없으면 503. 남의 `c_id` 404. 운영자가 앱을 등록하지 않았으면(`GITHUB_APP_SLUG` 없음) 503. **켬 모드에서 `GITHUB_APP_CLIENT_ID`·`GITHUB_APP_CLIENT_SECRET` 가 없으면 503** `GitHub 연결 확인 설정이 없습니다. 서비스 운영자가 GitHub App 의 Client ID·Client secret 을 서버 .env 의 GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET 에 넣어야 합니다.` (끔 모드는 필요 없다) | 200 `{"url": str}` |
| GET | `/api/accounts/github/start` | **설치 시작** (공개, 쿼리 `t`=install-url 이 준 티켓). 티켓 서명·만료·종류(`gh_ticket`)를 확인하고(켬 모드는 `u` 가 지금 active 사용자인지·`GITHUB_APP_SLUG`·GitHub 인증 설정도 다시 본다), 새 nonce(`secrets.token_urlsafe(32)`)를 만들어 쿠키 `dw_gh_nonce`(HttpOnly, SameSite=Lax, Path=`/api/accounts/github`, Max-Age=900, Secure 는 `AUTH_COOKIE_SECURE`)로 굽고 `gh_state`(`typ="gh_state"`, `u`·`c`, **`nh`=nonce 의 HMAC-SHA256 해시 앞 32자(원문은 싣지 않는다)**, 15분)를 붙인 `https://github.com/apps/<slug>/installations/new?state=…` 로 302. 티켓은 5분 안에 다시 열 수 있고 열 때마다 새 nonce 가 구워진다(이전 쿠키를 덮어쓴다). 티켓 불량·만료·종류 다름·설정 없음·그 사이 탈퇴한 사용자 -> 쿠키 없이 `/accounts?connected=github_error`(이유를 가리지 않는다). 이 레그는 GitHub 를 부르지 않는다. 응답은 본문 없음, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. 티켓·nonce 는 로그·오류·Set-Cookie 외 응답에 싣지 않고 접근 로그는 쿼리를 지운다 | 302 → GitHub 설치 화면 / `/accounts?connected=github_error` |
| GET | `/api/accounts/github/callback` | GitHub 설치 콜백 = **Setup URL 레그** (공개, `installation_id`·`state`·`setup_action` 쿼리, `installation_id` 는 없어도 받아 `github_error` 로 돌린다). **`state` 가 있으면(두 모드 모두) 먼저 `dw_gh_nonce` 쿠키를 해시해 `state` 의 `nh` 와 상수 시간으로 비교한다 - 쿠키가 없거나 다르거나 `nh` 가 없으면(옛 형식) 저장·GitHub 호출 없이 `github_error`.** **끔 모드: 지금과 같다** - `state` 서명·만료·종류를 확인해 설치를 `u`에게 저장하고 `c`가 그 사용자 블록이면 잇는다(`claim_verified_at` 은 NULL, `code` 는 무시). **켬 모드: 저장하지 않는다.** `state`(`gh_state`) 확인 → `setup_action=request`(조직 관리자 승인 대기)면 `github_requested` → `installation_id` 없음 `github_error`, `GITHUB_APP_CLIENT_ID`·`SECRET` 없음 `github_unverified` → 이미 남의 설치면 `github_taken`(GitHub 를 부르기 전) → 아니면 `installation_id` 를 `u`·`c` 에 묶은 새 서명 `state`(HS256 JWT, `typ="gh_claim"`, `u`·`c`·`i`·`nh`(`gh_state` 의 것을 그대로 잇는다), 15분, `gh_state` 와 같은 키)를 만들어 **GitHub `https://github.com/login/oauth/authorize?client_id=…&state=…`(+설정에 `GITHUB_APP_OAUTH_REDIRECT_URI` 가 있으면 `redirect_uri`)로 리다이렉트**한다(이 레그는 GitHub 를 부르지 않는다). 아래는 끔 모드 기준 설명이다. 서명 불량·만료·옛 숫자 형식 `state` → 저장 없이 `/accounts?connected=github_error`. 이미 다른 사용자(또는 주인 없는 옛 설치)의 `installation_id`면 바꾸지 않고 `/accounts?connected=github_taken`(GitHub 조회 전). 같은 새 `installation_id`를 두 콜백이 동시에 처음 저장하려 해도 500 이 아니다 - 진 쪽은 유일 제약에 걸리면 되돌리고 다시 읽어, 같은 사용자면 `github`, 다른 사용자면 `github_taken`. `state` 없음은 끔 모드에서만 받는다(GitHub 쪽에서 설치를 바꾸고 돌아온 경우, 블록 없이 저장); 켬 모드는 `github_error` - 단 `setup_action=update`(GitHub 가 설치 변경 뒤 돌려보낸 요청)면 오류 없이 아무것도 저장하지 않고 `/accounts` 로 보낸다. GitHub 연결에는 `AUTH_ENABLED=false` 에서도 `SECRET_KEY` 또는 `AUTH_JWT_KEY` 가 필요하다(없으면 install-url 이 503). 우리 화면으로 가는 리다이렉트 주소에 `state`·`code`·토큰을 싣지 않는다 (GitHub authorize 로 가는 주소의 `gh_claim` `state` 만 예외). authorize 로 가는 중간 응답이 아닌 모든 응답은 `dw_gh_nonce` 쿠키를 지운다(같은 경로·속성, Max-Age=0); 응답에 `Cache-Control: no-store`·`Referrer-Policy: no-referrer` | 302 → `/accounts?connected=github` (끔 모드) / GitHub authorize (켬 모드) |
| GET | `/api/accounts/github/oauth-callback` | **GitHub 사용자 인증 콜백 = OAuth Callback URL 레그** (공개, 쿼리 `code`·`state`; 쿼리의 `installation_id` 는 받지도 않는다). 켬 모드에서만 일한다 - **끔 모드는 아무것도 하지 않고** `github_error`, GitHub 호출 0번. 순서: `gh_claim` `state`(서명·만료·종류·`u`·`i` 정수·`nh` 모양) 확인, 아니면 `github_error`(호출 0번) → `dw_gh_nonce` 쿠키가 `nh` 와 안 맞으면(없음 포함, 상수 시간 비교) `github_error`(호출 0번) → `u` 가 지금 active 사용자가 아니면(그 사이 탈퇴·삭제) `github_error`(호출 0번) → `code` 없음(사용자가 승인을 거절한 경우 포함)·Client ID/secret 없음 `github_unverified` → 이미 남의 설치(`i`)면 `github_taken`(GitHub 호출 0번) → `code` 를 사용자 토큰으로 교환(한 번만, 재시도 없음) → `GET /user/installations` 로 사용자가 접근할 수 있는 이 앱의 설치 목록(100개씩 최대 10쪽) → **`state` 의 `i` 가 목록에 있을 때만** 앱 설치 정보를 조회해 `i` 를 `u` 에게 저장(`github_installations.claim_verified_at`=지금)하고 `c` 가 그 사용자 블록이면 잇는다 → `github`. 교환 실패·목록 실패·목록에 없음 → 저장 없이 `github_unverified`(500 아님). 확인 뒤 앱 설치 조회·저장이 실패해도 JSON 500 이 아니라 `github_error`(저장 없음). 토큰은 메모리에서만 쓰고 교환에 성공했다면 어떤 결과든 `finally` 에서 `DELETE /applications/{client_id}/token` 으로 폐기한다(실패해도 무시). 같은 `gh_claim` `state` 는 15분 안에 새 `code` 와 함께 다시 쓸 수 있고 같은 사용자에게 같은 행을 다시 확인하는 것이라 해가 없다. **한계**: 목록에 있다는 것은 "이 사용자에게 그 설치의 접근 권한이 있다"이지 "설치한 사람"의 증명이 아니다(`docs/github-notes.md` G4c). 서명 `state` 가 `installation_id` 를 이 사용자(`u`)에게 묶어 두는 것이 추가 장치다. 또 OAuth 콜백은 브라우저 리다이렉트라 로그인 토큰이 없고 서명 `state` 는 가진 사람이 쓰는 토큰이다 - 그래서 `state` 를 시작한 브라우저의 쿠키 nonce 에 묶었다(D7, 위 `/start`): 공격자(허락된 로그인 사용자)가 자기 브라우저로 만든 authorize 주소나 훔친 `state` 를 피해자가 열어도 피해자의 브라우저에는 그 nonce 쿠키가 없어 저장되지 않는다(예전에는 이미 앱을 승인한 피해자가 열기만 해도 그 사람이 접근할 수 있는 설치의 비공개 레포 읽기 권한이 공격자에게 묶일 수 있었다 - 우리 서비스에서 지금 아무도 연결하지 않은 설치뿐, 연결했다가 끊은 설치 포함). **남는 한계**: 쿠키는 브라우저당 하나(설치를 연달아 두 번 시작하면 나중 것만 통한다), `/start` 를 연 호스트가 GitHub App 의 Setup URL·Callback URL 호스트와 같아야 쿠키가 간다, 공격자가 자기 `/start` 주소를 피해자가 열고 GitHub 설치 화면에서 설치·저장까지 직접 하게 만드는 경우는 남는다. **쿠키가 GitHub 의 리다이렉트 요청에 실리는지를 포함해 실제 GitHub 로 확인하지 않았다(P4).** GitHub 의 거절 쿼리(G10c)·`setup_action` 값(G6)·Setup URL 의 `state` 반환(G2) 은 `docs/github-notes.md` 에서 확인 안 됨 - 모두 `github_unverified`/`github_error` 로 닫힌다 | 302 → `/accounts?connected=github` / `github_unverified` / `github_taken` / `github_error` |
| GET | `/api/accounts/github/{g_id}/check` | 연결 확인 - 설치 토큰을 실제로 받아 접근 가능한 레포 수·이름(앞 5개). 끊겼으면 400 | 200 `Github_Installation_Check` |
| GET | `/api/accounts/github/{g_id}/repositories` | 설치가 읽을 수 있는 레포 전부 (`full_name`, `html_url`, `private`, `default_branch`) - 새 배포 폼의 주소 목록. 100개씩 최대 1000개. 끊겼으면 400 | 200 `Github_Repository_Read[]` |
| GET | `/api/accounts/github` | 전 GitHub 설치 조회 | 200 `Github_Installation_Read[]` |
| DELETE | `/api/accounts/github/{g_id}` | 연결 삭제 (앱 설치 자체는 안 지운다 - github.com에서 직접) | 200 `dict` |

### `Aws_Account_Setup` (POST 응답 - 이때만 평문 external_id 를 보여준다)
```json
{ "a_id": 1, "label": "운영 계정", "external_id": "…", "our_account_id": "111111111111", "template_download_url": "/api/accounts/aws/template",
  "stack_create_url": "https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create",
  "auto_connect": false,
  "quick_create_url": "https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create/review?templateURL=…&stackName=deploy-wizard&param_TrustedAwsAccountId=111111111111&param_ExternalId=…" }
```
`quick_create_url` - CloudFormation 퀵 생성 링크(템플릿 주소·스택 이름 `deploy-wizard`·두 파라미터를 미리 채운 스택 생성 확인 화면, 값은 모두 URL 인코딩). 서버에 `AWS_TEMPLATE_URL`(https 이고 호스트가 `.amazonaws.com` 인 S3 주소, `scripts/publish_template.py` 가 출력)이 없거나 그 조건에 안 맞으면 `null` - 그러면 화면은 지금의 수동 안내(템플릿 다운로드 + ARN 붙여넣기)만 쓴다. 주소에 ExternalId 가 들어 있어 **이 POST 응답에서만** 보여주고(이후 조회·로그에는 없다) 화면은 열기만 하고 접근성 라벨에 넣지 않는다. 링크로는 IAM 승인 체크를 미리 할 수 없어 사용자가 직접 체크한다.

`auto_connect` - `AWS_CALLBACK_URL` 이 맞고 퀵 링크가 있을 때만 `true`. 이때 링크에 `param_CallbackUrl`·`param_SetupId` 가 더 실리고(템플릿 v9), 화면은 번호 입력을 예비로 접는다.

### `Connection_Read`
```json
{ "c_id": 1, "label": "test", "aws": { "a_id": 1, "status": "verified", "…": "Aws_Account_Read" }, "github": { "g_id": 1, "account_login": "kjfcvx12", "…": "Github_Installation_Read" } }
```
`aws`·`github`는 아직 연결 전이면 `null`.

### `Github_Installation_Check`
```json
{ "g_id": 1, "account_login": "kjfcvx12", "repository_selection": "selected", "repository_count": 1, "repositories": ["kjfcvx12/CARD-N"] }
```

### `Aws_Account_Template_Status`
```json
{ "a_id": 1, "current_version": 0, "latest_version": 2, "update_needed": true, "template_file_count": 0,
  "template_download_url": "/api/accounts/aws/template",
  "stack_list_url": "https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks" }
```
`current_version` 0 = 버전 태그가 없거나 읽을 권한이 없는 옛 템플릿. `template_file_count` = 사용자 계정 S3에 남은 업로드 사본 수(버전 2 미만이거나 못 세면 0).

### `Aws_Account_Read` (external_id 는 절대 포함하지 않는다)
```json
{
  "a_id": 1, "label": "운영 계정",
  "role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole",
  "aws_account_id": "222222222222", "region": null,
  "status": "verified", "last_verified_at": "2026-09-22T...", "last_error": null,
  "created_at": "...", "updated_at": "..."
}
```
`status`: `pending`(역할 ARN 대기) `verified`(AssumeRole 성공) `invalid`(마지막 시도 실패, `last_error` 참고).

### `Github_Installation_Read`
```json
{
  "g_id": 1, "installation_id": 555, "account_login": "kjfcvx12", "account_type": "User",
  "repository_selection": "selected", "status": "active",
  "created_at": "...", "updated_at": "..."
}
```
`status`: `active` `suspended` `revoked`(다음 토큰 발급 시도가 실패하면 갱신). 설치 액세스 토큰은 저장하지 않는다 - 클론 직전에 매번 새로 발급.

## Watches (M6 - 코드 완료, 실제 GitHub App 미검증)

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| POST | `/api/watches/webhook` | GitHub 웹훅 수신 (`X-Hub-Signature-256`, `X-GitHub-Event` 헤더) | 200 `Watch_Ack` |

문서에는 안 올린다(`include_in_schema=False`) - GitHub이 직접 부르는 내부용. `/docs`에 안 뜬다.

### `Watch_Ack`
```json
{ "matched": 1, "debounced": 1 }
```
`matched`: 이 push의 레포+브랜치와 일치하는 배포 수. `debounced`: 그중 `auto_redeploy`가 켜져 있어 디바운스(`WATCH_DEBOUNCE_SECONDS`, 기본 30초) 예약된 수 - 나머지(`matched - debounced`)는 "새 커밋 있음" 표시만 되고 자동 배포되지 않는다.

서명이 안 맞거나(`GITHUB_WEBHOOK_SECRET` 미설정 포함) `push` 이벤트가 아니면 각각 401 또는 `{"matched": 0, "debounced": 0}`.

폴링(`Watch_Service.services_watch_poll_loop`, `WATCH_POLL_SECONDS` 기본 3600초)은 API가 없다 - `main.py` 백그라운드 태스크로만 돈다.

## Incidents (D1 - 장애 감지·원인 설명·자동 복구 기록, 조회만)

서버가 만들고 닫는다. 사용자가 만들거나 지우는 API는 없다. 모든 시간은 UTC. 실제 AWS·SMTP·Expo 에는 아직 돌려 보지 않았다 (`docs/worklog/2026-11-10.md`). 설계는 `docs/app-web/04-api-spec.md` §3.

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/incidents?status=&d_id=&after=` | 인시던트 목록, 최신순 100건 | 200 `Incident_Read[]` |
| GET | `/api/incidents/{i_id}` | 한 건과 복구 시도 이력 | 200 `Incident_Detail` |
| GET | `/api/deploys/{d_id}/incidents?after=` | 한 배포의 인시던트들, 최신순 100건 | 200 `Incident_Read[]` |

- `status`는 `open` `recovering` `resolved` `needs_action` 중 하나 (그 밖의 값은 400). `d_id`는 선택 필터. `after`는 `i_id` 커서(1 이상, 아니면 422) - 그보다 오래된(`i_id`가 작은) 것부터 최신순으로 100건.
- `/api/deploys/{d_id}/incidents` 는 인시던트 라우터(`features/incidents/router.py`)가 받는다. 없는 배포(삭제된 배포 포함)는 404 `해당 id의 배포가 없습니다`. 없는 `i_id`는 404 `해당 id의 인시던트가 없습니다`.
- 인증 켬: 목록은 내 배포의 인시던트만 (`incidents`에는 주인 열이 없고 `deploys.u_id`로 거른다). 남의 배포의 `d_id`·`i_id`는 404 (`d_id` 필터는 빈 목록).

### 인시던트가 열리고 닫히는 때

- 헬스 감시가 `running` 배포의 점검 결과를 저장한 직후 훅이 불린다. **마지막 성공 이후 연속 실패가 `HEALTH_FAILURE_THRESHOLD`(기본 3)번이 되면** `open` 인시던트를 만든다. 끝나지 않은(`open`·`recovering`·`needs_action`) 인시던트가 이미 있으면 새로 만들지 않는다 (배포마다 하나).
- `kind`: 새 버전 배포 후 `NEW_RELEASE_WINDOW_SECONDS`(기본 900초) 안이고 되돌릴 이전 릴리스가 있으면 `bad_release`, 최근 실패가 모두 연결 거부면 `crash_loop`, 그 밖에는 `unhealthy`.
- 원인 수집·설명·알림은 백그라운드 태스크가 한다 (모니터를 붙잡지 않는다). 서비스 상태 조회(`describe`, 읽기 전용)와 최근 헬스체크 5줄을 마스킹해 `evidence`(4000자 이하)에 저장하고, 규칙 표로 `explain`을 만든다. 규칙에 없으면 `source: "none"` 기본 안내. 처리 중 오류가 나면 `needs_action`으로 돌리고 마스킹한 오류를 `evidence` 끝에 덧붙인다.
- 자동 복구가 꺼져 있으면(`auto_recover=false`) AWS 쓰기(update) 호출 없이 바로 `needs_action` (원인 수집용 읽기 전용 `describe` 는 그 전에 한 번 부른다). 켜져 있으면 같은 백그라운드 태스크 안에서 아래 "자동 복구"로 넘어간다.
- **마지막 실패 이후 연속 정상이 `RECOVERY_VERIFY_OK_COUNT`(기본 3)번**이 되면 `open`·`needs_action` 인시던트를 `resolved`(+`resolved_at`)로 닫는다 (한 번 정상으로 닫지 않는다 - 자주 죽었다 살아나는 앱이 알림을 쏟아내지 않게). `recovering`은 감시가 닫지 않는다 (복구 쪽이 검증 뒤에 직접 닫는다).
- 새 버전이 배포되어 새 릴리스가 쌓이면 그 배포의 `needs_action` 인시던트는 `resolved` 로 닫히고 `summary` 끝에 " (새 버전 배포로 종료)" 가 붙는다 (알림 없음). `open`·`recovering` 은 건드리지 않는다.
- 헬스체크 주소가 배포의 `endpoint` 와 호스트가 다르면(예: `health_check_path` 가 `@evil.tld/`) 요청하지 않고 실패(`주소가 올바르지 않습니다`)로 기록한다.
- 서버를 다시 켤 때 끊긴 인시던트를 정리한다: `recovering` 은 `needs_action`(진행 중이던 조치는 `failed`, 사유 "서버가 다시 시작되어 …"), 처리 중이던 `open` 은 배포가 `running` 이고 자동 복구가 켜져 있으면 처리를 다시 띄우고 아니면 `needs_action`.

### 자동 복구 (서버 안 - API 아님)

Hard rule 3 의 자동 조치는 두 가지뿐이다. **재시작**(서비스를 같은 이미지로 갱신)과 **이전 정상 이미지로 되돌리기**. 삭제·사양 변경·크기 조절은 하지 않는다. 호출하는 AWS 쓰기는 `update_express_gateway_service` 하나다.

| 인시던트 `kind` | 순서 |
|---|---|
| `bad_release` | 되돌리기만. 되돌릴 대상이 없으면 AWS 호출 없이 `needs_action` |
| 그 밖 (`unhealthy` `crash_loop`) | 재시작 -> 안 풀리면 되돌리기. 되돌릴 대상이 없으면 재시작만 해 보고 `needs_action` |

- 되돌릴 대상: `deploy_releases` 의 `previous` 중 정상으로 확인된 적이 있고(`healthy_since`) 이미지가 남아 있으며 현재 이미지와 다른 것.
- 매 조치 직전(그리고 AWS 갱신 호출 바로 앞에서 한 번 더) 코드가 다시 확인한다: 인시던트가 `open`·`recovering`, 배포가 `running`, `auto_recover` 켜짐, `service_arn` 있음, 한도 안. 하나라도 어긋나면 AWS 쓰기(update) 호출 없이 사유를 `evidence` 끝에 적고 `needs_action`.
- 한도(설정): 인시던트당 `RECOVERY_MAX_ATTEMPTS_PER_INCIDENT`(2 - 재시작 1 + 되돌리기 1), 배포당 24시간에 `RECOVERY_DAILY_LIMIT`(6). 배포마다 잠금이 있어 같은 배포에 재시작·되돌리기가 겹쳐 돌지 않는다.
- 조치마다 `recovery_actions` 한 줄(`running` -> `ok|failed`, 사유 마스킹): Express 배포 경보 대기 -> 갱신 호출 -> 이번 배포 완료 대기 -> `RECOVERY_WAIT_SECONDS`(120초) 기다린 뒤 15초마다 같은 주소를 점검해 `RECOVERY_VERIFY_SECONDS`(300초) 안에 `RECOVERY_VERIFY_OK_COUNT`(3)번 연속 정상이면 성공 -> 인시던트 `resolved` + `incident_recovered` 알림. 실패하면 다음 조치, 더 없으면 `needs_action` + `incident_needs_action` 알림.
- 되돌리기가 성공하면 배포의 `image_uri`·`commit_sha` 가 이전 릴리스 값으로 바뀌고, 나쁜 릴리스는 `failed`, 이전 릴리스는 `current`, 나쁜 커밋은 `deploys.bad_commit_sha` 에 기억된다. 감시(폴링·웹훅)는 그 커밋을 다시 배포하지 않고 "새 커밋 있음" 표시만 한다. 더 새로운 커밋이 오면 막힘이 풀린다.
- **Express 배포 경보** (`docs/aws-notes.md` "운영 복구"): 경보가 켜진 채 보낸 갱신은 AWS 가 취소하므로, 갱신 전에 이 배포의 헬스체크를 멈추고(경보를 계속 켜 두는 트래픽이라서) 경보를 `RECOVERY_ALARM_POLL_SECONDS`(30초)마다 읽으며 `RECOVERY_ALARM_WAIT_SECONDS`(900초)까지 기다린다. 끝까지 켜져 있으면 갱신을 보내지 않고 조치 `failed` + `needs_action`, 사유 "Express Mode 배포 경보(오류율)가 꺼지지 않아 복구 배포를 보내지 않았습니다. …". 경보 상태를 모르면(템플릿 v4 이하 계정 등) 예전처럼 바로 갱신한다. 기다린 뒤 갱신 직전 확인을 한 번 더 한다. 경보가 오류보다 늦게 켜져 AWS 가 이번 복구 배포를 경보로 취소하면, 헬스체크를 멈춘 채 경보가 꺼지길 다시 기다렸다 `RECOVERY_ALARM_RETRIES`(1)번 더 보낸다(다른 사유의 취소는 다시 보내지 않는다). 완료 대기는 갱신 직전 시각 이후에 생긴 배포만 본다. AWS 가 그래도 취소하면(`ROLLBACK_SUCCESSFUL`) 조치 `failed`, 사유는 AWS 사유에 alarm 이 있으면 "AWS 가 Express Mode 배포 경보 때문에 이번 복구 배포를 취소했습니다. 서비스는 복구 전 이미지 그대로입니다", 아니면(회로 차단기 등) "AWS 가 이번 복구 배포를 취소하고 이전 배포로 돌아갔습니다. 서비스는 복구 전 이미지 그대로입니다 (사유: …)" (기록 미반영 표식 없음, `ROLLBACK_FAILED` 는 예전처럼). 재시작이 취소돼도 되돌리기는 이어서 하고, 마지막 조치가 취소되면 인시던트 `evidence` 와 `incident_needs_action` 알림에 그 사유가 남는다. 헬스체크는 검증 전에 다시 켠다 (어떻게 끝나도).
- 되돌리기 중 AWS 는 이전 이미지가 됐는데 배포 기록 반영이 3번 모두 실패하면 조치를 `failed`(사유에 이 사실을 적는다) + `needs_action`. 사용자가 새로 배포하기 전까지 자동 복구는 다시 돌지 않는다. 복구 도중 사용자가 배포를 바꿨으면(상태·이미지가 달라짐) 기록을 덮어쓰지 않고 `needs_action`.
- **미검증**: 같은 이미지로 갱신하면 새 배포가 생기는 것은 확인했지만(2026-12-06) 그 배포가 건강하지 않던 작업을 정상으로 되살리는지, 경보가 꺼진 상태에서 이미지 갱신으로 되돌리기가 성공하는지는 실제 AWS 에서 확인하지 않았다 (`docs/aws-notes.md` "운영 복구"). 로그·이벤트 수집과 운영 에이전트(`docs/app-web` D12)는 아직 없다 - 원인 설명은 규칙 표(`source: "rule"|"none"`)뿐이다.

### `Incident_Read` / `Incident_Detail`

```json
{
  "i_id": 7, "d_id": 2, "kind": "unhealthy", "status": "open",
  "summary": "앱이 오류로 응답하고 있습니다.",
  "explain": {
    "summary": "앱이 오류로 응답하고 있습니다.",
    "cause": "앱이 떠 있지만 헬스체크 요청에 서버 오류(5xx)로 답하고 있습니다. …",
    "fix_where": "AWS 콘솔 ECS 서비스의 로그 탭(CloudWatch Logs)에서 오류 메시지를 확인하고, 해당 코드가 있는 레포 파일을 고칩니다.",
    "actions": ["로그에서 마지막 오류 줄을 확인합니다."],
    "source": "rule"
  },
  "evidence": "서비스 상태: ACTIVE (-)\n최근 헬스체크:\n- 2026-11-09 03:12:00 실패 코드=503 …",
  "detected_at": "2026-11-09T03:12:30", "resolved_at": null,
  "created_at": "…", "updated_at": "…",
  "actions": [
    { "r_a_id": 11, "i_id": 7, "action": "restart", "d_r_id": null, "result": "failed", "detail": "…", "started_at": "…", "finished_at": "…" }
  ]
}
```

- `Incident_Read`는 `actions`만 없다. `explain`은 저장된 JSON을 푼 객체이고, 아직 만들어지기 전(또는 읽을 수 없으면)이면 null. `source`: `rule` `llm` `none`.
- `fix_where`는 사용자 레포·설정·콘솔 위치를 가리키는 안내 문장이다. 마법사가 사용자 코드를 고치지는 않는다.
- `explain`·`evidence`·`summary`는 저장 전에 마스킹한다 (토큰이 섞여 나가지 않는다).
- `actions[]`는 `started_at` 순서 (자동 복구가 한 재시작·되돌리기 기록).

## Notifications · Devices (D1 - 알림, 앱 안·메일·Expo 푸시)

설계는 `docs/app-web/04-api-spec.md` §4·5·7.

소유권 (로그인 계획 Task 7):
- `AUTH_ENABLED=true`: 알림 목록·읽지 않은 수·읽음·모두 읽음은 내 것만 (`notifications.u_id` = 대상 배포의 주인). 남의 `n_id`·`p_d_id`는 404. 설정은 사용자마다 한 줄 (처음 읽을 때 기본값으로 만든다; 같은 사용자의 첫 읽기가 동시에 와도 500 없이 먼저 만든 줄을 읽는다).
- 모드를 바꿔도 알림 대상은 배포에 저장된 주인(`deploys.u_id`)을 따른다: 로그인을 켠 동안 만든 배포는 `AUTH_ENABLED=false` 로 되돌려도 주인을 그대로 가지므로, 그 배포의 알림은 계속 그 주인의 설정·기기·이메일로 간다 (끔 모드의 id=1 설정·`MAIL_TO`·전체 기기는 주인 없는 배포에만 쓰인다). 주인 없는 배포의 알림은 켬 모드에서 주인 없는 기기에만 간다.
- 계정 삭제(`DELETE /api/me`)는 지우는 배포·인시던트를 가리키는 알림을 주인이 누구든(주인 없음 포함) 함께 지운다.
- `POST /api/devices`는 기기의 주인을 현재 사용자로 저장한다. 같은 토큰을 다른 사용자가 등록하면 그 사용자 기기로 옮긴다 (행은 하나). 토큰은 DB 에 Fernet 암호문(`Encrypted_Text`)으로, 찾기는 `expo_token_bidx`(블라인드 인덱스)로만 한다. 응답은 그대로 (끝 6자리만).
- 발송: 배포·인시던트 알림은 그 배포 주인의 설정·기기·이메일(로그인한 Google 이메일)로만 간다. 주인 없는 배포(옛 기록·인증 끔)는 `id=1` 설정과 `MAIL_TO`. 푸시는 인증 끔이면 지금처럼 전체 기기, 인증 켬이면 주인 없는(`u_id` null) 기기에만 간다 (사용자 기기에는 가지 않는다). 이메일 주소는 알림 줄·오류 문장·로그에 남지 않는다.
- `AUTH_ENABLED=false`: 사용자 필터 없이 지금과 같다 (설정은 `id=1` 줄).

| Method | Endpoint | 설명 | 성공 |
|--------|----------|------|------|
| GET | `/api/notifications?after=&unread=` | 앱 안 알림 목록(`channel=inapp`), 최신순 100건 | 200 `Notification_Read[]` |
| GET | `/api/notifications/unread-count` | 읽지 않은 수 | 200 `{ "count": 2 }` |
| POST | `/api/notifications/{n_id}/read` | 한 건 읽음 (이미 읽은 건 그대로) | 200 `Notification_Read` |
| POST | `/api/notifications/read-all` | 모두 읽음 | 200 `{ "updated": 3 }` |
| GET | `/api/notifications/settings` | 알림 설정 | 200 `Notification_Setting_Read` |
| PATCH | `/api/notifications/settings` | 알림 설정 일부 수정 | 200 `Notification_Setting_Read` |
| POST | `/api/devices` | 푸시 기기 등록 `{expo_token, platform}` (같은 토큰이면 갱신) | 201 `Device_Read` |
| DELETE | `/api/devices/{p_d_id}` | 기기 등록 해제 | 200 `{ "message": "…" }` |

- `after` 는 `n_id` 커서(1 이상, 아니면 422) - 그보다 오래된 것부터 최신순 100건. `unread=true` 면 읽지 않은 것만. 없는 `n_id`(또는 앱 안 알림이 아닌 줄)는 404 `해당 id의 알림이 없습니다`.
- `expo_token` 은 `^(Exponent|Expo)PushToken\[.+\]$` 형식, `platform` 은 `android` 만 (아니면 422. 허용 값은 `features/notifications/scheme.py` 의 `SUPPORTED_PUSH_PLATFORMS`, iOS 는 2026-11-16 에 뺐다). 없는(또는 남의) `p_d_id` 는 404 `해당 id의 기기가 없습니다`.
- 설정은 사용자마다(인증 끔이면 `id=1`) 한 줄이고 처음 읽을 때 기본값(메일 켬, 푸시 켬, 기본 일곱 종류)으로 만든다. 유효한 종류는 여덟 가지이고 `usage_report`(월 사용량 요약)는 **기본 꺼짐**이다 - 새 설정에도, 옛 설정에도 자동으로 더하지 않고 사용자가 `kinds` 에 넣어 PATCH 해야 켜진다. PATCH 본문에 모르는 항목이나 모르는 `kinds` 값이 있으면 422.

### `Notification_Read`
```json
{ "n_id": 31, "d_id": 2, "i_id": 7, "kind": "incident_recovered", "channel": "inapp", "title": "서비스를 되돌려 복구했습니다",
  "body": "무슨 일: …", "status": "sent", "read_at": null, "sent_at": "…", "created_at": "…" }
```

### `Device_Read` (토큰 전체는 응답에 없다 - 끝 6자리만)
```json
{ "p_d_id": 1, "platform": "android", "token_tail": "yz789]", "created_at": "…", "last_seen_at": "…" }
```

### `Notification_Setting_Read` / PATCH 본문
```json
{ "notify_email": true, "notify_push": false, "kinds": ["incident_opened", "incident_recovered", "incident_needs_action", "deploy_succeeded", "deploy_failed", "new_commit", "plan_exceeded"] }
```
PATCH 는 보낸 항목만 바꾼다 (`notify_email`·`notify_push` 는 true/false, `kinds` 는 유효한 여덟 가지 중 일부 - 위 예시는 기본값이고 `usage_report` 는 들어 있지 않다).

옛 설정 보정: `plan_exceeded` 가 생기기 전에 저장된 설정(내부 `kinds_version` 이 비어 있음)을 처음 읽을 때, 목록이 예전 기본 여섯 가지와 같으면 `plan_exceeded` 를 더해 일곱 가지로 바꾼다 (한 번만). 일부 종류를 일부러 끈 목록은 그대로 둔다. `kinds` 를 PATCH 하면 그 선택이 최종이라 이후 여섯 가지만 보내 `plan_exceeded` 를 끄면 다시 켜지지 않는다. `kinds_version` 은 응답에 나오지 않는다.

### 알림이 만들어지는 때 (서버 안 - API 아님)

| `kind` | 언제 |
|--------|------|
| `incident_opened` | 인시던트의 원인 설명이 저장된 직후 |
| `incident_recovered` | 복구 시도가 있었던 인시던트가 정상으로 돌아왔을 때 |
| `incident_needs_action` | 자동 복구로 풀지 못했거나 자동 복구가 꺼져 있어 사람이 봐야 할 때 |
| `deploy_succeeded` | 파이프라인이 `running` 에 닿았을 때 |
| `deploy_failed` | 파이프라인이 `failed` 로 멈췄을 때 |
| `new_commit` | 자동 재배포가 꺼진 배포에서 새 커밋을 처음 봤을 때 (커밋마다 한 번) |
| `plan_exceeded` | `running` 배포가 예정한 사용 시간(`planned_hours`)을 `running_since` 부터 넘겼을 때 (감시 루프가 1분마다 점검, 알림만 - 멈추거나 지우지 않는다). 시작 기록이 새로 생기거나 예정 시간을 바꾸면 다시 알린다 |
| `usage_report` | 월 사용량 요약 (기본 꺼짐 - 켠 사용자에게만). 배포와 상관없는 알림이라 `d_id`·`i_id` 가 없고, 같은 제목은 사용자당 채널마다 한 번만 보낸다. 메일 제목은 `[배포 마법사] {제목}` |

- 종류가 설정에서 꺼져 있으면 아무것도 만들지 않는다. 켜져 있으면 `inapp` 줄을 항상 남기고, `notify_email` 이 켜져 있고 `MAIL_HOST`·`MAIL_TO` 가 있으면 `email` 줄, `notify_push` 가 켜져 있고 등록된 기기가 있으면 `push` 줄을 남긴다 (`queued` -> `sent|failed`, 실패 이유는 마스킹한 `error`). 메일 설정이 없으면 줄도 남기지 않는다.
- 인시던트 알림은 (인시던트, `kind`, 채널)마다 한 줄 - 같은 알림을 다시 보내려 해도 건너뛴다. `new_commit` 은 (배포, 커밋, 채널)마다 한 줄.
- 본문 순서: 무슨 일 -> 왜 -> 어디를 고치나(`explain.fix_where`) -> 자동으로 한 일과 결과(`recovery_actions`) -> 앱 링크(`APP_LINK_BASE` + `incidents/{i_id}` 또는 `deploys/{d_id}`). 제목·본문은 모두 `mask_text` 를 거친다.
- 메일: STARTTLS + 로그인, 제목 `[배포 마법사] {서비스 이름} {제목}`, 제한 시간 `MAIL_TIMEOUT_SECONDS`(10초). 답장 주소(`Reply-To`)는 `MAIL_REPLY_TO`(기본 `noreply@example.invalid`, 없는 주소 - 답장이 보낸 사람에게 오지 않는다, 빈 값이면 헤더 없음), `Auto-Submitted: auto-generated` 를 항상 붙인다.
- 푸시: `EXPO_PUSH_URL` 로 기기마다 `{to, title, body, data:{link}}` 한 건씩 100건 묶음 POST (제한 시간 `EXPO_PUSH_TIMEOUT_SECONDS`, 10초). 본문은 120자 이하 한 줄이고 로그 원문은 넣지 않는다. 응답 표의 `details.error == "DeviceNotRegistered"` 인 기기는 지운다.
- 느린 SMTP·Expo 가 흐름을 붙잡지 않는다 - 헬스 감시 경로의 복구 알림과 파이프라인·폴링·웹훅의 알림은 백그라운드 태스크로 보낸다. 어떤 채널이 실패해도 인시던트 처리·파이프라인·폴링은 멈추지 않는다.

## Gallery (M11 - 공개 목록·상세, 주인의 공개 켜기·끄기, 의견 쓰기·신고·숨김)

| Method | Endpoint | 인증 | 설명 | 성공 |
|--------|----------|------|------|------|
| GET | `/api/gallery?sort=&q=&after=&offset=&scope=&language=&state=` | 없음 (선택 로그인) | 공개 카드 목록, 한 쪽 최대 20장. `sort`=`latest`(기본)·`likes`·`views`(그 밖은 400 `정렬은 latest, likes, views 중 하나여야 합니다`, 동점은 최신순). `q`=제목·소개 검색(앞뒤 공백 제거, 비면 전체, 60자 초과 422, 대소문자 무시, `%`·`_`·`\` 는 글자 그대로). `latest` 는 `after`=`g_l_id` 커서(1 이상, 아니면 422)보다 작은 번호만, `likes`·`views` 는 `offset`=이미 받은 카드 수(0 이상)만큼 건너뛴다. 끝이면 `[]`. `Authorization` 이 유효하면 `liked_by_me` 를 채운다. **탭·필터**: `scope`=`all`(기본)·`mine`(내 글, 숨김 포함 - 카드 `hidden=true`)·`liked`(내가 좋아요 한 글, 숨김·내려간 글은 빠진다). `mine`·`liked` 는 로그인 필요(없으면 401), 그 밖의 값은 400. `language`=`python|node|java|go|php|ruby|rust`, `state`=`running|stopped|unresponsive` (없는 값 400). 정렬·검색·`after`/`offset` 과 함께 동작하고 결과가 없으면 `[]` | 200 `Gallery_Card[]` |
| GET | `/api/gallery/{g_l_id}` | 없음 (선택 로그인) | 공개 상세 + 의견 목록. `Authorization` 이 유효하면 내 의견(`mine`)·주인(`is_owner`)을 알리고, 틀리거나 없으면 방문자로 본다 (401 을 내지 않는다) | 200 `Gallery_Detail` |
| GET | `/api/gallery/prefill/{d_id}` | 로그인(주인) | 게시 폼 초안 - 배포 때 저장한 리드미(`deploys.readme_excerpt`)로 규칙 요약(LLM 없음). 제목=첫 H1(없으면 저장소 이름, 60자 안), 소개=첫 글 문단(배지·이미지·링크·코드·표 제외, 200자 안, 없으면 `""`). 내 배포가 아니면 404 | 200 `Prefill_Draft {title, description}` |
| GET | `/api/gallery/{g_l_id}/screenshot` | 없음 (공개) | 홈페이지 화면 이미지(`image/webp`·`image/png`, `nosniff`, 5분 캐시). 숨김·삭제·화면 없음은 404. 목록·상세와 같은 IP 상한 | 200 이미지 |
| PUT | `/api/gallery/{g_l_id}/screenshot` | 로그인(주인) | 화면 직접 올리기 - 본문은 이미지 바이트(`Content-Type` 무관), PNG·JPEG·WebP 만(앞부분 바이트로 판별), 1MB 이하(넘으면 413), 한 변 4096px 이하. 서버가 WebP 로 다시 인코딩해 메타데이터를 지운다. 주인 아님 403, 없음 404, 숨김 409, 이미지 아님 400 | 200 `Gallery_Mine` |
| GET | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 내 공개 상태와 의견 수 (배포 상세용) | 200 `Gallery_Mine` |
| PUT | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 공개 켜기·제목/소개 수정, 본문 `{title, description}`. 차단된 사용자는 403 (같은 차단 문구, 공개 끄기는 막지 않는다) | 200 `Gallery_Mine` |
| DELETE | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 공개 끄기 - 목록 줄과 달린 의견·신고도 함께 지운다 | 200 `{ "message": "…" }` |
| POST | `/api/gallery/{g_l_id}/feedbacks` | 로그인 | 의견 쓰기, 본문 `{kind: "comment"\|"suggestion", body, parent_id?}`. `parent_id` 가 있으면 그 목록의 주인만(답글) | 201 `Gallery_Feedback_Read` |
| POST | `/api/feedbacks/{f_id}/report` | 로그인 | 의견 신고, 본문 `{reason?}`(본문을 통째로 빼도 됨) | 200 `{ "counted": bool }` |
| POST | `/api/gallery/{g_l_id}/like` | 로그인 | 좋아요 토글(사용자당 한 표, 다시 누르면 취소). 내 서비스는 409 `내 서비스에는 좋아요를 누를 수 없습니다`, 숨김·삭제·없음 404. 개인 토큰 403 | 200 `{ "liked": bool, "like_count": n }` |
| POST | `/api/gallery/{g_l_id}/recapture` | 로그인(주인) | 화면 다시 찍기 - 바로 202 `{ "message": "…" }`, 캡처는 백그라운드(성공할 때만 화면 교체, 실패하면 이전 화면 유지). 주인 아님 403, 없음 404, 숨김 409, `SCREENSHOT_ENABLED` 꺼짐 409 `…직접 올려 주세요`, 서비스가 실행 중 아님 409, 같은 목록 1분 안 재시도 429 와 `Retry-After`(프로세스 메모리). 개인 토큰 403 | 202 |
| GET | `/api/me/gallery/stats` | 로그인 | 내 갤러리 글 통계 - `{ "items": [{"g_l_id", "title", "like_count", "view_count", "feedback_count", "hidden"}], "total": {"listings", "like_count", "view_count", "feedback_count"} }`. 숨김 글도 `hidden=true` 로 포함, 수는 목록 카드와 같은 값 | 200 `Gallery_Stats` |
| GET | `/api/me/export` | 로그인(개인 토큰 403) | 내 데이터 내려받기 - JSON 파일(`Content-Disposition: attachment; filename="deploy-wizard-export-YYYYMMDD.json"`, `Cache-Control: no-store`). `{ "exported_at", "user": {"nick", "created_at"}, "deploys": [{d_id, repo_url, branch, commit_sha, language, status, service_name, endpoint, port, app_mode, cpu, memory, min_tasks, max_tasks, created_at}], "gallery": {"listings": [{g_l_id, d_id, title, description, hidden, like_count, view_count, published_at}], "feedbacks": [내가 쓴 의견 {f_id, g_l_id, kind, body, status, created_at}], "likes": [{g_l_id, created_at}]} }`. 환경변수·AWS 식별자(계정·이미지·서비스 ARN)·토큰·남의 이메일·별명은 넣지 않고 모든 글자에 `mask_text` 를 건다. 사용자당 1분에 한 번 - 넘으면 429 `내 데이터 내려받기는 1분에 한 번만 할 수 있습니다. N초 뒤에 다시 시도해 주세요` + `Retry-After`(프로세스 메모리) | 200 JSON |
| GET | `/api/me/sessions` | 로그인(개인 토큰 403) | 로그인한 기기 목록(살아 있는 리프레시 계열마다 한 줄, 최근 사용 순) - `[{ "id": "<계열 번호>", "device": "Chrome · Windows", "platform": "web\|android", "last_used_at": "…" }]`. 기기 이름은 로그인 때의 User-Agent 를 줄인 값(`refresh_tokens.device_label`, 모르면 `알 수 없는 기기`)이고 IP 는 저장·노출하지 않는다. `last_used_at` 은 가장 최근 회전(갱신) 시각이다. 어느 줄이 지금 기기인지는 알리지 않는다 | 200 `Session_Read[]` |
| DELETE | `/api/me/sessions/{id}` | 로그인(개인 토큰 403) | 그 기기의 로그인(리프레시 계열) 폐기 - 내 것만, 남의 것·없는 것·이미 끊긴 것은 404 `로그인 기기를 찾을 수 없습니다`. 지금 기기를 끊으면 로그아웃과 같다(다음 갱신이 401). 이미 발급된 액세스 토큰은 만료(기본 15분)까지 유효하다 | 200 `{ "message": "…" }` |
| GET | `/api/me/nick` | 로그인 | 내 갤러리 별명. 정하지 않았으면 자동 별명(`익명-` + 5자, 사용자별 고정)이고 `is_custom=false` | 200 `{ "nick": "…", "is_custom": bool }` |
| PUT | `/api/me/nick` | 로그인(개인 토큰 403) | 별명 수정, 본문 `{nick}`. 앞뒤 공백 제거 후 2~20자, 이메일·`@`·`://`·토큰 모양·줄바꿈은 400. `null`·빈 값이면 자동 별명으로 되돌린다 | 200 `{ "nick", "is_custom" }` |
| POST | `/api/gallery/{g_l_id}/report` | 로그인 | 서비스(목록) 신고, 본문 `{reason?}` | 200 `{ "counted": bool }` |
| POST | `/api/feedbacks/{f_id}/hide` | 로그인(그 목록의 주인) | 의견·답글 숨기기 (되돌리기 없음) | 200 `{ "message": "의견을 숨겼습니다" }` |

- **공개 두 경로는 `AUTH_ENABLED` 와 상관없이 토큰 없이 열린다** (`PUBLIC_PATHS`). `services_auth_current_user` 를 쓰지 않는다. 응답은 허용 목록 스키마(`Gallery_Card`·`Gallery_Detail`)뿐이라 레포 주소·오류·로그·계정/AWS 번호·이메일·Google 이름·`d_id`·`u_id` 는 나가지 않는다.
- **공개 두 경로(GET 목록·상세)는 클라이언트 키당 60초에 60회**까지다 (목록·상세가 한 몫, 프로세스 메모리, 키 5000개 상한). 넘으면 429 와 `Retry-After`(초) 헤더, 본문 `요청이 너무 많습니다. N초 뒤에 다시 시도해 주세요`. 클라이언트 키는 기본으로 직접 연결 주소(`request.client.host`)이고, `TRUSTED_PROXY_HEADER`(기본 꺼짐)에 헤더 이름을 적으면 그 헤더의 첫 쉼표 앞 값을 쓴다(헤더가 없으면 직접 주소). 프록시 뒤에 서버를 공개할 때는 **꼭 켠다** - 안 켜면 모든 방문자가 프록시 주소 하나로 보여 이 상한이 전체 공통이 되어 모두 429 를 받는다. 그리고 프록시가 그 헤더를 **덮어쓰거나 정리해야** 한다(첫 값을 쓰므로 클라이언트가 보낸 값이 앞에 남으면 상한을 속일 수 있다). 프록시가 없으면 켜지 않는다.
- **주인 세 경로는 로그인(액세스 토큰)이 꼭 필요하다** - `AUTH_ENABLED=false` 에서도 마찬가지(토큰이 없으면 401 `로그인이 필요합니다`). 개인 토큰(MCP)으로는 403 `개인 토큰으로는 갤러리 공개 설정을 바꿀 수 없습니다. 로그인해서 바꿔 주세요`. 남의 배포·없는 배포·삭제된 배포는 404 `해당 id의 배포가 없습니다`.
- 켜기(`PUT`): 처음 켤 때는 내 배포가 `running` 이고 `endpoint` 가 있어야 한다 - 아니면 409 `실행 중인 서비스만 공개할 수 있습니다. …`. 이미 켜져 있으면 제목·소개만 고치고(멈춘 뒤에도 가능) `g_l_id` 와 `published_at` 은 그대로다. 제목(1~60자)·소개(1~200자)는 앞뒤 공백을 떼고, 비었거나 넘으면 422(한국어). 저장 전에 `mask_text` 를 거친다(토큰 모양 문자열은 `****`). 끄면 줄이 지워져 다시 켜면 새 `g_l_id` 이고 의견은 이어지지 않는다. 안 켜진 배포를 끄면 404 `이 배포는 공개 중이 아닙니다`.
- 카드 `state`(읽을 때 배포 상태로 판정 - 삭제 훅 없음): 배포가 `deleting`·`deleted` 면 목록에서 빠지고 상세는 404 `공개된 서비스가 없습니다`. `running` 이면서 `health_state=unhealthy` 면 `unresponsive`(응답 없음), 그 밖의 `running` 은 `running`, 그 밖(`stopped`·`failed`·`needs_input` 등)은 `stopped`(멈춤 배지).
- `url`(열기 주소)은 사용자가 적은 값이 아니라 **배포의 `endpoint`** 만 쓴다(저장 형태가 https 면 그대로, 아니면 `https://` 를 붙인다). `state` 가 `running` 일 때만 채워지고 `stopped`·`unresponsive` 면 `null`.
- 숨겨진 목록(`hidden_at`)은 목록·공개 상세에서 모두 빠지고(상세 404, 주인이 봐도 404), 주인의 `GET /api/deploys/{d_id}/gallery` 에만 `hidden: true` 로 보인다. **숨겨진 목록은 주인이 끄거나(`DELETE`) 고칠 수(`PUT`) 없다** - 409 `신고로 숨겨진 서비스는 공개를 끄거나 고칠 수 없습니다. 운영자가 확인할 때까지 기다려 주세요` (끄고 다시 켜서 숨김을 푸는 우회를 막는다).
- 목록은 숨김·죽은 배포를 거르고도 20장이 모자라면 다음 묶음을 더 읽어 채운다. 다음 쪽은 마지막 카드의 `g_l_id` 를 `after` 로 보낸다.
- 의견: 오래된 것부터, 주인 답글(`parent_id`)은 부모의 `replies` 안에 묶인다. 작성자 이름은 `주인`, 나머지는 그 목록 안에서 처음 나온 순서대로 `사용자 1`, `사용자 2` … (이메일·이름은 쓰지 않는다). 숨긴 의견(과 숨긴 부모의 답글)은 방문자에게 아예 안 나가고, 작성자와 주인에게만 `hidden: true` 로 나간다. `feedback_count`(카드·상세·내 상태 모두)는 **공개 화면이 보여 주는 수**다 - 숨기지 않은 의견과, 부모도 숨기지 않은 답글만 센다(숨긴 부모의 답글은 빠진다).

### 의견 쓰기·신고·숨김 (Task 3)

- **네 경로 모두 로그인(액세스 토큰)이 꼭 필요하다** - `AUTH_ENABLED=false` 에서도 마찬가지(토큰이 없으면 401 `로그인이 필요합니다`). 개인 토큰(MCP)으로는 403 `개인 토큰으로는 갤러리에 쓸 수 없습니다. 로그인해서 써 주세요`.
- 대상이 보이지 않으면(없음·숨겨진 목록·삭제 중/삭제된 배포) 404 `공개된 서비스가 없습니다`. 의견 id 가 없거나(숨기거나 부모가 숨겨져 공개 화면에 없는 의견은 신고 시) 404 `의견이 없습니다`.
- **의견 쓰기**: 본문은 앞뒤 공백을 떼고 1~500자(아니면 422 한국어), `kind` 는 `comment|suggestion`(아니면 422). 저장 전에 `mask_text`(토큰 모양은 `****`)를 거치고 HTML 은 해석하지 않고 글자 그대로 저장한다. 응답은 방금 쓴 의견의 `Gallery_Feedback_Read`(`mine: true`, `hidden: false`, `replies: []`).
  - 답글(`parent_id`): 그 목록의 주인만 - 아니면 403 `답글은 이 서비스의 주인만 달 수 있습니다`. 없는 부모 404 `답글을 달 의견이 없습니다`, 다른 목록의 의견이 부모면 400 `다른 서비스의 의견에는 답글을 달 수 없습니다`, 답글에 답글은 400 `답글에는 답글을 달 수 없습니다. 원래 의견에 답글을 달아 주세요` (트리는 한 단계).
  - 차단된 사용자(`gallery_blocks`): 403 `차단된 계정이라 의견을 쓰거나 신고할 수 없습니다. 문의가 필요하면 운영자에게 알려 주세요` (의견 쓰기와 두 신고 모두).
  - 상한: 사용자당 하루(최근 24시간) `settings.gallery_feedback_daily_max`(기본 20)개, 한 목록에서 같은 사용자 1분에 3개. 넘으면 429 와 `Retry-After`(초) 헤더, 본문 `하루에 쓸 수 있는 의견 수를 넘었습니다. N초 뒤에 다시 시도해 주세요` 또는 `너무 빨리 쓰고 있습니다. N초 뒤에 다시 시도해 주세요` (N = 가장 오래된 의견이 창을 벗어나기까지 남은 초).
- **신고**(`/feedbacks/{f_id}/report`, `/gallery/{g_l_id}/report`): 사용자당 대상당 한 번. `reason` 은 없거나 `null` 이어도 되지만 적었다면 공백뿐은 422, 200자 초과 422, 저장 전에 마스킹한다. 처음 신고면 `{"counted": true}`, **같은 사용자의 두 번째 신고는 200 `{"counted": false}`** 로 세지 않는다. 서로 다른 신고자가 `settings.gallery_auto_hide_reports`(기본 3)명이 되면 의견은 `status='hidden'`, 서비스는 `hidden_at`=지금 (목록·상세에서 사라지고 주인의 `GET /api/deploys/{d_id}/gallery` 에 `hidden: true`). 주인이 자기 서비스를 신고하면 400 `내 서비스는 신고할 수 없습니다`.
- **숨기기**(`/feedbacks/{f_id}/hide`): 그 목록의 주인만 - 남의 목록의 의견이면 403 `서비스 주인만 의견을 숨길 수 있습니다`. 이미 숨긴 의견에 또 해도 200. 부모를 숨기면 그 답글도 읽을 때 같이 가려진다(공개 화면·`feedback_count` 에서 빠짐). 주인 답글도 숨길 수 있다.

- **접속자 수**: 공개 상세(`GET /api/gallery/{g_l_id}`)를 열 때 센다 - 사람 하루 1회. 사람 = 로그인 사용자(번호) 또는 비로그인 브라우저(클라이언트 키 + User-Agent). `gallery_views.viewer_hash` = sha256(`SECRET_KEY` + 사람 + 날짜(UTC)) 이고 원본 IP 는 저장하지 않는다. 주인 본인 열람은 세지 않고, 숨김·삭제는 404 라 세지 않는다. 같은 공개 상한(분당 60회) 안이다.
- **좋아요**: `gallery_likes` 사용자당 목록당 unique, 연타해도 1표(동시 요청은 unique 로 막는다). 목록·상세 카드의 `like_count`·`view_count`·`liked_by_me`·`author_nick` 이 이 값이다. 게시자 별명(`author_nick`)은 `users.display_nick`(없으면 자동 별명).
- 의견의 `author_label`(`주인`·`사용자 N`)은 기존 규칙 그대로이고, 별명은 새 필드 `author_nick` 으로 따로 준다. 상세의 `owner_deploy_id` 는 주인이 볼 때만 채워진다(상세에서 바로 `PUT /api/deploys/{d_id}/gallery` 로 고칠 때 쓴다).

### `Gallery_Card` (목록 한 장 - 키는 이것뿐. `screenshot_url` 은 화면 파일이 있을 때만 상대 경로(`?v=` 는 고친 시각), 없으면 `null` - 자동 캡처는 `SCREENSHOT_ENABLED` 가 켜진 서버만)
```json
{ "g_l_id": 3, "title": "내 서비스", "description": "한 줄 소개입니다", "language": "node", "url": "https://abc.example.com",
  "state": "running", "published_at": "2026-12-12T09:00:00", "feedback_count": 2, "screenshot_url": "/api/gallery/3/screenshot?v=1765000000",
  "author_nick": "익명-3fa9c", "like_count": 4, "view_count": 31, "liked_by_me": false }
```
`state` 는 `running|stopped|unresponsive`. `language` 는 없을 수 있다(null).

### `Gallery_Detail` = `Gallery_Card` + 의견
```json
{ "g_l_id": 3, "title": "내 서비스", "description": "한 줄 소개입니다", "language": "node", "url": "https://abc.example.com",
  "state": "running", "published_at": "2026-12-12T09:00:00", "feedback_count": 2, "screenshot_url": "/api/gallery/3/screenshot?v=1765000000", "is_owner": false, "owner_deploy_id": null,
  "author_nick": "익명-3fa9c", "like_count": 4, "view_count": 31, "liked_by_me": false,
  "feedbacks": [
    { "f_id": 11, "kind": "suggestion", "body": "다크 모드가 있으면 좋겠어요", "author_label": "사용자 1", "author_nick": "익명-b21d0", "created_at": "2026-12-12T09:30:00",
      "hidden": false, "mine": false,
      "replies": [ { "f_id": 12, "kind": "comment", "body": "고려해 볼게요", "author_label": "주인", "created_at": "2026-12-12T10:00:00",
                     "hidden": false, "mine": false, "replies": [] } ] } ] }
```
`kind` 는 `comment|suggestion`.

### `Gallery_Mine` (주인용)
```json
{ "is_public": true, "g_l_id": 3, "title": "내 서비스", "description": "한 줄 소개입니다", "state": "running", "feedback_count": 2, "hidden": false, "screenshot_url": null }
```
공개 전에는 `{ "is_public": false, "g_l_id": null, "title": null, "description": null, "state": null, "feedback_count": 0, "hidden": false }`.

## 기타

| Method | Endpoint | 설명 |
|--------|----------|------|
| GET | `/api/health` | 서버 확인 `{ "message": "ok" }` |
| GET | `/*` | `dist/`가 있으면 빌드된 화면을 서빙 (SPA 대체 경로 포함) |
