# 배포 마법사 앱 (Expo)

기존 FastAPI 서버(`uvicorn main:app --port=8081`)에 붙는 모바일 앱이다. 서버 코드는 바꾸지 않고, 웹과 같은 API만 쓴다.
이 폴더는 독립 패키지다. `app/` 밖의 파일을 가져오지 않는다.

## 준비

```bash
cd app
npm install
cp .env.example .env     # 서버 주소를 환경에 맞게 고친다
```

`EXPO_PUBLIC_API_BASE_URL` (기본값 `http://localhost:8081`)

| 실행 환경 | 값 |
|---|---|
| 웹 | `http://localhost:8081` |
| 안드로이드 에뮬레이터 | `http://10.0.2.2:8081` |
| 실제 폰 | PC 의 LAN 주소 (같은 와이파이, 방화벽에서 8081 허용) |

계정 연결 화면의 템플릿 내려받기 링크(`/api/accounts/aws/template`)는 서버가 준 상대 경로에 이 주소를 붙여 연다. 그래서 `localhost` 로 빌드한 앱은 실제 폰에서 이 링크를 열 수 없다. 폰에서 쓰려면 위 표의 LAN 주소로 빌드해야 한다. GitHub 설치를 마친 뒤 GitHub 이 부르는 콜백(서버의 `/github/callback`)이 설치를 저장한다. 그래서 GitHub 앱에 등록된 콜백 주소가 **폰의 브라우저에서 열려야** 한다. 열리지 않으면 설치가 저장되지 않아 앱으로 돌아와도 아무것도 바뀌지 않는다 (앱은 `아직 설치가 확인되지 않았습니다 ...` 안내를 보이고, 그 경우 PC 에서 연결해야 한다). 앱은 콜백이 보내는 `?connected=github` 페이지를 쓰지 않고, 앱으로 돌아오면 목록을 다시 읽는다 (아래 "플랫폼별로 다르게 한 것").

값은 빌드할 때 코드에 박힌다. 바꾼 뒤에는 `npx expo start --clear` 로 다시 켠다.
서버는 기본이 인증이 꺼진 로컬 전용이다 (1단계). 밖에 열지 않는다. 로그인 코드는 있다 (`src/auth/`, 화면은 `app/login.js`·`app/me.js`·`app/delete-account.js`). 서버가 로그인 필수(`auth_required`)로 켜져 있을 때만 로그인 화면이 열리고, 꺼져 있으면 지금처럼 바로 쓴다 (`AUTH_ENABLED` 기본은 `false`이고 이 앱 작업은 켜지 않았다). 서버가 로그인을 열어 두었으면(`login_available`) 끈 서버에서도 목록의 `로그인` 칩으로 로그인할 수 있다. 이 저장소에서 로그인을 켠 서버나 실제 기기로 돌려 보지는 못했다 (아래 "로그인 (2026-11-28)").

**Google 로그인은 네이티브 모듈이 들어간 EAS 빌드(APK)에서만 된다. Expo Go 는 네이티브 모듈이 없어 지원하지 않는다** (`expo-dev-client` 는 이 앱에 설치돼 있지 않다. 개발 클라이언트를 쓰려면 따로 설치해야 한다) (앱은 `개발 빌드에서만 Google 로그인을 할 수 있습니다 ...` 안내를 보인다). 안드로이드는 `@react-native-google-signin/google-signin` 17.0.0 의 무료(Original) API 를 쓰고, 이 판은 안드로이드에서 옛 Google Sign-In SDK 를 쓴다 (라이브러리 README: `It uses the legacy Google Sign-In SDK on Android`, 현대 구현은 유료 판). 지원 종료 시점은 라이브러리 문서로 따로 확인해야 한다 (verify against the library docs). 라이브러리 호출은 `src/auth/google.js` 한 파일에만 있고, 웹 번들은 `google.web.js`(GIS)·`GoogleWebButton.web.js` 를 쓴다. 앱은 웹 클라이언트 ID 만 `configure` 에 넘기고 (서버가 안드로이드 로그인의 `aud` 로 웹 클라이언트 ID 를 받는다), `app.json` 의 플러그인에는 옵션이 없다 (`iosUrlScheme` 은 iOS 전용이라 넣지 않았다).

`.env` 는 커밋하지 않는다 (`app/.env` 는 `.gitignore` 에 있다). Windows PowerShell 에서는 `cp` 대신 `Copy-Item .env.example .env` 를 쓴다.

웹으로 띄운 앱(`npx expo start --web --port 8082`)이 실제 서버를 부르면 서버의 CORS 가 막는다. 서버는 기본으로 `http://localhost:5173`, `http://127.0.0.1:5173` 에서 온 요청만 받기 때문이다 (`CORS_ORIGINS`). 웹에서 실제 서버로 붙여 보려면 서버 `.env` 의 `CORS_ORIGINS` 에 `http://localhost:8082` 를 더한다. **로그인도 마찬가지다**: 웹 번들의 로그인·갱신·로그아웃은 쿠키(`dw_refresh`)를 쓰고 서버가 쿠키로 온 요청의 `Origin` 이 `CORS_ORIGINS` 에 있는지 확인하므로(없으면 403), 이 주소가 없으면 앱 웹 번들에서 로그인할 수 없다. Google Cloud 의 웹 클라이언트에도 승인된 JavaScript 원본으로 `http://localhost:8082` 를 등록해야 GIS 버튼이 동작한다. 안드로이드는 브라우저가 아니라서 CORS 가 걸리지 않는다. 모의 API 로 확인한 방법은 아래 "확인한 것과 못 한 것"에 있다.

## 실행

```bash
npx expo start --port 8082   # API 서버가 8081 을 쓰므로 Metro 는 다른 포트로 띄운다. QR 코드를 Expo Go 로 읽거나, a / i / w 키로 에뮬레이터·웹을 연다
npx jest                 # 로직 테스트 (서버·기기 필요 없음)
npx expo export --platform web   # 웹 번들이 만들어지는지 확인 (dist/)
```

## 폴더

```
app/              Expo Router 화면 (파일 이름이 주소)
src/api.js        서버 호출 (웹의 api.js 와 같은 의미)
src/constants.js  상태·환경변수·분석 라벨 (웹 constants.js 와 같은 값)
src/envGroups.js  환경변수 행 묶음 규칙
src/databaseLogic.js  DB(RDS) 화면의 순수 로직 - 라벨·문구·요청 모양·카드 요약·비용 줄 (웹 `features/deploys/ui/databaseLogic.js` 와 같다)
src/fullstackLogic.js  "화면 + API" 선택의 순수 로직 (웹 `features/stacks/ui/fullstackLogic.js` 와 같다)
src/theme.js      색 토큰, 간격, useColors()
src/components/   화면 조각 (StatusBadge, AdvicePanel, FullstackOption, ConnectionPicker, NoConnectionHint, StepProgress, LogTerminal, ExplainCard, IssueHistory, EndpointCard, EnvVarsCard, EnvRow, DatabaseCard, DatabaseQuestionCard, DeleteDbPanel, PolicyChoice, DbCostLines, ui)
src/components/accounts/  계정 연결 화면 조각 (BlockCard, AddBlockForm, FormModal, AwsBox, AwsGuide, AwsUpdateGuide, GithubBox, ExistingPicker, GuideParts)
src/accounts/     계정 연결 상수·문구(constants, notices), 고른 블록 저장(pickedBlock), 외부 링크·복사(external)
src/gallery/      갤러리 순수 로직(logic)·서버 호출(api)·브라우저 열기(open)·배포 상세의 공개 카드(PublishCard) (웹 `features/gallery/ui/` 와 같은 의미)
src/components/gallery/  갤러리 화면 조각 (StateBadge, FeedbackForm, FeedbackItem, ReportModal, PublishForm)
src/auth/         로그인 (AuthProvider 로그인 상태·경로 보호 입력, session 토큰 보관·단일 갱신, tokenStore 보안 저장소의 리프레시, google·google.web·GoogleWebButton·googleError Google 로그인 어댑터, platform 플랫폼 이름, logic 순수 규칙, userData 사용자별 저장값 정리)
src/confirm.js    확인 창 (앱은 Alert, 웹은 브라우저 confirm)
src/hooks/        usePolling (주기 호출, 백그라운드에서는 멈춤, STOP_POLLING 으로 중단), useOnForeground (앱이 다시 앞으로 올 때 한 번 부름), useUnreadCount (안 읽은 알림 수), usePushSetup, useNotificationRouting
src/ops/          인시던트·알림 상수와 문구(constants), 시각·타임라인(format), 앱 링크 검사(links), 푸시(push, notifications, notifications.web), 알림 설정 문구(notificationSettings)
src/components/ops/  HealthBar, HealthDot, ProblemBanner, IncidentCard, IncidentFacts (인시던트 `이름 | 값` 줄), IncidentTabs (문제·원인 탭 줄), IncidentTimeline, NotificationItem, BellButton, QuickLinks, PushPermissionGuide, PushSetupCard, NotificationKinds (알림 종류 6개 2열 타일 + `설명 보기`)
src/components/SettingSwitch.js  설정 스위치 한 줄 (배포 설정·알림 설정이 같이 씀, `compact` 로 여백·설명 글을 줄임)
src/components/SettingTile.js    설정 타일 한 칸 (제목 + 스위치, 알림 종류가 씀)
src/components/Text.js           한글 어절 줄바꿈을 켠 `Text` 래퍼 (모든 화면이 `react-native` 대신 이걸 씀, 아래 "줄바꿈 (계획 G)")
src/components/FitScreen.js      한 화면 틀 (화면 높이를 채우는 ScrollView, 안전망)
src/components/FooterSlot.js     설정 화면 맨 아래 안내 자리 (아래 "한 화면 규칙")
```

## 화면 (C1·C2 2026-11-09, D2 2026-11-10)

