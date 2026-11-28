# 앱 + 웹 확장 설계 (초안)

2026-11-09 브레인스토밍 결과를 문서로 옮긴 것이다. **대부분 아직 구현하지 않았다** (구현된 부분은 아래 "구현 상태"). 기존 `docs/api-spec.md`, `docs/architecture.md`는 지금 코드의 기록이고, 이 폴더는 앞으로 바꿀 것의 설계다. 구현을 시작하면 해당 부분을 기존 문서로 옮긴다 (CLAUDE.md 규칙 10).

| 문서 | 내용 |
|---|---|
| [01-requirements.md](./01-requirements.md) | 요구사항, 범위, 단계, 열린 결정 |
| [02-feature-spec.md](./02-feature-spec.md) | 기능명세서 (기능 ID, 웹/앱, 우선순위, 동작) |
| [03-db-erd.md](./03-db-erd.md) | ERD와 테이블 구조 (기존 변경분 + 새 테이블) |
| [04-api-spec.md](./04-api-spec.md) | 새로 생기는 API와 기존 API의 변경 |
| [05-flowcharts.md](./05-flowcharts.md) | 플로우차트 (사용자 여정, 로그인, 연결, 장애 복구) |
| [06-screens.md](./06-screens.md) | 화면 목록과 와이어프레임 지침 (피그마 입력용) |
| [07-community-and-plans.md](./07-community-and-plans.md) | 갤러리·게시판, 의견 정리와 추천, 무료·유료 요금제 (4단계 포함) |

## 구현 상태

