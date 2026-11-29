# GitHub 메모

GitHub 호출은 **여기 "확인됨"에 적힌 것만** 코드에 쓴다 (`docs/aws-notes.md`의 GitHub 판, 보안 관문 계획 Task 1). 기억이나 추측으로 채우지 않는다.

## 검증 출처 (2026-11-28)

모두 docs.github.com 공식 문서를 읽은 것이다. 읽은 문장은 짧게 인용하고, 문서가 말하지 않은 것은 `확인 안 됨`으로 남긴다.

- U1 Generating a user access token for a GitHub App — https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app
- U2 Registering a GitHub App — https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app
- U3 Registering a GitHub App using URL parameters — https://docs.github.com/en/apps/sharing-github-apps/registering-a-github-app-using-url-parameters
- U4 About the setup URL — https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/about-the-setup-url
- U5 About the user authorization callback URL — https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/about-the-user-authorization-callback-url
- U6 Sharing your GitHub App — https://docs.github.com/en/apps/sharing-github-apps/sharing-your-github-app
- U7 REST Apps/installations — https://docs.github.com/en/rest/apps/installations?apiVersion=2022-11-28
- U8 REST Apps/oauth-applications — https://docs.github.com/en/rest/apps/oauth-applications?apiVersion=2022-11-28
- U9 Authorizing OAuth apps (code 교환 공통 설명) — https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps
- U10 Troubleshooting OAuth app access token request errors — https://docs.github.com/en/apps/oauth-apps/maintaining-oauth-apps/troubleshooting-oauth-app-access-token-request-errors
- U11 Refreshing user access tokens — https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens
- U12 (옛 문서, GHES 3.2) Identifying and authorizing users for GitHub Apps — https://docs.github.com/en/enterprise-server@3.2/developers/apps/building-github-apps/identifying-and-authorizing-users-for-github-apps
- U13 About authentication to GitHub (토큰 접두사) — https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github

> 읽는 도구가 페이지를 요약해 주는 방식이라 인용은 짧은 구절 단위다. 코드를 쓰기 전 중요한 줄은 P4(실제 GitHub 연결)에서 한 번 더 눈으로 확인한다.

## API

| 호출 | 인자 | 응답 |
|------|------|------|
| `POST https://github.com/login/oauth/access_token` | `client_id`(필수) `client_secret` `code` `redirect_uri` | 기본은 form 인코딩, `Accept` 헤더로 JSON 선택: `access_token` `scope` `token_type`. 만료형 토큰이면 `refresh_token` `expires_in` `refresh_token_expires_in`도 |
| `GET https://api.github.com/user/installations` | `per_page`(최대 100, 기본 30) `page`(기본 1), 사용자 토큰 | `{total_count, installations:[{id, account, repository_selection(all\|selected), permissions...}]}` |
| `GET https://github.com/login/oauth/authorize` | `client_id`(필수) `redirect_uri` `state` (G10) | 돌아올 때 쿼리 `code` `state` |
| `DELETE https://api.github.com/applications/{client_id}/token` | Basic 인증(`client_id`:`client_secret`), 본문 `access_token`, Bearer 헤더 보내지 않음 | 204, 422 |
| 설치 주소 `https://github.com/apps/<앱 이름>/installations/new?state=<값>` | `state` | — (U6) |

## 확인됨 / 확인 안 됨