| 경로 | 화면 | 웹에서 같은 화면 |
|---|---|---|
| `/` | 배포 목록 (진행 중 3초, 아니면 15초마다 갱신) | `/` 의 목록 |
| `/new` | 새 배포: 주소 입력 → `분석` → 결과 패널 → `이 레포로 배포` | `/` 의 새 배포 폼 + 분석 패널 (S-20) |
| `/deploys/[d_id]` | 배포 상세: 진행 단계(`DB 준비` 칸은 `db_mode` 가 `create` 이거나 그 단계에 있을 때만), 주소, 로그, 해설, 이력, 다시 배포·멈춤·다시 켜기·삭제, 환경변수 카드 (S-19), DB 카드·DB 선택 카드·삭제 방식 패널 (M7, 아래 "DB(RDS) 화면"), 갤러리 공개 카드 (M11, `PublishCard` - `running`·`stopped`·`failed`·`needs_input` 에서만. 로그아웃이면 안내 + `로그인`(서버를 부르지 않음), 공개 전 + 실행 중이면 `갤러리에 공개`(제목 `n/60`·소개 `n/200` 입력은 팝업, 비었거나 넘치면 요청 없이 안내), 공개 중이면 상태 배지·`의견 N개`·제목·소개 + `갤러리에서 보기`(`/gallery/:g_l_id`)·`수정`(팝업, 바뀐 게 없으면 `저장` 막힘)·`공개 끄기`(확인 창이 달린 의견 수를 말하고 의견·신고도 함께 지워진다고 알림), 신고로 숨겨졌으면 안내만, 내 상태를 받지 못하면 오류 + `다시 시도`. 머리 오른쪽 `?`(갤러리 공개). 카드는 한 줄 요약과 버튼만 둬서 상세 화면 길이를 거의 늘리지 않는다). 진행 중이거나 로그가 들어오면 1.5초, `running` 이면 30초마다 다시 받고(새 문제 카드·헬스 점이 나타나도록), 다른 화면에서 돌아오면 한 번 더 받는다. 404(지워진 배포)는 한국어 안내 + `돌아가기` 로 멈춘다 | `/deploys/:d_id` |
| `/incidents/[i_id]` | 인시던트 상세 (D2, 계획 G 에서 탭 2개로 나눔): 탭 줄(`문제`·`원인`, 처음엔 `문제`) 아래 가운데 상자에 선택한 탭이 나온다. **문제 탭**: `배포`(`#번호`)·`문제`(상태 배지)·`날짜`(`11월 9일`)·`시간`(`12:12`)·`원인`(원인 종류 이름) 한 줄씩 `이름 | 값` (해결됐으면 `해결` 줄 하나 더), 진행 중(`open`·`recovering`)이면 안내 글, `마법사가 한 일` 타임라인(감지, 재시작·되돌리기 시도와 결과, 해결·확인 필요). **원인 탭**: 한 줄 요약(머리글) + 원인·고칠 곳(복사)·해야 할 일. 탭 밖 아래에는 최근 24시간 헬스체크 막대, 안내, 버튼이 고정된다. 진행 중이면 5초마다 갱신하고 `resolved`·`needs_action` 이 되면 멈춘다. 불러오기가 실패하면 404 일 때 멈추고, 그 밖의 실패는 5→10→20→30초로 늘려 가며 다시 시도한다. `needs_action` 이면 `다시 배포`·`멈춤`(확인 창)·`그대로 두기`. 앱이 스스로 하는 조치는 없고 모두 사용자가 누른 버튼이다. 한 화면에 맞춤: 위 탭 줄 고정, 가운데 상자(탭 내용)만 넘칠 때 스크롤, 아래 헬스 막대·버튼 고정. 탭을 바꾸면 가운데 상자의 스크롤은 맨 위로 돌아간다. 아래로 당겨 새로고침은 그대로 (아래 "한 화면 규칙") | 웹 대응은 계획 E 에서 만들었다 (`docs/ui-spec.md` "4. 운영 화면"). 웹에는 탭이 없다 |
| `/notifications` | 알림 목록 (D2): 안 읽은 것은 굵게, 누르면 읽음 처리(`POST /notifications/{n_id}/read`)하고 인시던트·배포 화면으로 이동, `모두 읽음`, `더 보기`(`after` 로 이어 받기), 아래로 당겨 새로고침 | 웹 `/notifications` |
| `/notification-settings` | 알림 설정 (D2): 메일·푸시 스위치, 알림 종류 6개 스위치(바꾸면 전체 종류 배열을 `PATCH /notifications/settings` 로 보냄). 푸시 줄에서만 OS 권한을 묻는다 (아래 "푸시 알림"). 한 화면에 맞춤: 종류는 2열 타일이고 종류별 설명은 `설명 보기` 를 눌러야 펼친다 (스크린리더에는 항상 읽힘), 저장·오류 안내는 맨 아래 자리 (아래 "한 화면 규칙"). 360×740 에서는 설명을 펼치거나 오류 안내가 2줄이면 안 맞아 스크롤된다 | 웹 `/notification-settings` |
| `/deploy-settings/[d_id]` | 배포 설정 (D2): `새 커밋이 오면 자동 재배포`·`문제가 생기면 자동 복구` 스위치. 바꾼 항목만 `PATCH /deploys/{d_id}/settings` 로 보낸다 (실패하면 그 스위치만 되돌림). 배포 상세의 `설정` 버튼으로 들어간다. 한 화면에 맞춤: 안내는 맨 아래 자리 (아래 "한 화면 규칙") | 웹 `/deploys/:d_id/settings` |
| `/accounts` | 계정 연결 (C2): 블록 카드 목록(추가·삭제·`선택`), 블록마다 AWS 상자(7단계 안내, 역할 ARN, 연결 확인, 스택 업데이트 안내, 템플릿 파일 삭제, 연결 해제, 기존 계정 고르기)와 GitHub 상자(설치 열기, 돌아오면 확인, 연결 해제, 기존 계정 고르기). 아래로 당겨 새로고침 | `/accounts` (M6, B-01~B-07) |
| `/login` | 로그인 (S-01, 로그인 화면 계획): 한 화면(`FitScreen`)에 Google 로그인 버튼(웹 번들은 GIS 버튼), 끈 서버면 `로그인하지 않고 계속`. 서버가 로그인 필수일 때 로그인하지 않으면 모든 화면이 이쪽으로 온다 | `/login` |
| `/me` | 내 정보 (S-15): 이름·이메일·사진과 메뉴(별명 줄 아래 `내 갤러리 글`·`갤러리 통계`·`내 데이터 내려받기`·`알림 설정`·`로그인 기기`·`배포 오류 모음`·`계정 삭제`). 목록 머리 밑 이름 줄(이름 + `로그아웃`)의 이름으로 들어온다. 로그아웃은 목록의 이름 줄에서 (확인 창 뒤, 푸시 기기 등록도 해제), 서버에서 못 끝냈으면 이 화면이 안내를 보인다. 개인 토큰 화면은 없다 (웹에서 만든다) | `/me` |
| `/delete-account` | 계정 삭제 (S-16, 로그인 화면 계획): 확인 창 뒤 삭제, 409 면 살아 있는 서비스 버튼, 성공하면 결과와 남은 ECR 저장소 목록, 남은 DB 자원 줄 목록과 안내 (`leftover_database_resources`) | `/me` 의 `계정 삭제` 카드 |
| `/gallery` | 갤러리 목록 (2026-12-16 탭·필터: 로그인하면 맨 위 칩 `전체`·`내 글`·`좋아요한 글`(`?scope=mine|liked` 로도 열림, 내 글 탭의 숨김 카드는 `숨김됨` 배지), 정렬 칩 아래 `언어`·`상태` 칩 줄 - 모두 검색·정렬·더 보기와 함께 가고 빈 결과는 탭·필터별 안내 문구, 오류 아님) (M11, 로그인 없이 열림 - 로그인이 필요한 서버에서도 `authRoute` 가 통과시킨다): 카드(제목·소개·언어·상태 배지·`의견 N개`), 운영 중 + https 일 때만 `열기`(`Linking.openURL`), 카드를 누르면 상세, `더 보기`(`after` = 마지막 `g_l_id`, 한 쪽 20장을 꽉 채웠을 때만), 아래로 당겨 새로고침. 목록은 자기 상자 안에서 스크롤한다. 머리 오른쪽 `?`(갤러리). 들어가는 곳: 목록 보조 줄의 `갤러리` 칩, 로그인 화면의 `갤러리 둘러보기` | `/gallery` |
| `/gallery/[g_l_id]` | 갤러리 상세 (M11): 위 고정(제목·소개·상태·`열기`·`이 서비스 신고`는 로그인한 비주인만) / 가운데 `의견` 상자(안에서만 스크롤, 주인 답글은 한 단계 들여쓰기, 숨겨진 의견은 흐리게 `숨겨진 의견`) / 아래 고정(의견 쓰기: 종류 `댓글`·`개선 제안` + 본문 `n/500`, 로그아웃이면 `로그인` 버튼 -> `/login`). 의견마다 `신고`(사유 팝업, 비우면 null)·주인 전용 `숨기기`·`답글`. 번호가 바뀌면 화면을 key 로 새로 만들어 옛 응답이 새 화면을 덮지 못한다. 404 와 올바르지 않은 번호는 한국어 안내 + `돌아가기`. 본문은 `Text` 로만 그린다(HTML·링크 없음) | `/gallery/:g_l_id` |
| `/gallery-stats` | 갤러리 통계 (2026-12-16): 합계 카드(`공개 글 N개 · 좋아요 · 접속 · 의견`)와 글별 줄(제목, 수, 숨김이면 `숨김됨`, 누르면 상세), 끌어당겨 새로고침 | `/me` 의 `갤러리 통계` |
| `/login-devices` | 로그인 기기 (2026-12-16): 기기 이름·플랫폼·마지막 사용 시각 줄마다 `끊기` → 줄 안 `그대로 두기`/`끊기` 확인 → `DELETE /api/me/sessions/{id}`, 404 면 안내 후 목록 새로 받기. 서버가 지금 기기를 알려 주지 않아 머리 안내에 "지금 쓰는 기기를 끊으면 로그아웃" | `/me` 의 `로그인 기기` |
| `/errors` | 배포 오류 모음 (웹 `/errors` 와 같은 목록): `GET /api/explains/catalog`(로그인 필요)를 받아 요약 목록 + 검색 입력 하나. 요약을 누르면 원인·조치가 펼쳐진다(`accessibilityHint` 에도 안내). 목록은 자기 안에서 스크롤, 긴 글은 `Text` 로 어절 줄바꿈. 불러오는 중·실패(`목록을 불러오지 못했습니다` + `다시 시도`)·빈 목록·검색 결과 없음 문구. 규칙이 늘면 서버만 고쳐도 목록이 늘어난다(앱 새 빌드 불필요). 들어가는 곳: 내 정보 메뉴의 `배포 오류 모음`. 기기 확인은 하지 못했다(jest·`expo export` 만) | `/errors` |