- **계획 A (백엔드: 환경변수 감지·입력 + 배포 전 분석) - 구현됨** (2026-11-09, 브랜치 `feat/backend-env-advice`). 계획: [`../superpowers/plans/2026-11-09-backend-env-and-advice.md`](../superpowers/plans/2026-11-09-backend-env-and-advice.md). API는 `docs/api-spec.md`의 "Env"·"Advice", 구조는 `docs/architecture.md`로 옮겼다. 시크릿 값 저장(D8)과 사양 숫자·비용(D10)은 검증 전이라 아직 없고, 실제 AWS 배포로는 확인하지 않았다.
- **계획 B (웹 화면: 환경변수 입력 카드 S-19 + 배포 전 분석 두 단계 S-20) - 구현됨** (2026-11-09, 브랜치 `feat/web-env-advice`). 계획: [`../superpowers/plans/2026-11-09-web-env-and-advice-ui.md`](../superpowers/plans/2026-11-09-web-env-and-advice-ui.md). 화면 설명은 `docs/ui-spec.md`로 옮겼다. 수준 선택 UI(`size_tier` 없음, D10)와 시크릿 값 입력(D8)은 만들지 않았다. 확인은 빌드와 모의 API를 쓴 브라우저 점검뿐이고 실제 백엔드·AWS로는 해 보지 않았다.
- **계획 C1 (Expo 앱 핵심: 배포 목록, 새 배포 두 단계, 배포 상세, 환경변수 입력 카드) - 구현됨** (2026-11-09, 브랜치 `feat/expo-app-core`, 합치는 것은 나중에). 계획: [`../superpowers/plans/2026-11-09-expo-app-core.md`](../superpowers/plans/2026-11-09-expo-app-core.md). 코드는 `app/`(Expo SDK 58, Expo Router, 순수 JS)이고 설명은 `app/README.md`, 화면 규칙은 `docs/ui-spec.md`의 "앱". 기능명세서의 C-01~C-11(목록, 새 배포, 진행·로그·해설·이력, 다시 배포·멈춤·다시 켜기·삭제. C-12 감시 설정은 앱에 없다. C-05 의 가로 스크롤 전환은 없고 줄바꿈만 한다), H(환경변수 입력), I(배포 전 분석)를 앱에 옮겼다. **C1 에 없는 것**: 연결 관리와 연결 흐름(B-01~B-07: AWS·GitHub 연결 만들기, 앱 안 브라우저, 딥링크), 푸시 알림(E), 장애 화면(D), 로그인(A), 설정, 스토어 빌드(EAS). 앱 이름과 번들 ID는 임시값이다(D6). 인증 코드는 없고 서버 주소는 `EXPO_PUBLIC_API_BASE_URL`로 넣는다. 확인은 `npx jest`(229개)와 웹 번들 내보내기, 모의 API 로 돌린 Playwright(웹 번들 390×844 라이트·다크)뿐이다. **실제 안드로이드 기기나 에뮬레이터에서는 한 번도 돌려 보지 않았고**, 실제 백엔드·AWS 로도 해 보지 않았다. 웹 번들 확인은 실제 앱 동작의 대용품이다.
- **계획 C2 (Expo 앱 계정 연결: 연결 블록 목록·추가·삭제·선택, AWS 연결 7단계 안내·역할 ARN·재확인·스택 업데이트 안내·템플릿 파일 삭제, GitHub 연결, 기존 계정 고르기, 새 배포에서 고른 블록 미리 선택) - 구현됨** (2026-11-09, 브랜치 `feat/expo-app-accounts`, 합치는 것은 나중에). 계획: [`../superpowers/plans/2026-11-09-expo-app-accounts.md`](../superpowers/plans/2026-11-09-expo-app-accounts.md). 기능명세서의 B-01~B-07을 앱에 옮겼고(S-08~S-11 화면), 서버·웹은 바꾸지 않았다. 설명은 `app/README.md`, 화면 규칙과 웹과 다른 점(세로 카드, `이미 연결한 계정에서 고르기`, 딥링크 없음·돌아오면 다시 읽기, https 링크만, ExternalId 는 안내 창 상태에만)은 `docs/ui-spec.md`의 "앱". **아직 앱에 없는 것**: 푸시 알림(E), 장애 화면(D), 로그인(A), 설정, 스토어 빌드(EAS), GitHub·AWS 에서 앱으로 돌아오는 딥링크(서버의 `return_to` 변경 필요, 로그인 단계와 함께), 웹의 "PC에서 이어서 하기" 링크([가정] B-03 후보). 확인은 `npx jest`(535개)와 웹 번들 내보내기, 모의 API 로 돌린 Playwright(390×844 라이트·다크)뿐이다. **실제 안드로이드 기기나 에뮬레이터, 실제 백엔드, 실제 AWS(CloudFormation·AssumeRole), 실제 GitHub App 설치로는 돌려 보지 않았다.** 웹 번들 확인은 실제 앱 동작의 대용품이다.
- **계획 D1 (백엔드: 운영 복구 + 알림) - 구현됨** (2026-11-10, 브랜치 `feat/backend-ops`, 합치는 것은 나중에). 계획: [`../superpowers/plans/2026-11-10-backend-ops-and-notifications.md`](../superpowers/plans/2026-11-10-backend-ops-and-notifications.md). 헬스 감시(1분) -> 인시던트(연속 실패 3번) -> 규칙 표 원인 설명 -> 알림(앱 안·메일·Expo 푸시) -> 자동 복구(재시작, 이전 정상 이미지로 되돌리기, 한도) -> 해제. 기능명세서 D-01~D-06·D-08·D-09, E-01·E-02·E-04·E-05 의 서버 쪽과 E-03 의 데이터. API 는 `docs/api-spec.md`의 "Incidents"·"Notifications · Devices", 구조는 `docs/architecture.md`의 "운영 감시와 자동 복구". **앱 화면(D2: 알림 목록, 장애 화면, 푸시 권한·토큰 등록, 알림 설정 화면)은 D1 시점에는 없었고 아래 D2 에서 만들었다.** **아직 없는 것**: 운영 에이전트(D12, 읽기 도구 + 조치 도구를 LLM이 고르는 루프), 컨테이너 로그·ECS 이벤트 수집(AWS 호출 미검증이라 안 만들었다 - 원인 설명은 규칙 표뿐), 로그인별 알림(`u_id`는 로그인 전까지 null). 확인은 `pytest`(전부 가짜 점검기·갱신기·메일·푸시)뿐이고 **실제 AWS 의 재시작·되돌리기 효과, 실제 SMTP 서버, 실제 Expo 푸시 발송, 기존 `data/wizard.db`에서 `ensure_columns` 첫 실행은 해 보지 않았다.**
- **계획 D2 (Expo 앱 인시던트·알림: 인시던트 상세, 배포 설정, 알림 목록·종 배지, 푸시 권한 안내·토큰 등록·알림 탭 이동, 알림 설정) - 구현됨** (2026-11-10, 브랜치 `feat/expo-app-ops`, 합치는 것은 나중에). 계획: [`../superpowers/plans/2026-11-10-expo-app-ops.md`](../superpowers/plans/2026-11-10-expo-app-ops.md). 기능명세서의 D-07·D-08·D-09, E-02(클라이언트 쪽)·E-03·E-04·E-05·E-06, F-01·F-02 와 화면 S-12~S-15(알림 부분)·S-17 을 앱에 옮겼다. 설명은 `app/README.md`, 화면 규칙은 `docs/ui-spec.md`의 "앱". 백엔드에서는 `Deploy_Read.open_incident_status` 한 필드만 더했고(`open_incident_id` 는 `needs_action` 까지 포함), `docs/api-spec.md`에 적었다. **아직 없는 것**: 웹의 인시던트·알림·설정 화면(웹 대응은 계획 E 에서 만들었다 - 아래), 로그인(A), 스토어 빌드(EAS 프로젝트 id 가 없어 지금 빌드는 푸시 상태가 `no_project`), 운영 에이전트(D12), 오프라인 저장(F-04), 생체 인식 잠금(F-03), 메일 템플릿(서버). 확인은 `npx jest`(965개, `expo-notifications` 는 목), 웹 번들 내보내기, 모의 API 로 돌린 Playwright(390×844 라이트·다크, 인시던트 `recovering`→`resolved`·`needs_action`·알림 읽음·설정 PATCH 본문)뿐이다. **실제 안드로이드 기기나 에뮬레이터, 실제 푸시 발송과 알림 탭, 실제 OS 권한 창, 실제 백엔드·AWS 로는 돌려 보지 않았다.** 알려진 빈틈(`IssueHistory` 의 UTC 9시간 어긋남 등)은 `app/README.md` 의 "알려진 빈틈".
- **계획 E (웹 화면: 인시던트 상세 S-13, 배포 설정 S-14, 알림 목록 S-12, 알림 설정 S-15 알림 부분, 목록의 문제 배너·헬스 점·상단 알림 알약, 배포 상세의 인시던트 카드·`설정` 링크) - 구현됨** (2026-11-15, 브랜치 `feat/web-ops`, 합치는 것은 나중에). 계획: [`../superpowers/plans/2026-11-15-web-ops.md`](../superpowers/plans/2026-11-15-web-ops.md). 기능명세서의 D-07·D-08·D-09, E-03·E-04, F-01·F-02 의 웹 쪽을 D2 의 앱과 같은 필드·문구로 옮겼다. **서버·API 는 바꾸지 않았다.** 화면 규칙·폴링·앱과 다른 점은 `docs/ui-spec.md`의 "4. 운영 화면", 코드 위치는 `docs/architecture.md`의 "웹 운영 화면". 웹은 자동 조치를 하지 않는다(규칙 3): 서버가 한 재시작·되돌리기는 읽기 전용 기록이고 멈춤은 확인 대화상자 뒤 사용자가 누른 버튼이다. **웹에 없는 것**: 푸시와 기기 등록(S-17 은 앱 전용 - 알림 설정의 푸시 스위치는 서버 전체 설정이고 웹은 기기를 등록하지 않는다는 안내가 붙는다), 아래로 당겨 새로고침(대신 [새로 고침] 버튼), 인시던트 목록 화면, 로그인·"내 정보", 운영 에이전트(D12), 오프라인 저장(F-04). 확인은 `npm run test:web`(42개), `npm run build`, 모의 `/api/**`로 돌린 Playwright(390×844 다크·라이트, 1280×800 라이트)뿐이다. **실제 백엔드·AWS·SMTP·기기에서는 돌려 보지 않았다.** 알려진 빈틈(알림·배포 설정 안내의 `scrollIntoView`·스크린 리더 안내 등)은 `docs/ui-spec.md` 4 절 끝의 "알려진 빈틈".
- **로그인 화면 계획 (웹 + 앱: Google 로그인 A-01, 로그인 유지 A-02, 로그아웃 A-03, 계정 삭제 A-04, 내 정보 A-05, 웹의 MCP 개인 토큰 화면) - 구현됨, 아직 `test`에 합치지 않음** (2026-11-28, 브랜치 `feat/login-screens`, 최종 확인 Task 12 전). 계획: [`../superpowers/plans/2026-11-17-login-screens.md`](../superpowers/plans/2026-11-17-login-screens.md). 백엔드(로그인 백엔드 계획, `feat/login-backend`, `test`에 합쳐짐)가 이미 준 토큰·`DELETE /api/me`·개인 토큰 API 를 화면에서 쓰고, 서버에는 공개 `GET /api/auth/config` 하나만 더했다 (`docs/api-spec.md`·[04-api-spec.md](./04-api-spec.md)). 웹은 `features/auth/ui/`(`/login`·`/me`·경로 보호·상단 바 링크)와 `shared/ui/session.js`(액세스 토큰은 메모리, 리프레시는 httpOnly 쿠키, 단일 갱신, 탭 간 동기화), 앱은 `app/src/auth/`와 `app/app/login.js`·`me.js`·`delete-account.js`(안드로이드는 네이티브 `@react-native-google-signin/google-signin` 17.0.0 - 개발 빌드 필요, 웹 번들은 GIS, 리프레시는 `expo-secure-store`). 화면 규칙은 `docs/ui-spec.md`의 "5. 로그인·내 정보 (웹)"와 "앱"의 로그인 절, 구조는 `docs/architecture.md`의 "로그인과 소유권". **`AUTH_ENABLED` 기본은 `false`이고 이 계획은 켜지 않았다** — 끔 모드에서 로그인하지 않으면 화면·요청이 이전과 같고, 로그인을 열어 둔 서버(`login_available`)에서는 끔 모드에서도 `로그인` 링크로 첫 로그인·`assign-owner`·개인 토큰 발급을 할 수 있다 (출시 순서는 루트 `README.md`). **웹과 앱의 차이**: 앱에는 개인 토큰 화면이 없고(웹에서 만든다) 앱 로그아웃은 푸시 기기 등록도 해제한다. iOS 로그인은 없다. 확인은 `npm run test:web`(190개), `npm run build`, `pytest`의 `tests/test_auth_config.py`(10개), 앱 `npx jest`(1290개, 네이티브 모듈은 목), `npx expo export --platform web`뿐이다 (보고된 값, Task 12 에서 한 번에 다시 돈다). **하지 않은 것**: 실제 Google 로그인(웹 GIS·안드로이드 개발 빌드), 실제 `data/wizard.db` 이전, 로그인을 켠 서버와 웹·앱의 왕복, 실제 기기·에뮬레이터, 서버가 안드로이드 토큰의 `aud`(웹 클라이언트 ID)를 받아들이는지, 모의 `/api/**` Playwright 레이아웃 점검(Task 12 예정). 실제 Google·기기 확인은 소유자가 한다 (계획의 "소유자 수동 확인" M-1~M-7).
- 나머지(스토어 빌드, 운영 에이전트 등)는 아직 구현하지 않았다. 기존 화면(목록·상세·계정)의 좁은 화면 정리는 구현했다 (2026-11-09, 브랜치 `feat/responsive-existing`, 합치는 것은 나중에). 규칙과 확인 범위는 `docs/ui-spec.md`의 "반응형" 절.