| # | 사실 | 결과 | 근거 (출처, 읽은 문장) |
|---|---|---|---|
| G1a | "Request user authorization (OAuth) during installation"을 켜면 설치 뒤 **Callback URL**로 돌아오며 `code`가 온다 | 확인됨 | U1 "GitHub will redirect the user to the first callback URL in your app settings, and provide a `code` query parameter." U2 "Users will instead be redirected to the Callback URL as part of the authorization flow." U3 `request_oauth_on_install`: "the `setup_url` becomes unavailable and users will be redirected to your `callback_url` after installing the app" |
| G1b | 그 Callback URL 쿼리에 `installation_id`·`setup_action`이 같이 온다 | **확인 안 됨** | 공식 문서 어디에도 이 경로의 쿼리 목록이 없다. U1 은 `code`만 말한다. `installation_id`는 U4 가 **Setup URL** 리다이렉트에만 "it includes an `installation_id` query parameter"로 적는다. `setup_action`은 읽은 어느 공식 페이지에도 없다 |
| G1c | OAuth 요청을 켜면 Setup URL 은 쓸 수 없다 | 확인됨 | U2 "If you selected Request user authorization (OAuth) during installation in an earlier step, you will not be able to enter a URL here." |
| G1d | 설치 때 사용자 인증 흐름이 곧바로 시작된다 | 확인됨 | U1 "GitHub will start the web application flow immediately after a user installs your app." |
| G2 | 설치 주소의 `state`가 이 경우 콜백에 그대로 돌아온다 | **다름** (공식 현행 문서 미기재 + 옛 문서가 반대로 적음) | U6 는 `state`를 "return people back to that state after they install, authenticate, or accept updates"로만 설명하고 어느 URL 로 돌아오는지 적지 않는다. U12(GHES 3.2): "The `state` parameter is not returned when GitHub initiates the OAuth flow during app installation." 현행 GitHub.com 문서는 이 문장이 없지만 **돌아온다고 보장하는 문장도 없다** → 돌아온다고 믿고 설계하지 않는다 |
| G3a | 교환 엔드포인트와 본문 인자 | 확인됨 | U1·U9: `POST https://github.com/login/oauth/access_token`, `client_id` 필수, `client_secret`, `code`("The code you received in the previous step."), `redirect_uri` |
| G3b | `redirect_uri`는 교환에 필요한가 | 확인됨(권장) | U9 `redirect_uri`: "Strongly recommended."("match against the URI originally provided when the `code` was issued"). U1: 필수 표기 없음. 인가 단계에서 생략하면 첫 Callback URL 이 쓰인다 |
| G3c | `Accept: application/json`으로 JSON 응답 | 확인됨 | U9 "You can also receive the response in different formats if you provide the format in the `Accept` header." 기본은 form 인코딩 |
| G3d | 실패가 HTTP 200 + `error` 본문인가 | **확인 안 됨** (오류 이름·필드만 확인) | U10 은 오류 코드 `incorrect_client_credentials` `redirect_uri_mismatch` `bad_verification_code`("The code passed is incorrect or expired.") `unverified_user_email`, 본문 필드 `error` `error_description` `error_uri`를 적지만 **HTTP 상태는 적지 않는다**. 코드는 200 이든 4xx 든 본문의 `error`를 먼저 보도록 쓴다 |
| G3e | code 유효 시간 | 확인됨(10분, OAuth 공통 문서) | U9 "The temporary code will expire after 10 minutes." (GitHub App 전용 페이지 U1 에는 없음) |
| G3f | code 1회용 | **확인 안 됨** | U9·U1 모두 말하지 않는다. 한 번만 교환한다고 가정하고 재시도하지 않는다 |
| G4a | `GET /user/installations` 주소·인자·응답 모양 | 확인됨 | U7 `per_page` "The number of results per page (max 100)." 기본 30, `page` 기본 1. 응답 `total_count`(필수), `installations[]` 의 `id`·`account`(Simple User 또는 Enterprise)·`repository_selection`(`all`\|`selected`) 필수 |
| G4b | 포함 기준 | 확인됨(문구 그대로) | U7 "Lists installations of your GitHub App that the authenticated user has explicit permission (:read, :write, or :admin) to access." 소유한 저장소·협업자인 저장소·조직 멤버십으로 닿는 저장소를 포함 |
| G4c | 조직 설치에서 **관리자가 아닌 구성원**도 목록에 보이는가 | **확인 안 됨** | "explicit permission"이 저장소 권한(read 이상)이라 구성원도 보일 수 있다는 정도만 읽힌다. 문서가 구성원·관리자를 구분해 적지 않는다. → 계획의 "목록에 있으면 저장"은 "이 사용자가 그 설치의 저장소에 접근할 수 있다"를 증명할 뿐 **설치한 사람이라는 증명은 아니다** (설계 영향, 아래) |
| G4d | 사용자 권한(user permissions) 설정이 따로 필요 없는가 | **확인 안 됨** | U7 페이지에서 토큰 권한 요구 문장을 찾지 못했다. U1 은 "사용자 토큰은 앱과 사용자가 둘 다 가진 권한만 가진다"는 일반 설명뿐. P1 에서 앱 설정 변경 없이 되는지 실제로 본다(P4) |
| G4e | 인가를 확인하는 방법으로 이 호출을 권한 | 확인됨 | U4 "Bad actors can hit this URL with a spoofed `installation_id`." / "should not rely on the validity of the `installation_id` parameter" / 설치한 사용자의 user access token 을 만들어 "check that the installation is associated with that user" 하라고 권고. 모범 사례 문서: "use the `GET /user/installations` REST API endpoint regularly to verify which organizations a user access token has access to" |
| G5 | 사용자 토큰 폐기 `DELETE /applications/{client_id}/token` | 확인됨 | U8 "This endpoint requires Basic authentication"(client_id=사용자 이름, client_secret=비밀번호), "Do not send an `Authorization: Bearer` header", 본문 `access_token`(필수), 204·422, 설명이 "a GitHub application with an OAuth authorization"을 포함 |
| G6a | `setup_action`의 값(`install`\|`update`\|`request`) | **확인 안 됨** | 읽은 공식 문서에 `setup_action` 자체가 없다 (U4 도 "Not mentioned") |
| G6b | `request`(조직 소유자 승인 대기)일 때 `installation_id`가 없다 / `update`일 때 `code`가 온다 | **확인 안 됨** | 공식 문서 없음. 커뮤니티 글(https://github.com/orgs/community/discussions/42351)은 승인 대기 시 `setup_action=request`에 설치 번호가 없다고 하나 공식이 아니라 근거로 쓰지 않는다 |
| G7 | 만료형 사용자 토큰 | 확인됨 | U1 `expires_in` "The value will always be `28800` (8 hours).", `refresh_token`(`ghr_`) "If the access token doesn't expire, this parameter will be omitted.", `refresh_token_expires_in` 15897600(6개월). U11 "The user access token expires after eight hours, and the refresh token expires after six months." 갱신 토큰은 1회용("Once you use a refresh token, that refresh token and the old user access token will no longer work."). 우리는 토큰을 쓰고 바로 버리므로 갱신은 필요 없다. 설정 이름은 `Expire user authorization tokens`(U2, 기본 켜짐 권장) |
| G8 | Callback URL 이 여러 개일 때 `redirect_uri` | 확인됨 | U5 "최대 10개", 여러 개면 `redirect_uri`로 고르고 없으면 첫 번째. U1 "This must be a match to one of the URLs you provided as a "Callback URL"". 설치 중 OAuth 의 자동 이동은 **첫 번째** Callback URL 로 간다(U1) → 우리 콜백 주소를 **맨 첫 줄**에 둔다. 교환 때 `redirect_uri`는 코드를 받은 주소와 같게 보낸다(U9). 와일드카드 일치는 옵션이고 2026-08-03 이전 단일 URL 앱은 기본 켜짐 — 끄기를 권장(U5) |
| G9a | Client secret 만드는 화면 | 확인됨(경로) | 앱 설정(Developer settings > GitHub Apps > Edit)의 "Client secrets" 아래 **Generate a new client secret**, "Client ID" 옆에 값 표시 (REST 인증 문서·"Login with GitHub" 튜토리얼 안내) |
| G9b | Client ID 형식 | **확인 안 됨** | 읽은 문서에 형식(`Iv…`)이 없다. App ID 와 Client ID 는 다르다는 경고만 있음 |
| G9c | 사용자 토큰 접두사 | 확인됨 | U13: 사용자 액세스 토큰 `ghu_`, 갱신 토큰 `ghr_` |
| G10a | authorize 주소와 인자 | 확인됨 | U9·U1 (2026-11-28 다시 읽음): `GET https://github.com/login/oauth/authorize`. `client_id` "Required"(U1 "The client ID for your GitHub App."), `redirect_uri` "Strongly recommended"("The URL in your application where users will be sent after authorization", 생략하면 첫 Callback URL, U1 "must match" 등록된 Callback URL), `state` "Strongly recommended"(U9 "An unguessable random string. It is used to protect against cross-site request forgery attacks.", U1 "the value should contain a random string to protect against forgery attacks"). 그 밖에 `login`·`allow_signup`·`scope`·`prompt`·`code_challenge(_method)` 가 있으나 우리는 `client_id`·`state`(+설정에 있으면 `redirect_uri`)만 쓴다 |
| G10b | 돌아올 때 쿼리에 `code`·`state` | 확인됨 | U9 "a temporary `code` in a code parameter as well as the state you provided in the previous step in a `state` parameter." U1 "provide a `code` query parameter", 보낸 `state` 는 그대로 돌려준다. U9 "If the states don't match, then a third party created the request, and you should abort the process." |
| G10c | 사용자가 승인을 거절했을 때 돌아오는 쿼리 | **확인 안 됨** | 웹 애플리케이션 흐름 설명(U9·U1)에 거절 때의 `error` 등 쿼리가 없다. (`access_denied` 는 device flow 에만 적혀 있다.) 코드는 `code` 없음을 `github_unverified` 로 닫는다(P4 에서 실제 거절 쿼리를 본다) |
| G11 | 이미 앱을 승인한 사용자가 authorize 주소를 열면 승인 화면 없이 바로 `redirect_uri` 로 돌려보내지는가 (우리는 토큰만 폐기하고 사용자의 앱 승인은 남긴다) | **확인 안 됨** | 읽은 문서에 명시가 없다. 일반적인 OAuth 웹 흐름 동작이라 그럴 것으로 보이나 근거를 읽지 못했다. 그렇다면 공격자의 authorize 주소를 피해자가 열기만 해도 한 번의 방문으로 `gh_claim` 이 끝나는데, D7 의 쿠키 nonce 가 `state` 를 시작한 브라우저에 묶어 그 경우를 막는다. 코드는 이 사실에 기대지 않는다(P4 에서 한 번 승인한 계정으로 authorize 주소를 열어 본다) |
| G12 | D7 쿠키 nonce(`dw_gh_nonce`, HttpOnly, SameSite=Lax, Path=`/api/accounts/github`)가 GitHub 가 우리 Setup URL·Callback URL 로 돌려보내는 요청(교차 사이트 최상위 GET 리다이렉트)에 실려 오는가. 브라우저가 설치·authorize 화면에서 쿠키를 지우거나 막지 않는가 | **확인 안 됨** | SameSite=Lax 쿠키가 교차 사이트 최상위 GET 이동에 실린다는 일반 브라우저 동작에 기댄 설계다 - 실제 GitHub 와 브라우저(웹·앱 시스템 브라우저)로 설치 → 돌아오기까지 해 본 적이 없다. 안 실리면 연결이 항상 `github_error` 로 닫힌다(fail closed). P4 에서 확인한다 |

## 설계에 영향을 주는 것 (Task 1 결과)

1. **G1b 확인 안 됨 + G2 다름 → Task 1 멈춤 규칙 발동.** 콜백 쿼리에 `installation_id`가 온다는 공식 근거가 없고, `state`는 돌아온다는 보장이 없다. 확정된 것은 "Callback URL 로 `code`가 온다"뿐이다. 그래서 `code`→사용자 토큰→`GET /user/installations` 로는 **"이 사용자가 접근할 수 있는 이 앱의 설치들"**을 알 수 있어도, 그중 어느 것이 **이번에 설치한 것**인지 콜백만으로는 모른다.
2. 계획의 G2 대안(콜백이 `code` 없이 오면 서명된 `gh_claim` state 를 실어 `https://github.com/login/oauth/authorize?client_id=…&state=…`로 보내기)은 **`code` 없이 온다는 전제(Setup URL 을 쓰는 모드)**와 맞는다. 설치 중 OAuth 를 켜지 않고 Setup URL(공식으로 `installation_id` 가 오는 쪽, U4)을 두고, 그 콜백에서 우리 서명 state 로 authorize 로 다시 보내는 구성이면 `installation_id`는 공식 근거가 있다. authorize 주소의 인자 `client_id`와 `state` 중 **`state` 돌려받기는 웹 애플리케이션 흐름에서 문서화됨**(U9 "If the `state` value returned doesn't match the one you sent… abort")이므로 이 길이 더 단단하다. 단 `https://github.com/login/oauth/authorize` 의 정확한 인자(`client_id`, `redirect_uri`, `state`)는 U1 의 예시 외에는 아직 개별 확인이 필요하다.
3. G4c: 설치 목록에 있다는 것은 "접근 가능"이지 "설치자"가 아니다. 계획의 소유권 규칙을 "목록에 있고 + 그 `installation_id`가 서명된 우리 state 로 이 사용자에게 묶여 있음"으로 쓰는 편이 안전하다 (소유자 결정 필요).
4. G5 확인됨 → 계획대로 `finally`에서 폐기 호출을 넣는다. G7 확인됨 → 갱신 불필요.
5. G3d·G3f 때문에 교환 코드는 HTTP 상태와 상관없이 본문 `error`를 먼저 보고, `code`를 재시도하지 않는다.
6. (구현됨, 보안 관문 Task 3) 위 2번의 길로 만들었다: 설치 중 OAuth 요청은 끄고 Setup URL(`/api/accounts/github/callback`)에서 서명 `gh_claim` state 를 실어 authorize 로 보내며, 돌아오는 `/api/accounts/github/oauth-callback` 이 `code`·`state`(G10b)로 `GET /user/installations`(G4)를 확인해 저장한다. 확인 안 됨으로 남은 G1b·G2·G6·G10c·G4c·G4d·G3d·G3f·G9b 는 모두 `github_unverified`/`github_error` 로 **닫히는** 쪽으로 쓰였고 P4(실제 GitHub 연결)에서 눈으로 확인한다.

## 실제로 본 것

**2026-11-29 첫 실제 연결 (소유자, 로그인 켬, D7 쿠키 흐름 포함)**: 웹(`http://127.0.0.1:5173`)에서 연결을 시작해 GitHub 설치 → authorize → 우리 콜백까지 끝까지 통과했고, DB 에 실제 설치가 `claim_verified_at` 이 찍힌 채 저장됐다 (G12 - 시작 때 심은 Lax 쿠키가 GitHub 의 리다이렉트를 거쳐 콜백까지 왔다는 뜻이다). 화면에서 본 오류는 없다고 소유자가 확인했다.

- **아직 따로 관찰하지 않은 것**: G1b(Setup URL 쿼리에 `installation_id`·`setup_action`), G2(`state` 돌아옴)의 개별 쿼리 목록, G6(조직 승인 대기), G10c, G11(이미 승인한 사용자가 authorize 를 열면 승인 화면 없이 돌아오는가)은 흐름이 통과했다는 사실로는 확정되지 않는다 - 각각 따로 확인하고 적는다.
- 개발 중 주소 조건: GitHub App 의 Redirect URI·Setup URL 이 웹을 여는 주소(`127.0.0.1:5173`)와 같은 호스트여야 한다 (D7 쿠키가 호스트에 묶인다).

## 함정

- 설치 중 OAuth 를 켜면 Setup URL 칸이 막힌다. 지금 Setup URL 로 쓰는 `/api/accounts/github/callback`이 Callback URL 로 옮겨 간다.
- Callback URL 이 여러 개면 설치 직후 자동 이동은 첫 번째로 간다.
- `installation_id`는 위조될 수 있다(U4) — 단독으로 믿지 않는다.
- Client secret 은 요청 본문으로만 보낸다. 주소·argv·로그에 쓰지 않는다. `DELETE /applications/{client_id}/token`은 Bearer 가 아니라 Basic 이다.