목록 머리줄에는 알림 종(`🔔`, 안 읽은 수 배지 `99+` 까지)과 `＋ 새 배포` 가 있고, 그 밑 줄에 `계정 연결`·`알림 설정` 칩이 있다. 끝나지 않은 인시던트가 있는 배포는 목록 위에 `{레포}에 문제가 있습니다 · 자동 복구 중` (자동 복구가 꺼져 있거나 인시던트가 `needs_action` 이면 `확인이 필요합니다`) 배너가 한 줄씩 나오고 누르면 인시던트 화면으로 간다. `running` 카드에는 헬스 점이 붙는다. 배포 상세에는 인시던트 카드가 있다. 목록은 화면에 다시 올 때마다 새로 읽는다. `/new` 는 `계정 연결` 에서 `선택`한 블록(없으면 쓸 수 있는 블록이 하나뿐일 때 그것)을 미리 고르고, 쓸 수 있는 연결이 없으면 `계정 연결 열기` 안내를 보여 준다. `계정 연결` 에 다녀와 다시 보이면 연결 목록을 다시 읽는다 (직접 고른 선택은 덮지 않고, 고른 블록이 사라지거나 쓸 수 없게 되면 선택과 분석 결과를 비운다).

없는 것: 인시던트 목록 화면(상세만 있다), 스토어 빌드(EAS), 운영 에이전트, 오프라인 저장, 생체 인식 잠금, GitHub·AWS 에서 앱으로 돌아오는 딥링크, 웹의 "PC에서 이어서 하기" 같은 링크. 앱 이름과 번들 ID(`app.json`)는 임시값이다.


### 갤러리 링크 공유·탭·통계, 내 정보 줄 (2026-12-16)

웹 `docs/ui-spec.md` 6절의 같은 이름 항목과 같은 서버 규칙·문구이고(`src/gallery/logic.js`·`src/auth/logic.js` 가 웹 `logic.js`·`authLogic.js` 와 같은 의미, `galleryLogic.test.js`·`authLogic.test.js` 가 같은 기대값을 겨룬다), 다른 점만 적는다. ① 상세 `링크 복사`: 공유 시트(`Share.share`, `src/gallery/share.js`)로 `BASE_URL`(같은 서버가 웹 화면도 낸다) + `/gallery/{id}` 절대 주소를 보내고, 이 기기에서 공유를 못 쓰면(`failed`) 같은 주소를 선택 가능한 글로 안내에 보인다. 클립보드 복사는 하지 않는다. ② `내 데이터 내려받기`(`src/auth/ExportRow.js`): `GET /api/me/export` 의 JSON 을 보기 좋게 들여써 공유 시트의 글로 넘긴다(파일 저장 없음, 웹은 `deploy-wizard-export-YYYYMMDD.json` 파일). 429 는 서버의 남은 초 문구 그대로. ③ 알림 설정은 이미 있어 `/me` 줄만 유지했다. ④ 탭·필터는 칩 줄(웹은 선택칸). 확인: `npx jest`(galleryLogic·authLogic·galleryApi·GalleryScreens·GalleryMeExtras·MeScreen) 와 `npx expo export --platform web` 통과. 실제 폰·공유 시트·칩 줄 배치(320~360pt)는 확인하지 못했다.

## 로그인 (2026-11-28, 로그인 화면 계획, `test`에 합침)

화면 규칙과 웹과 다른 점은 `docs/ui-spec.md`의 "앱" 로그인 절, 서버 쪽은 `docs/api-spec.md`의 "인증 공통"·"Auth". 여기서는 앱을 돌리는 사람이 알아야 할 것만 적는다.

- **개발 빌드가 필요하다.** 안드로이드 Google 로그인은 네이티브 모듈(`@react-native-google-signin/google-signin` 17.0.0)이라 Expo Go 에서는 되지 않는다. 앱은 `개발 빌드에서만 Google 로그인을 할 수 있습니다 (Expo Go 는 지원하지 않습니다)`를 보인다. `expo-dev-client`·`eas.json`(개발 빌드 `development`: 개발 클라이언트 APK, `preview`: 내부 배포 APK)·`android.package`(`com.kjfcvx12.deploywizard`)는 2026-11-28 에 넣었고, **EAS 프로젝트 연결(`extra.eas.projectId`)과 빌드는 소유자가 해야 한다** (푸시 상태가 `no_project`인 것과 같은 이유). 순서(모두 `app/` 에서): `npx eas-cli login` → `npx eas-cli init` → `npx eas-cli build --profile development --platform android` → `npx eas-cli credentials` 로 서명 키 SHA-1 확인 → Google 콘솔에서 유형 Android 클라이언트(패키지 이름 + SHA-1) → `.env` 의 `GOOGLE_CLIENT_ID_ANDROID`. 웹 번들(`npx expo start --web --port 8082`)은 Google Identity Services 버튼을 쓰므로 개발 빌드 없이 된다.
- **소유자가 준비할 것**: 서버 `.env` 의 `GOOGLE_CLIENT_ID_WEB`(앱도 이 웹 클라이언트 ID 를 `configure`에 넘긴다)·`AUTH_JWT_KEY`·`AUTH_ALLOWED_EMAILS`, 안드로이드 OAuth 클라이언트(패키지 이름 + 개발 빌드 서명 키의 SHA-1, 서버 `GOOGLE_CLIENT_ID_ANDROID`), 웹 번들로 시험하면 `CORS_ORIGINS` 와 Google 웹 클라이언트의 승인된 JavaScript 원본에 `http://localhost:8082`. 서명 키·클라이언트 ID 가 맞지 않으면 안드로이드가 `DEVELOPER_ERROR`를 내고 앱은 `Google 로그인 설정이 맞지 않습니다 (앱 서명 SHA-1·OAuth 클라이언트 확인)`를 보인다.
- **토큰**: 액세스는 메모리에만, 리프레시 원문은 `expo-secure-store`(키 `dw-refresh`)에만 둔다. `AsyncStorage`에는 로그인 토큰이 없고, 사용자마다 달라지는 저장값(`dw-picked-block`, 푸시 기기 번호 `dw-push-device`)은 로그아웃·계정 삭제 때 지운다 (`dw-push-card-dismissed`는 기기 단위라 남긴다). 웹 번들은 보안 저장소가 웹을 지원하지 않아 쿠키를 쓴다.
- **iOS 는 로그인을 지원하지 않는다** (`src/auth/platform.js`의 `loginPlatform()`이 `null`). 다시 넣을 때 할 일은 `docs/app-web/README.md`의 "iOS 를 다시 넣을 때 할 일".
- 앱 `src/auth/logic.js`는 웹 `features/auth/ui/authLogic.js`와, `src/auth/session.js`는 웹 `shared/ui/session.js`와 같은 의미를 옮겨 적은 것이다 (앱은 `app/` 밖을 가져오지 않는다). 한쪽을 고치면 다른 쪽도 고친다.

**확인한 것**: `npx jest` 1290개 통과 (보안 저장소·Google 라이브러리·내비게이션·`fetch`는 목, 보고된 값이고 Task 12 에서 다시 돈다), `npx expo export --platform web` 통과.
**확인 못 한 것**: 실제 Google 로그인(안드로이드 개발 빌드, 웹 번들 GIS), 서버가 안드로이드 `id_token`의 `aud`(웹 클라이언트 ID)를 받아들이는지, 실제 기기·에뮬레이터, 로그인을 켠 서버와의 왕복, 로그인 뒤 푸시 다시 등록과 로그아웃 때 기기 해제의 실제 서버 반영, 앱을 껐다 켜도 로그인이 유지되는지, 웹 번들의 `inert`(jest 로 못 본다), `/login`·`/me`·`/delete-account`의 360×740·390×844 한 화면 맞춤 (모의 API Playwright 는 Task 12 예정). 무료 판 라이브러리가 쓰는 옛 Google Sign-In SDK 의 지원 종료 시점도 라이브러리 문서로 따로 확인해야 한다.

## 한 화면 규칙 (계획 F, 2026-11-15)

내용이 정해진 화면 세 개(`/deploy-settings/[d_id]`, `/notification-settings`, `/incidents/[i_id]`)는 스크롤·슬라이드 없이 한 화면에 다 보이게 했다. 서버·API·문구·동작은 그대로이고 배치와 접기만 바꿨다.