## 사용자가 정한 것 (대화에서)

- 상용 서비스. 여러 사용자가 Google 로그인으로 각자 쓴다.
- 앱은 스토어에서 받아 설치하는 앱이고, 나중에 실제 스토어에 올린다.
- 앱은 웹과 **모든 기능이 같은 상태**여야 한다.
- 로그인은 기능 작업이 어느 정도 끝난 뒤에 붙인다.
- 문제가 생기면 마법사가 자동으로 해결한다. 재시작은 확인 없이 해도 된다.
- 문제가 생기면 **왜 생겼는지, 어디를 고쳐야 하는지**를 메일과 앱 알림으로 보낸다.

## 제가 가정한 것 (확인 필요)

문서 곳곳에 `[가정]`으로 표시했다. 사용자가 아직 답하지 않았거나, 제가 채운 것이다.

1. ~~자동 복구 범위~~ — 확정됨: 규칙 수정으로 재시작과 이전 버전으로 되돌리기까지 허용 (아래 "규칙 수정")
2. ~~웹 유지 + 앱 Expo~~ — 확정됨 (D1). 시크릿 보관(D8), 입력 대기 상태 `needs_input`(D9), 분석·배포 두 단계(D11)도 확정됨.
3. 메일은 SES 같은 발송 서비스, 앱 알림은 Expo Push를 쓴다. (D1 구현: 메일은 `.env`의 SMTP 설정으로 STARTTLS 발송, 설정이 없으면 건너뛴다. 푸시는 Expo 서버로 보내고 영수증은 확인하지 않는다.)
4. 로그인 전(1~2단계)의 알림 메일은 `.env`에 둔 주소 한 곳으로 보낸다.