- **맞추는 화면 / 스크롤하는 화면**: 위 세 화면만 맞춘다. 목록(`/`), 알림 목록, 배포 상세(로그·환경변수), 새 배포(분석 결과), 계정 연결(7단계 안내)은 내용 길이가 데이터에 따라 정해지므로 그대로 스크롤한다.
- **`FitScreen`** (`src/components/FitScreen.js`): 화면 높이를 채우는 `ScrollView` (선택 prop `onAvailableHeight(h)`: 안쪽 여백을 뺀 내용 영역 높이를 알려 준다). 내용이 화면보다 작으면 스크롤되지 않고, 큰 글꼴·작은 화면에서 넘칠 때만 스크롤된다 (안전망 - 어떤 경우에도 글이 잘리지 않는다). 인시던트 상세는 여기에 끌어당겨 새로고침(`refreshControl`)을 그대로 단다.
- **`FooterSlot`** (`src/components/FooterSlot.js`): 설정 두 화면의 맨 아래 안내 자리. 평소엔 `변경은 누르는 즉시 저장됩니다 ...` 글이고 저장 성공·오류 안내가 있으면 그 자리를 안내가 대신한다. 안내가 위쪽에 쌓이지 않고, 한 줄 안내일 때는 자리 높이가 거의 변하지 않는다 (두 줄 이상의 오류는 키가 커진다). 오류 안내가 뜰 때만 `scrollToEnd` 로 내리고 (넘칠 때만 의미가 있다) 저장 성공 안내는 화면을 움직이지 않는다.
- **설정 화면 배치**: 알림 설정은 메일·푸시 줄을 `SettingSwitch compact`(안쪽 여백·설명 글을 줄임, 44pt 이상)로, 알림 종류 6개를 `ops/NotificationKinds` 의 2열 `SettingTile`(제목 + 스위치만, 줄 전체가 스위치)로 놓는다. 배포 설정은 기존 `SettingSwitch` 줄 그대로이고 안내만 맨 아래로 옮겼다.
- **접는 것은 알림 종류 설명뿐**: 종류별 설명(`KIND_HINT`)은 처음엔 접혀 있고 `설명 보기` 를 누르면 펼쳐진다 (`설명 닫기` 로 다시 접음). 같은 설명이 스크린리더용 `accessibilityHint` 로는 늘 읽힌다 (네이티브 기준 - react-native-web 은 `accessibilityHint` 를 내보내지 않는다). 다른 문구는 접지 않는다.
- **인시던트 상세 배치** (계획 G 에서 탭으로 바뀜): 위 고정(`문제`·`원인` 탭 줄) / 가운데 상자(선택한 탭의 내용: 문제 탭은 사실 줄 + `마법사가 한 일` 타임라인, 원인 탭은 요약 + 원인·고칠 곳·해야 할 일 - 넘칠 때만 상자 안에서 스크롤, 탭을 바꾸면 상자를 새로 만들어 맨 위로) / 아래 고정(헬스 막대·오류·안내·버튼). 예전의 맨 위 요약 카드(요약·배지·메타)는 없다 - 요약은 원인 탭, 배지·날짜·시간은 문제 탭 줄이 대신한다. 안내가 생기면 가운데 상자가 줄어든다 (측정한 경우에는 화면이 넘치지 않았다). 높이는 이렇게 정한다: `FitScreen` 의 `onAvailableHeight` 가 안쪽 여백을 뺀 내용 영역 높이를 알려 주고, 화면이 위 고정 묶음·아래 고정 묶음을 `onLayout` 으로 재서 가운데 상자에 `maxHeight = max(160, 사용 가능 높이 - 위 - 아래 - 간격 둘)` 을 건다 (측정이 하나라도 없으면 제한하지 않는다). 위·아래가 너무 커서 160 도 못 줄 때는 바깥 `FitScreen` 이 스크롤을 받는다.. 가운데 상자에서는 원인 등을 카드로 나누지 않고 얇은 줄로 나눈다 (`IncidentExplain flat`).
- **측정으로 찾은 문제**: 처음 배치(`flex: 1`)는 jest 로는 통과했지만 웹 번들에서 어디서도 맞지 않았다. `flex: 1` 의 기준 높이(`flex-basis: 0%`)가 높이가 정해지지 않은 스크롤 틀 안에서 내용 높이로 풀려 가운데 상자가 내용만큼 커졌다 (복구 중 1207/780, 가장 긴 경우 2132/780). 웹 번들에서는 가운데 상자와 그 안의 `ScrollView` 를 `flexGrow: 1, flexShrink: 1, flexBasis: 0` 으로 바꿔 고쳤다. 네이티브(Yoga)는 부모 높이가 정해지지 않으면 `flexBasis` 를 무시하므로 같은 방법이 통하지 않는다 (전체 검토에서 yoga-layout@3 으로 재현: 뷰포트 780, 안쪽 내용 900 이면 내용 높이 1254 로 버튼이 화면 밖). 그래서 네이티브에서는 위의 `onLayout` 측정 → `maxHeight` 방식을 쓰고, 웹의 `flexBasis: 0` 은 그대로 둔다. 이 방식은 yoga-layout@3 스크래치 스크립트로만 검증했고 실제 기기에서는 재지 않았다. 레이아웃은 jest 로 증명할 수 없다.

**측정 (웹 번들만)**: `npx expo export --platform web` 번들을 Playwright 로 열고 `/api` 를 모의해, `FitScreen` 의 `scrollHeight / clientHeight`(맞으면 `scrollHeight ≤ clientHeight`)를 쟀다. 390×844(안쪽 780)와 360×740(안쪽 676), 라이트·다크 숫자는 같았다. 긴 글(90자 ARN, 5-6줄 원인, 2줄 서버 오류)을 모의로 넣었다.

| 화면 상태 | 390×844 | 360×740 |
|---|---|---|
| 배포 설정: 기본 / 스위치 오류(2줄) | 맞음 (780/780) | 맞음 (676/676) |
| 알림 설정: 기본 / 저장 안내 | 맞음 (780/780) | 맞음 (676/676) |
| 알림 설정: 설명 펼침 | 맞음 (780/780) | **안 맞음 (774/676)** |
| 알림 설정: 오류 안내(2줄) | 맞음 (780/780) | **안 맞음 (690/676)** |
| 인시던트: 복구 중 / `needs_action` / 아주 긴 경우 2가지 | 모두 맞음 (780/780), 가운데 상자만 스크롤 | 모두 맞음 (676/676) |
| 인시던트: `다시 배포` 를 누른 뒤 (버튼이 `배포 보기` 하나, 안내 띠 생김; 보통·아주 긴 경우) | 맞음 (780/780), 가운데 상자 414 → 380 으로 줄고 안쪽 상자 스크롤, 버튼 아래 끝 828/844 | 맞음 (676/676), 상자 286 → 252, 버튼 아래 끝 724/740 |
| 인시던트: 짧은 내용 (원인 한 줄, 타임라인 1건), 복구 중 / `needs_action` | 맞음 (780/780), 안쪽 상자 445·561 / 380 으로 아직 스크롤 | 맞음 (676/676), 445·561 / 252 |

(위 표의 인시던트 칸은 계획 F 의 맨 위 요약 카드 배치로 잰 값이다. 탭으로 바꾼 뒤의 값은 `docs/worklog/2026-11-15.md` "Plan G measurement".) 안 맞은 두 칸은 안전망 스크롤이 받아 전부 보인다 (계획이 허용한 범위). 아주 긴 인시던트에서도 맨 아래 버튼의 아래쪽 끝이 화면 안이었다 (390 에서 828/844·778/844, 360 에서 724/740·674/740). 가로 넘침 없음(`scrollWidth ≤ innerWidth`), 44pt 미만 터치 대상 없음(헤더 뒤로 가기 제외), 콘솔 경고·오류는 의도한 모의 400 뿐. (계획 F 때는 `npx jest` 33 파일 1027 테스트였다. 이후 계획 G 에서 구현자가 보고한 값은 앱 jest 35 파일 1057 테스트, 웹 44 이다.) 자세한 숫자는 `docs/worklog/2026-11-15.md` "Plan F measurement".

**확인 못 한 것**: 실제 안드로이드 기기와 에뮬레이터의 네이티브 레이아웃(웹 번들만 쟀다. 인시던트 상세의 `onLayout` → `maxHeight` 방식은 yoga-layout@3 스크래치 스크립트로만 확인했다), 글꼴 배율 1 초과, 가로 방향, 태블릿. 웹에서는 푸시 미지원 안내 상자가 알림 설정에 늘 있어서 위 숫자는 상자가 있는 쪽(더 엄격한 쪽)이다. 상자가 없는 네이티브 상태는 재지 않았다. 맞았을 때 `scrollHeight == clientHeight` 라서 남는 높이가 얼마인지는 이 숫자로 알 수 없다 (남는 칸은 `flexGrow` 가 채운다).

## 푸시 알림 (D2)

코드: `src/ops/push.js` (상태 읽기·등록·해제·알림 탭 경로), `src/hooks/useNotificationRouting.js` (루트 레이아웃에서 한 번: 앞에서 받은 알림 표시, 알림 탭 이동, 꺼져 있다가 눌러 켠 첫 실행), `src/hooks/usePushSetup.js` + `PushSetupCard` (배포가 `running` 일 때 한 번 보이는 안내 카드), `PushPermissionGuide` (S-17), `app/notification-settings.js` (알림 설정, 목록의 `알림 설정` 칩).

- 권한은 **버튼에서만** 묻는다: 알림 설정의 푸시 줄(안내의 `알림 켜기`)과 `running` 배포 상세의 안내 카드. 앱 시작·화면 열림·카드 표시는 묻지 않는다.
- 푸시 토큰은 `POST /api/devices` 로만 보낸다. 화면·로그·저장소·오류 문장에 넣지 않는다. 저장소에는 서버가 돌려준 기기 번호(`p_d_id`, 키 `dw-push-device`)만 둔다. 안내 카드를 닫은 기록은 `dw-push-card-dismissed`.
- EAS 프로젝트 id 는 `Constants.expoConfig.extra.eas.projectId` (없으면 `Constants.easConfig.projectId`)에서 읽는다. 소유자가 2026-11-28 에 `npx eas-cli init`으로 프로젝트를 만들어 `app.json` 의 `extra.eas.projectId`·`owner` 가 들어 있다 (`eas init`이 파일 전체를 다시 포맷하고 `extra.router`도 써 넣어서, 이 두 값만 남기고 원래 모양으로 되돌려 적었다). 없으면 상태가 `no_project` 이고 앱이 "스토어 빌드 준비(EAS 프로젝트 연결)가 필요하다"고 안내한다 (나머지 기능은 그대로). 푸시 토큰은 이 프로젝트 id 로 받는다 — 개발 빌드를 만들어 기기에서 확인하기 전까지 실제 푸시는 확인 못 했다.
- 알림 탭은 `data.link` 가 `deploywizard://deploys/{n}` 또는 `deploywizard://incidents/{n}` 일 때만 그 화면으로 보낸다. 다른 값은 모두 무시한다 (`ops/links.js` 의 `parseAppLink`).
- 설정 화면의 푸시 스위치는 서버의 `notify_push`(모든 기기 공통)가 켜져 있고, **이 기기가 준비됐을 때**(권한이 허용이고 저장된 `p_d_id` 가 있을 때)만 켜진 것으로 보인다. 이 기기가 준비되지 않았으면 서버 값이 켬이어도 꺼진 것으로 보인다. 그래서 준비되지 않은 기기에서는 모든 기기 공통인 `notify_push` 를 끌 수 없다 (권한이 아직 허용되지 않았으면 켜기가 `알림 켜기` 안내를 거치고, 권한이 이미 허용돼 있는데 이 기기만 등록되지 않았다면 스위치를 켜는 즉시 안내 없이 등록한다. 이 기기에서 끄는 것은 서버 값과 기기 등록을 함께 끈다). 화면에 "이 설정은 모든 기기에 적용됩니다"가 적혀 있다.
- 웹에서는 `expo-notifications` 를 번들에 넣지 않는다 (`src/ops/notifications.web.js`) - 불러오기만 해도 콘솔 경고가 나서다. 웹의 푸시 상태는 `unsupported` 다.
- `expo-device` 는 쓰지 않는다 (공식 설정 문서가 요구하지 않는다). 그래서 "실제 기기가 아님"을 따로 가려내지 않고, 시뮬레이터·에뮬레이터에서는 OS 와 `getExpoPushTokenAsync` 가 되는 만큼만 된다.