## 규칙 수정 (2026-11-09 사용자 결정, 반영함)

자동 복구는 CLAUDE.md 규칙 3 ("자동으로 하는 건 되돌리기 하나")과 부딪혀서, 사용자가 규칙을 고치라고 했다. `CLAUDE.md` 규칙 3과 `docs/architecture.md`의 자동화 원칙을 고쳤다. 자동으로 하는 것은 **재배포 실패 되돌리기**와 **운영 복구(재시작, 이전 정상 버전으로 되돌리기)** 두 가지다. 사양 변경·확장·삭제는 계속 확인을 받는다.

남은 것: 원본인 기획서 PDF 3장은 이 결정을 아직 반영하지 않았다 (PDF라 여기서 고치지 않았다).

## 로그인은 Google만 (2026-11-09 사용자 결정)

지금은 Google 로그인만 만든다. Apple 로그인 등 다른 로그인은 만들지 않는다. iOS 는 2026-11-16 에 뺐다(아래). iOS 를 다시 넣을 때 스토어 심사가 다른 로그인 옵션을 요구하는지는 그 전에 공식 문서로 확인하고, 그때 필요하면 다시 정한다.

## iOS 제거 (2026-11-16 사용자 결정)

앱은 안드로이드 전용(+웹)이다. Expo 앱에서 iOS 설정·iOS 전용 코드(`ios` 블록, `ios` 스크립트, `automaticallyAdjustKeyboardInsets`, `ios_backgroundColor`, `lineBreakStrategyIOS`, `Menlo` 글꼴, iOS 알림 권한 상태)를 지웠고, 서버의 푸시 기기 `platform` 은 `SUPPORTED_PUSH_PLATFORMS`(`features/notifications/scheme.py`)에 있는 값만 받는다 (`push_devices` 는 비어 있어 기존 행 영향 없음). 플랫폼 분기(`Platform.OS`)는 남겨 뒀다.