**Expo Go 제한 (설치된 패키지의 경고문):** `app/node_modules/expo-notifications/src/DevicePushTokenAutoRegistration.fx.ts` 에는 "Push notifications (remote notifications) are unavailable in Expo Go on Android since SDK 53. Local notifications remain available. Use a development build for push notifications", `src/warnOfExpoGoPushUsage.ts` 에는 "... functionality provided by expo-notifications was removed from Expo Go with the release of SDK 53. Use a development build instead of Expo Go." 라고 적혀 있다 (원문 그대로, 패키지 버전이 바뀌면 달라질 수 있다). 로컬 알림은 Expo Go 에서도 된다. 그래서 푸시는 개발 빌드(`expo-dev-client`/EAS Build) 또는 실제 기기 빌드에서만 시험할 수 있고, Expo Go 에서는 안드로이드 푸시가 오지 않는다.. 푸시는 Expo 푸시 서비스와 EAS 프로젝트 id 가 있어야 하며, 이 저장소에서는 한 번도 돌려 보지 못했다.

**확인한 것 (푸시, 목 테스트와 모의 웹):** `npx jest` 로 `expo-notifications` 를 목(mock)으로 바꾼 테스트 - 권한은 버튼에서만, 등록 한 번(연타 포함)·해제(404·오프라인 허용), 토큰이 화면·콘솔·저장소·오류에 없음, 알림 탭 경로 표(허용·허용 밖·다른 스킴·`data` 없음·문자열 아님·첫 실행), 설정 스위치 적용·되돌림, 안내 카드 조건. `expo export --platform web` 빌드, 웹 번들을 Playwright(390x844, 라이트·다크)로 열어 `/api/**` 를 모의하고 목록 `알림 설정` → 설정 화면(푸시 줄에 `unsupported` 안내) → 메일·종류 스위치 PATCH 본문 확인 → 실패 되돌림 → 뒤로.
**확인 못 한 것 (전부, 푸시):** 실제 안드로이드 기기·에뮬레이터에서의 실행, 실제 OS 권한 창과 설정 열기, 실제 `getExpoPushTokenAsync` 와 Expo 푸시 서비스로 보낸 알림, 알림 채널(안드로이드), 앞에서·뒤에서·꺼진 상태에서 알림을 눌렀을 때의 실제 이동(특히 첫 실행에서 `router.push` 가 내비게이션 준비 전에 불리는지), 실제 백엔드·SMTP. 푸시는 검증되지 않았다.

## DB(RDS) 화면 (M7, 2026-12-07)

웹 `docs/ui-spec.md` "DB(RDS) 화면 (M7)" 을 앱으로 옮겼다. 문구는 웹과 같고 (`src/databaseLogic.js`, 어긋나면 드리프트 시험이 실패한다), 서버·API 는 그대로다 (`POST /api/deploys/{d_id}/database`, `POST .../database/stop`, `DELETE /api/deploys/{d_id}?db_policy=&confirm_drop=`, `POST /api/pricing/estimate`).

| 어디 | 무엇 |
|---|---|
| 상세, `needs_input` + DB 감지(`database.state` `detected`) + 아직 답 안 함(`db_mode` 없음) | `DB를 만들지 먼저 골라 주세요 ...` 안내 + `DatabaseQuestionCard`: 삭제 방식 3택(처음 `snapshot`, 고른 것의 설명), DB 비용 줄, 눌러서 [DB 만들기](방식 포함)·[DB 없이 계속] 두 버튼과 그 아래 [취소]. 이 동안 환경변수 카드는 숨는다. `none`·`create` 로 답한 뒤 다시 입력 대기가 되면 DB 를 다시 묻지 않고 환경변수 카드가 보인다 (`dbNeedsQuestion`) |
| 상세, DB 가 만들어졌거나 흔적이 있을 때 | `DatabaseCard`: 상태 배지, `접속 주소` 호스트:포트, 스냅샷 이름, `삭제할 때` 방식. 서버가 주지 않는 비밀번호·비밀 ARN·접속 URL 은 화면에 쓰지 않고, 혹시 와도 `dbCardSummary` 가 걸러 낸다. 멈춘 배포인데 DB 가 `available`·`snapshotting` 이면 [DB 멈춤 다시 시도] |
| 상세, 삭제 | 지울 DB 가 있으면(`dbHasLive`) 확인 창(`Alert`) 대신 `DeleteDbPanel` 이 화면 맨 아래에 열린다 (Alert 는 고르기·입력칸을 못 담는다): 방식 3택과 설명 셋 모두, `drop` 이면 레포 이름(`owner/repo`)을 똑같이 쳐야 [삭제]가 열리고 `confirm_drop=true` 를 보낸다. DB 를 처리한 응답(`database`)이면 `삭제했습니다` 결과(서버 문구 + 방식별 문장)를 먼저 보이고 [목록으로]. DB 가 없거나 `detected` 면 예전 확인 창 그대로 |
| 상세, 상태 `provisioning_db` | 배지 `DB 준비 중`, 단계 막대의 `DB 준비` 칸, 진행 중이라 1.5초 폴링 |
| `/delete-account` 결과, `/accounts` 의 블록 삭제·AWS 연결 해제 | `leftover_database_resources` 가 있으면 `남아 있는 DB 자원` 줄 목록과 `AWS 콘솔의 RDS·Secrets Manager 에서 ...` 안내 (계정 화면은 알림 한 덩이) |

한 화면 규칙: 호스트 이름·스냅샷 이름·남은 자원 줄·정책 설명은 모두 줄바꿈되고 (`numberOfLines`·말줄임 없음, 웹 번들은 `wrapAnywhere`), 접힌 곳이 없다. DB 비용 줄은 웹의 표 대신 줄마다 이름 위·요금 아래로 쌓는다. 새 배포 화면의 분석 DB 영역(웹 `DatabaseOption`)과 비용 패널 연동은 앱에 비용 패널이 없어 옮기지 않았다 (DB 선택은 배포 뒤 입력 대기에서 묻는다. `dbCreateOptions`·`dbAdviceCreatable` 은 옮겨 두었으나 화면에서 쓰지 않는다).

확인 못 한 것: 실제 기기·에뮬레이터·웹 번들에서의 배치(긴 호스트 줄바꿈, 패널이 열릴 때 맨 아래로 스크롤, 키보드가 이름 칸을 가리는지), 실제 서버와의 왕복. jest(`databaseLogic*.test.js`, `DatabaseParts.test.js`, `DeployDetailDatabase.test.js`, 계정·삭제 화면 시험)만 돌렸다.

## 화면 + API (M8, 2026-12-09)

웹 `docs/ui-spec.md` "화면 + API 영역" 을 앱으로 옮겼다. `/new` 의 분석 결과에서 "추천 이유" 아래, "예상 비용" 위에 있고 분석 응답 `fullstack` 이 `null` 이면 그리지 않는다. 바꿀 곳이 있으면 둘 중 하나를 고르기 전까지 `이 레포로 배포` 가 잠기고 버튼들 밑에 이유가 나온다 (버튼의 `accessibilityHint` 도 같은 글). 바꿀 곳이 없으면 "함께 배포"가 미리 골라져 있다. 고른 값은 `app_mode` 로 보내고, 주소·브랜치·연결이 바뀌거나 새 분석을 시작하면 비운다. 긴 경로는 줄바꿈하고 자르지 않는다.

확인 못 한 것: 실제 기기·에뮬레이터·웹 번들에서의 배치, 실제 서버와의 왕복. jest(`fullstack.test.js`, `NewDeploy.test.js`)만 돌렸다.

## 갤러리 초안·화면 이미지 (M11 미리 채우기, 2026-12-16)

- 공개 폼은 처음 열릴 때 `GET /api/gallery/prefill/{d_id}` 초안으로 제목·소개를 채운다(`prefillToForm`, 이미 적은 글은 덮지 않고 받지 못하면 빈 채로 둔다). 목록 카드(제목 위)·상세(소개 아래, 높이 96)·공개 카드(공개 중)에 `ScreenshotImage`(16:10 고정, 왜곡 없이 `cover`, 없으면 `화면 없음`)가 서버의 `screenshot_url` 을 `BASE_URL` 에 붙여 보이고, 운영 중이면 `열기` 링크가 함께 있다. 게시 직후 자동 캡처를 3초 간격 최대 10번 다시 받아 기다린다.
- **앱에는 [화면 직접 올리기]가 없다.** 이미지 선택기(`expo-image-picker`)가 필요한데, 그 의존성을 넣으면 네이티브 모듈이 바뀌어 EAS 빌드를 다시 해야 한다(현재 설치본에는 OTA 로 못 넣는다). 직접 올리기는 웹에서만 된다. 기기(실제 폰)에서의 이미지 표시는 확인하지 못했다.

## 갤러리 검색·정렬·좋아요·별명 (2026-12-16)

- 목록 머리에 검색칸과 정렬 칩(`최신순`·`좋아요순`·`접속자순`), 카드·상세에 게시자 별명·게시일·접속자·좋아요(로그인 시 버튼). 주인(`owner_deploy_id`)은 상세에서 [화면 다시 찍기]와 제목·소개 수정(`PublishCard`)을 쓴다. 별명은 내 정보(`me`) 메뉴 카드의 `갤러리 별명` 줄(`src/auth/NickRow.js`)에서만 고친다.
- **앱에는 [화면 직접 올리기]를 넣지 않았다.** 이미지 선택기(`expo-image-picker`)가 새 네이티브 모듈이라 EAS 빌드를 다시 해야 하고, 현재 설치본에는 OTA 로 넣을 수 없다. [화면 다시 찍기]는 서버가 하므로 새 빌드 없이 된다. 직접 올리기는 웹에서만 되고, 앱에 넣으려면 `expo-image-picker` 추가 + 새 빌드가 먼저다.
- 확인: `npx jest`(galleryLogic·galleryApi·authLogic·GalleryScreens·MeScreen·PublishCard·NickRow) 와 `npx expo export --platform web` 통과. 실제 폰에서는 확인하지 못했다.

## 웹과 겹치는 파일

문구와 상수는 웹 파일을 보고 옮겨 적은 것이라, 한쪽을 바꾸면 반대쪽도 같이 바꿔야 한다 (앱은 `app/` 밖의 파일을 가져오지 않는다).

| 앱 | 웹 |
|---|---|
| `src/api.js` | `features/deploys/ui/api.js`, `features/envvars/ui/api.js`, `features/advice/ui/api.js`, `features/pricing/ui/api.js` (`estimate` 만) |
| `src/databaseLogic.js` | `features/deploys/ui/databaseLogic.js` (+ `features/pricing/ui/costLogic.js` 의 `formatUsd`) - `src/__tests__/databaseLogic.drift.test.js` 가 웹 파일을 읽어 같은 입력에 같은 출력인지 겨룬다 (앱 전용 `dbLeftoverNotice` 만 예외) |
| `DatabaseCard`, `DatabaseQuestionCard`, `DeleteDbPanel`, `PolicyChoice`, `DbCostLines` | `DatabaseCard.jsx`, `DatabaseQuestionCard.jsx`, `DeleteDialog.jsx`, `DatabaseOption.jsx`(삭제 방식 고르기), `DbCostLines.jsx` (`features/deploys/ui/`) |
| `src/fullstackLogic.js`, `components/FullstackOption` | `features/stacks/ui/fullstackLogic.js`, `FullstackOption.jsx` - `src/__tests__/fullstack.test.js` 가 웹 파일을 읽어 같은 동작인지 겨룬다 |
| `src/constants.js` (상태 이름·진행 단계·`needs_input`·환경변수 종류·분석 라벨) | `features/deploys/ui/constants.js`, `features/envvars/ui/constants.js`, `features/advice/ui/constants.js` |
| `app/index.js`, `app/new.js`, `app/deploys/[d_id].js` | `DeployListPage.jsx`, `DeployForm.jsx`, `DeployDetailPage.jsx` |
| `StatusBadge`, `StepProgress`, `LogTerminal`, `IssueHistory` | 웹의 같은 이름 `.jsx` (`features/deploys/ui/`) |
| `AdvicePanel`, `EnvVarsCard`, `EnvRow` | `features/advice/ui/AdvicePanel.jsx`, `features/envvars/ui/EnvVarsCard.jsx` |
| `app/accounts.js`, `components/accounts/*` (`AwsBox`, `GithubBox`, `AwsGuide`, `AwsUpdateGuide`, `BlockCard`) | `features/accounts/ui/AccountsPage.jsx`, `AccountBox.jsx`, `AwsStackGuide.jsx`, `AwsStackUpdateGuide.jsx` |
| `src/accounts/constants.js` (상태 라벨, 확인 문구), `notices.js`, `pickedBlock.js` | `features/accounts/ui/` 의 같은 문구, `pickedBlock.js` |
| `src/api.js` 의 `accountApi` | `features/accounts/ui/api.js` |
| `src/gallery/logic.js`, `src/gallery/api.js` | `features/gallery/ui/logic.js`, `constants.js`, `api.js` (`publishCardState`·`unpublishConfirmText`·`publishFormChanged`·`showsPublishCard` 포함) - `src/__tests__/galleryLogic.test.js` 가 웹 `tests/web/galleryLogic.test.js` 와 같은 경우·같은 기대값을 겨룬다 |
| `app/gallery/index.js`, `app/gallery/[g_l_id].js`, `components/gallery/*` (`FeedbackForm`, `FeedbackItem`, `ReportModal`, `StateBadge`) | `GalleryListPage.jsx`, `GalleryDetailPage.jsx`, `FeedbackForm.jsx`, `FeedbackItem.jsx`, `ReportDialog.jsx` |
| `components/gallery/ScreenshotImage.js` | `features/gallery/ui/ScreenshotView.jsx` |
| `src/gallery/PublishCard.js`, `components/gallery/PublishForm.js` | `PublishCard.jsx`, `UnpublishDialog.jsx` (확인 창은 `confirmAction`, 켜기·수정 폼은 팝업) |
| `src/errorCatalog/logic.js`, `app/errors.js`, `components/errors/ErrorCatalog.js` | `features/explains/ui/logic.js`(`filterCatalog`), `ErrorCatalogPage.jsx` - `src/__tests__/ErrorCatalog.test.js` 가 웹 `tests/web/errorCatalog.test.js` 와 같은 경우를 겨룬다 |
| `helpTopics.js` 의 `GALLERY_LIST_HELP`, `GALLERY_DETAIL_HELP`, `PUBLISH_HELP` | `features/gallery/ui/helpTopics.js` 의 `list`, `detail`, `publish` |

상태 값은 `CLAUDE.md` 의 "Status values" 와 같아야 한다 (바꾸면 모델 주석, `pipeline.py`, 웹 `constants.js`, 앱 `src/constants.js`).

## 플랫폼별로 다르게 한 것

- 로그는 `FlatList` 가 아니라 `ScrollView` 다 (페이지 스크롤 안에 `FlatList` 를 넣으면 RN 이 중첩 경고를 내고 웹에서는 자체 스크롤이 사라졌다). 최대 500줄만 들고 있다.
- 확인 창(멈춤·삭제)은 앱에서 `Alert.alert`, 웹에서 브라우저 `confirm`(없으면 취소로 본다). 안전한 쪽(`그대로 두기`)이 먼저다.
- 키보드: 상세·새 배포 화면은 스크롤 되는 폼이고 스크롤을 `KeyboardAvoidingView`(`behavior="height"`)로 감쌌다 (SDK 58 은 화면 끝까지 그려서 기본 화면 줄이기가 안 먹을 수 있다). **안드로이드 키보드 처리는 구현만 했고 기기에서는 확인하지 못했다.** 헤더 높이만큼의 `keyboardVerticalOffset` 은 주지 않았다 (0).
- 아래 여백: 목록·새 배포·상세 화면의 스크롤 끝에 `react-native-safe-area-context` 의 하단 안전 영역(`insets.bottom`)을 더한다.
- 고정폭 글꼴: 모든 곳이 `theme.js` 의 `monoFont`(`monospace`)를 쓴다 (환경변수 카드, 로그, 해설 원문, Dockerfile 상자, 분석 패널의 앱 폴더). 기기에서의 글꼴 모양은 확인하지 못했다.
- 웹 전용 줄바꿈 `wrapAnywhere` (긴 이름이 가로로 넘치지 않게). 앱에서는 아무 효과가 없다.
- 폴링은 `usePolling` 이 하고, 앱이 백그라운드면 멈췄다가 돌아오면 한 번 바로 부른다. 더 부를 필요가 없으면 `STOP_POLLING` 을 돌려준다.
- 주소 복사는 `expo-clipboard`, 주소 열기는 `Linking` 이다.
- 계정 연결 화면 (C2):
  - 블록은 웹처럼 한 장씩 넘기지 않고 세로 카드 목록이다 (카드마다 `선택`). 웹의 화살표로 계정을 넘겨 보는 부분은 `이미 연결한 계정에서 고르기` 버튼(목록에서 하나 고르면 `PATCH /connections/{c_id}`)으로 바꿨다.
  - GitHub·AWS 에서 앱으로 되돌아오는 딥링크는 없다. `계정 연결` 로 설치 주소를 열고 안내 문구를 보여 준 뒤, 앱이 다시 앞으로 올 때(`AppState`) 목록을 한 번 다시 읽는다. 새 설치가 이 블록에 이어져 있으면 `연결 확인` 을 한 번 자동으로 부른다. 돌아왔는데도 설치가 없으면 `아직 설치가 확인되지 않았습니다 ...` 안내를 보이고(앱 전용, 복귀마다 한 번) 기다림은 그대로 둔다. 서버의 GitHub 앱 콜백 주소를 폰에서 열 수 없으면 설치가 저장되지 않는다 (위 "준비").
  - 바깥 링크(콘솔 열기, GitHub 설치)는 `https://` 로 시작할 때만 연다. 아니면 `주소를 열 수 없습니다`. 템플릿 내려받기만 서버가 준 상대 경로를 API 주소에 붙여 연다.
  - ExternalId 는 `계정 연결` 응답에서만 오고, 안내 창이 열려 있는 동안만 화면 상태에 있다. 주소·경로 인자·저장소·로그·오류 문장·접근성 라벨에 넣지 않고, 창이 닫히면 지운다 (복사 버튼 라벨은 `<계정 이름> ExternalId 복사`).
  - 고른 블록은 `AsyncStorage` 에 번호(`c_id`)만 저장한다. 읽기에 실패하면 없는 것으로 본다.
  - 안내 창은 RN `Modal` 이다. 맨 위 오른쪽에 `닫기` 가 있고 `나중에` 와 같다. 안드로이드(edge-to-edge)에서는 제목 줄이 상태 표시줄 밑으로 들어가지 않게 위쪽 안전 영역만큼 띄운다. 오류·알림은 화면 맨 위에 보이도록 스크롤을 올린다 (창 안의 오류는 창 안에 둔다).