**iOS 를 다시 넣을 때 할 일**
- `app/app.json` 에 `ios` 블록(번들 ID 등)을 넣고 `platforms` 에 `"ios"` 를 더한다. `app/package.json` 에 `"ios": "expo start --ios"` 스크립트, `.gitignore` 에 `/ios`
- EAS 빌드 프로필에 iOS 를 더한다 (아직 EAS 설정이 없다)
- `SUPPORTED_PUSH_PLATFORMS` 에 `ios` 한 줄 (`docs/api-spec.md` 와 `03-db-erd.md` 의 `platform` 설명도 같이)
- Google 로그인의 iOS 클라이언트 ID (로그인 백엔드의 플랫폼별 클라이언트 ID 매핑)
- 서버: `features/auth/scheme.py` `LOGIN_PLATFORMS`에 `"ios": ("google_client_id_ios",)` + `shared/settings.py` `google_client_id_ios`(`GOOGLE_CLIENT_ID_IOS`) - 웹·안드로이드 `aud` 규칙과 다를 수 있으니 Google 문서를 확인한다
- 앱: `app/src/auth/platform.js`의 `loginPlatform`(`LOGIN_PLATFORM_BY_OS`)에 `ios: 'ios'` 한 줄
- 앱: Google 로그인 라이브러리의 iOS 설정(iOS 클라이언트 ID, URL 스킴 - 설정 플러그인 옵션) 한 줄, 라이브러리 문서로 확인한다 (지금 `app.json` 플러그인에는 옵션이 없고 `iosUrlScheme`도 넣지 않았다)
- 앱: `expo-secure-store`는 iOS 키체인을 쓴다 - 코드 변경은 없고 기기에서 확인만 한다
- 스토어: iOS 에서 Google 로그인만으로 되는지(다른 로그인 옵션을 요구하는지) 규정을 확인한다 (위 "로그인은 Google만"에 이미 적었다 - 링크만)
- 앱 코드: `src/ops/push.js` 의 iOS 권한 상태(`ios.status`) 처리, `Text` 의 `lineBreakStrategyIOS`, `theme.js` 의 `monoFont`(iOS `Menlo`), 스크롤의 `automaticallyAdjustKeyboardInsets`, `Switch` 의 `ios_backgroundColor`