- 환경변수 값은 쓰기 전용이다: 저장에 성공하면 입력을 비우고, 로그·주소·오류 문장에 넣지 않는다. `database` `cache` `external_api` `secret` 종류에는 값 입력 칸이 없다 (서버가 501).

## 줄바꿈 (계획 G, 2026-11-15)

한글이 줄을 넘길 때 글자 중간이 아니라 어절(띄어쓰기) 단위로 끊기게 했다. 한 어절이 한 줄보다 길 때(ARN·URL 등)만 어쩔 수 없이 끊긴다.

- **웹**(`shared/ui/styles.css`): `body` 에 `word-break: keep-all` 과 `overflow-wrap: break-word`. 코드·로그 상자의 `break-all` 은 그대로다 (`tests/web/koreanWrap.test.js` 가 둘 다 지킨다).
- **앱**: `src/components/Text.js` 의 `Text` 래퍼. 웹 번들(`Platform.OS === 'web'`)에서는 기본 스타일 `wordBreak: 'keep-all'`, `overflowWrap: 'break-word'` 를 깔고(호출자 `style` 이 이긴다).
- **규칙**: 모든 화면·컴포넌트는 `react-native` 가 아니라 이 래퍼에서 `Text` 를 가져온다. `src/__tests__/Text.test.js` 의 가드 테스트가 `app/` 과 `src/` 의 `.js` 파일에서 `import { ..., Text, ... } from 'react-native'` 를 찾아 하나라도 있으면 실패시킨다.
- **안드로이드는 처리하지 않았고 확인하지 못했다.** 한글 어절 줄바꿈을 켜는 RN 공식 prop 이 없어 이 계획은 안드로이드에 아무것도 하지 않았다 (보이지 않는 연결 문자를 글자 사이에 넣는 방법은 문자열을 바꾸고 긴 글에서 넘칠 위험이 있어 기기에서 확인하기 전에는 쓰지 않기로 했다). 안드로이드에서는 글자 중간에서 줄이 바뀔 수 있다고 보아야 한다.
- **확인한 것**: 웹 번들(Chromium, react-native-web)에서만 쟀다 (인시던트 상세는 계획 G 에서, 나머지 화면은 아래 "가로 넘침 훑기"). 모의 API, 390×844 라이트·다크와 360×740 라이트. 공백으로 나눈 낱말 66-139개씩을 `Range.getClientRects` 로 보니 한 낱말이 두 줄에 걸친 경우가 0 이었고, 90자 ARN 은 상자 안에서 세 줄로 끊겨 넘치지 않았다. 숫자는 `docs/worklog/2026-11-15.md` "Plan G measurement".
- **래퍼를 거치지 않는 것**: `TextInput` 과 내비게이션 헤더 제목은 `Text` 래퍼를 쓰지 않는다.
- **가로 넘침 훑기** (2026-11-15, `fix/overflow-sweep`): 줄바꿈 규칙을 전역으로 건 뒤 `min-width: 0` 이 없는 칸이 넘치는지 쟀다. 웹 번들 + 모의 `/api` + Chromium 에서 긴 한글 낱말 48자·ARN 90자·긴 레포·브랜치·환경변수 이름·긴 서버 문장을 넣어 `scrollWidth <= innerWidth` 와 오른쪽 끝이 화면을 넘는 요소를 봤다.
  - **웹**(Vite 개발 서버, 라이트): `shared/ui/App.jsx` 의 모든 경로 - 목록, 새 배포 폼(연결 고르기·브랜치·분석 결과·분석 오류), 배포 상세 여섯 상태(환경변수 카드·인시던트 카드·Dockerfile·문제 이력 포함)와 멈춤·삭제 창, 배포 설정, 인시던트 두 건, 알림, 알림 설정, 계정 연결(블록 넷, 안내 창·스택 업데이트 창·삭제 창·알림), `/guide/github`·`/guide/aws` - 을 320·390·768·1280px 로 쟀다. 넘친 곳은 분석 결과 첫 줄의 `앱 폴더` 경로 한 곳뿐이었다 (320/390 에서 `scrollWidth` 627 > 305). `.advice > .row > *` 에 `min-width: 0` + `overflow-wrap: anywhere` 로 고쳤다 (한글 `keep-all` 때문이 아니라 띄어쓰기 없는 긴 경로 때문이었다). 나머지는 모두 `scrollWidth` 가 `clientWidth` 와 같았다. 가로 스크롤 상자로 의도된 것은 Dockerfile `pre` 하나.
  - **앱**(웹 번들, 360·390 라이트 + 390 다크): `/`, `/new`(연결·레포 칩·브랜치·분석 결과·분석 오류), `/deploys/[d_id]` 여섯 상태, `/deploy-settings/[d_id]`(오류 포함), `/incidents/[i_id]`, `/notifications`, `/notification-settings`(설명 펼침), `/accounts`(블록 넷, AWS 안내·역할 ARN 입력·스택 업데이트 안내, GitHub 확인 알림, 확인 실패 알림). 같은 `앱 폴더` 줄이 넘쳤다 (오른쪽 끝 579 > 345~375). `Text` 에 `wrapAnywhere` 를 더해 고쳤다. 고친 뒤 모든 칸에서 화면을 넘는 요소 0, 잘린 요소 0 (알림 본문 한 줄 말줄임 `numberOfLines={1}` 은 의도된 것으로 제외), 콘솔 경고·오류는 모의로 일부러 낸 400·500 뿐, 모의하지 않은 요청 0.
  - **재지 않은 것**: 실제 기기·서버·안드로이드, 웹의 다크 모드, 앱의 360 다크, OS 글꼴 배율, 가로 방향, 데이터가 훨씬 많은 목록(스크롤 길이), 실제 AWS·GitHub 가 돌려주는 값. 헤드리스 Chromium 의 세로 스크롤바 15px 때문에 `scrollWidth` 는 보통 `innerWidth - 15` 로 나온다 (넘침이 아니다). 숫자는 `docs/worklog/2026-11-15.md` "Overflow sweep".
- **확인 못 한 것**: 실제 안드로이드 기기와 에뮬레이터, 안드로이드 줄바꿈, OS 글꼴 배율 2배 (CSS zoom 은 대신할 수 없어 재지 않았다), 가로 방향. jest 는 레이아웃을 볼 수 없어 래퍼의 prop·style 과 가드만 확인한다.

## 확인한 것과 못 한 것

- 확인함 (2026-11-09):
  - (C1) `npx jest` 11 파일 229 테스트 통과 (API 클라이언트, 상수, 환경변수 묶음, 테마, 폴링 훅, 목록·새 배포·상세 화면, 분석 패널, 진행·로그·해설 조각, 환경변수 카드).
  - `npx expo export --platform web` 빌드 성공.
  - 웹 번들을 Playwright(390×844, 라이트·다크)로 열어 `/api/**` 를 모의하고 목록(`환경변수 2개 입력 필요`) → 새 배포 → 분석 → `이 레포로 배포` → 상세 `needs_input` → 값 저장·건너뛰기 → `이어서 배포`(처음 409, 다음 200)를 한 번 돌렸다. 가로 스크롤 없음(`scrollWidth` 390 = `innerWidth` 390). 마지막 라이트·다크 두 번의 실행에서 콘솔에 남은 것은 의도한 모의 409 뿐이었다 (내가 모의 라우트를 푼 뒤 생긴 연결 거부 로그는 뺐다). 웹 렌더링(react-native-web)은 실제 앱 동작의 대용품일 뿐이다.
- 확인함 - 계정 연결 (C2, 2026-11-09):
  - `npx jest` 20 파일 535 테스트 통과 (계정 연결 화면·상자·안내 창·`useOnForeground`·`/new` 기본 블록과 돌아왔을 때 다시 읽기·목록 갱신). 마지막 검토 뒤 수정(안내 창 위 여백, 콜백 안내, `/new` 다시 읽기, 고르기 창 닫는 순서, 저장된 선택 지우기 등) 포함.
  - `npx expo export --platform web` 빌드 성공.
  - 웹 번들을 Playwright(390×844, 다크 한 번, 라이트 한 번)로 열어 `/api/**` 를 모의하고 목록 → `계정 연결` → 빈 상태 → `＋ 블록 추가`(2개) → AWS `계정 연결` → 안내(복사 버튼, 콘솔 열기는 `https://` 만) → 역할 ARN → 확인됨 → GitHub `계정 연결`(`window.open` 대체) → 앱이 다시 앞으로 온 것을 흉내(`visibilitychange`) → 연결 확인 알림 → 목록 → `＋ 새 배포` 에서 고른 블록이 미리 골라지고 레포 목록 요청이 그 블록의 GitHub 번호로 가는 것까지 한 번 돌렸다. 가로 스크롤 없음(`scrollWidth` 390 = `innerWidth` 390, 모든 화면), 44 미만 터치 대상은 헤더 뒤로 가기(30)뿐, 콘솔 오류·페이지 오류 0, ExternalId 는 어느 요청 주소·본문·화면에도 없었다(안내 창이 닫힌 뒤 DOM 검사). 이 모의 확인은 실제 앱 동작의 대용품일 뿐이다.
- 확인함 - 인시던트·알림·설정 (D2, 2026-11-10):
  - `npx jest` 31 파일 965 테스트 통과 (API 클라이언트 `incidentApi`·`healthApi`·`notificationApi`·`deviceApi`, 링크 검사 `parseAppLink`, 안 읽은 수 훅, 인시던트 화면·헬스 막대·타임라인·카드·배너, 배포 설정, 알림 목록·종 배지, 푸시 상태·등록·해제, 알림 탭 경로, 알림 설정, 루트 레이아웃). `expo-notifications`·`fetch`·`AppState` 는 모두 목이다.
  - `npx expo export --platform web` 빌드 성공.
  - 웹 번들을 Playwright(390×844, 다크 한 번, 라이트 한 번)로 열어 `/api/**` 를 모의하고 한 번에 돌렸다: 목록(문제 배너 `자동 복구 중`, 종 배지 3, `계정 연결`·`알림 설정` 칩) → 인시던트 상세 `복구 중`(타임라인, 헬스 막대 `최근 24시간 정상 90%`, 다음 호출에서 모의 값이 `resolved` 가 되어 `해결됨` 으로 바뀌고 그 뒤 11초 동안 추가 호출 0) → `확인이 필요합니다` 배너 → `needs_action` 상세(버튼 3개, `멈춤` 확인 창에서 취소하면 `POST /stop` 0번) → 배포 상세 `설정` → 스위치(PATCH 본문이 바꾼 항목 하나뿐: `{"auto_redeploy":true}`) → 알림 목록(안 읽은 것 굵게 700, 읽은 것 400, 누르면 `POST /notifications/303/read` 1번과 `/incidents/5` 이동, `모두 읽음` 1번, 목록으로 돌아오면 배지 사라짐) → `알림 설정`(푸시 줄에 "알림을 지원하지 않는 기기" 안내, `알림 켜기` 버튼 없음, 종류 스위치 PATCH 본문 = 남은 5개 종류 전체 배열) → 목록. 모든 화면에서 `scrollWidth` 390 = `innerWidth` 390, 44 미만 터치 대상은 헤더 뒤로 가기(30×30)뿐, 콘솔 경고·오류·페이지 오류 0, 모의하지 않은 요청 0. 이 확인은 실제 앱 동작의 대용품일 뿐이다.
- 확인 못 함:
  - **인시던트·알림·설정 화면과 푸시는 실제 안드로이드 기기·에뮬레이터, 실제 백엔드(실제 헬스 감시·인시던트·알림 데이터), 실제 AWS, 실제 푸시 발송과 알림 탭, 실제 OS 권한 창으로 한 번도 돌려 보지 못했다.** 모의 값이 `resolved` 로 바뀌는 순서는 흉내일 뿐 서버가 실제로 인시던트를 닫는 흐름이 아니다. EAS 프로젝트 id 가 없어서 지금 빌드는 어디서든 푸시 상태가 `no_project`(웹은 `unsupported`)다.
  - **계정 연결 화면은 실제 안드로이드 기기·에뮬레이터, 실제 백엔드, 실제 AWS(CloudFormation 스택 만들기, AssumeRole), 실제 GitHub App 설치로 한 번도 돌려 보지 못했다.** 외부 브라우저 열기와 돌아왔을 때의 `AppState` 순서(`background`), 실제 `Linking`·`expo-clipboard`, `Modal` 안의 키보드 가림과 안전 영역은 기기에서 안 봤다. 아래로 당겨 새로고침은 react-native-web 에서 동작하지 않아 jest 로만 확인했다.
  - **실제 안드로이드 기기와 에뮬레이터에서의 실행은 한 번도 하지 못했다.** 키보드 가림, 확인 창, 클립보드, 링크 열기, 접근성 초점 이동, 글꼴은 기기에서 안 봤다.
  - 실제 백엔드·실제 AWS 와 붙인 실행. 모든 서버 응답은 모의였다.
  - 웹 측정에서 상단 바의 뒤로 가기 버튼이 30×30 으로 나왔다 (내비게이션 라이브러리 기본 헤더). 기기에서의 터치 영역은 확인하지 못했다.

## 알려진 빈틈 (고치지 않음)

인시던트·알림·설정 (D2) - 최종 리뷰 수정(2026-11-10)에서 고친 것: 배포 상세가 `running` 에서 낡아지던 문제(30초 폴링 + 포커스 새로고침), 지워진 배포(404) 안내, 저장 안내 타이머가 오류를 지우던 문제, `IssueHistory` 시각(UTC → 현지), 헬스 이력 실패 표시, `설정` 버튼의 `deleting` 노출, 푸시 카드의 서버 설정 실패 처리. 남은 빈틈:
- 알림 항목의 아이콘 뒤 `U+FE0E`(텍스트형 표시)는 기기에서 안 봤다 (소스에는 이스케이프로 적었다).
- 목록 머리줄 테스트에 같은 헤더가 두 번 그려지는 구간이 있다 (테스트 목 한정).
- 저장된 `p_d_id`(푸시 기기 번호)는 서버 DB 를 비우고 번호가 다시 쓰이면 다른 기기를 가리킬 수 있고, 이후 실행에서 다시 등록하지 않는다 (EAS·로그인 계획에서 다룸).
- `app/notification-settings.js` 가 255줄이다 (한 화면 개편 뒤 `wc -l`).
- `services_incident_open_ids` 를 부르는 운영 코드가 없다 (서버).
- 인시던트 화면에서 수동 새로고침이 실패하면 `forceHistoryRef` 가 켜진 채 남아 다음 갱신 때 헬스 이력을 한 번 더 받는다.
- 알림 목록에서 `모두 읽음` 중에 `더 보기` 로 가져온 항목은 읽지 않은 모양으로 남는다.
- 알림 한 줄마다 600ms 읽음 처리 중복 방지가 있다 (줄별).
- 알림 종 `🔔` 은 테마 색을 따르지 않는다.

계획 G (탭·줄바꿈) - 안 고친 것:
- **안드로이드 한글 어절 줄바꿈은 처리하지 않았고 확인하지 못했다.** (위 "줄바꿈 (계획 G)").
- `INCIDENT_KIND_LABEL[kind]` 의 상속 속성 조회(`constructor` 같은 이름)는 `IncidentFacts` 에서만 고쳤다 (`Object.hasOwn`, 테스트 있음).
- `Text` 가드 테스트의 정규식은 `import { Text } from 'react-native'` 한 모양만 잡는다. `import RN, { Text }`, `RN.Text`, `Animated.Text`, `require` 는 못 잡는다 (지금 그런 코드는 없다).
- `IncidentFacts` 의 이름 칸 너비가 44 로 고정이다. 글꼴 배율을 키운 기기에서는 `배포` 같은 라벨이 줄을 넘길 수 있다 (웹 번들 기본 배율에서만 한 줄로 쟀다).
- `src/ops/format.js` 의 `formatTime`·`formatDate`·`formatClock` 은 시각 읽는 코드가 세 번 반복된다.
- 웹의 `keep-all` 은 `min-width: 0` 이 없는 flex·grid 칸에서 넘칠 수 있다. 2026-11-15 훑기(모의 데이터, 위 "가로 넘침 훑기")에서는 한글 때문에 넘친 칸을 못 찾았다. 웹 테스트는 `.step` 의 `keep-all` 을 고정하지 않는다.
- 인시던트 상세 테스트에 `open` 상태의 "마법사가 복구를 시도하고 있습니다" 안내 글 확인은 없다 (`recovering` 만 확인한다).
- 알림 목록은 포커스를 다시 받거나 푸시가 도착해도 다시 받지 않는다 (당겨서 새로고침).
- 기기 등록 해제(PATCH)가 실패한 뒤 `hasDevice` 를 되돌리지 않는다.
- 알림 종류 스위치들이 하나의 잠금을 공유한다 (한 번에 하나만 저장).
- 이 기기가 준비되지 않았으면 전체(모든 기기 공통) 푸시 설정을 끌 수 없다.
- 배포 설정을 바꿔도 이미 열려 있는 배포 상세는 그 값을 다음 포커스·폴링 때에야 읽는다.

로그인 (2026-11-28) - 마지막 수정 뒤에도 남은 것:
- 로그아웃 때 기기 해제가 연결 실패로 끝나면 기기 번호를 남겨 다음 로그인이 옮기지만, 그 사이 서버는 이 기기에 이전 사용자의 알림을 보낼 수 있다 (안내 문구는 따로 없다).
- 시작 때 띄운 연결 오류 덮개는 로그인 여부가 아직 정해지지 않았으면 설정 다시 읽기가 성공해도 남는다 (`다시 시도`, 앱이 앞으로 올 때 다시 시도) - 걷으면 불러오는 중에 갇히기 때문.
- 웹 번들의 GIS 불러오기 실패 문구는 "새로고침해 주세요"다 (앱 로그인 화면에는 GIS [다시 시도] 버튼이 없다).
- 알림·딥 링크로 열린 경로는 로그인 뒤에 돌아가지 않는다 (앱에는 `next`가 없다, 알림 탭은 로그인 뒤 한 번 옮긴다).
- 실제 기기·실제 Google·실제 서버(`AUTH_ENABLED=true`)로는 확인하지 못했다 (안드로이드 뒤로가기 쌓임은 jest 의 호출 순서로만 확인).

계정 연결 (C2):
- `계정 연결` 요청이 서버에서는 끝났는데 앱의 15초 제한이 먼저 끝나면 ExternalId 를 받지 못한다. 새 계정은 `역할 등록 대기` 로 남고 `역할 ARN 입력` 의 이어서 하기 안내(ExternalId 를 다시 볼 수 없다는 설명)로 이어 갈 수 있다.
- 템플릿 내려받기 링크는 API 주소가 폰에서 닿는 LAN 주소일 때만 폰에서 열린다 (위 "준비").
- 어느 블록도 쓰지 않는 AWS 계정은 그 계정을 한 블록에 `고르기` 한 뒤에야 `연결 해제` 할 수 있다 (웹은 화살표로 넘겨 보다가 바로 해제).
- `Modal` 안의 키보드·안전 영역 처리는 기기에서 확인하지 못했다. `AwsBox.js` 가 약 300줄이다.

C1:

- 안드로이드 키보드 처리(`KeyboardAvoidingView`)는 기기에서 확인하지 못했다. `keyboardVerticalOffset` 이 필요한지도 모른다.
- 테스트 빈틈: 환경변수 카드의 같은 순간 두 번 누름·저장 중 화면 닫힘, 삭제 확인 후 이동(`dismissTo`/`replace`)은 jest 와 웹 번들로만 확인했다.
