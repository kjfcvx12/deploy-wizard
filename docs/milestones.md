# 마일스톤

날짜가 아니라 순서. 어디서 멈춰도 돌아가는 상태로 쌓는다. 번호는 기획서 04장 기준.

> 기획서 02·05·06장 본문의 "RDS (M6)", "순서 의존 (M7)" 표기는 04장과 어긋나 있다. **RDS는 M7, 프론트+백 동시 배포는 M8이 맞다.**

| # | 내용 | 상태 | 완료 기준 |
|---|------|------|-----------|
| M0 | 콘솔에서 손으로 한 번 배포 | ⬜ 직접 해야 함 | 브라우저에서 주소가 열린다 |
| M1 | 코드로 컨테이너 하나 띄우기 | 🟨 코드 있음 · **미실행** | 스크립트 한 번 실행에 주소가 나온다 |
| M2 | 내가 만든 이미지를 올려서 띄우기 | ✅ 2026-11-15 실제 푸시·실행 (public 테스트 앱) | 내 코드가 AWS에서 돈다 |
| M3 | GitHub 주소만 넣으면 배포 | ✅ 2026-11-15 `kjfcvx12/deploy-test-app` 주소 하나로 `running`, HTTPS 200 (API로 시작, 화면은 아직) | 주소 하나로 끝까지 간다 |
| M4 | 웹 UI와 실시간 진행률 | ✅ 2026-11-15 브라우저로 분석→배포→7단계 진행·로그→완료→[삭제] 확인 (public 레포, 같은 계정) | 브라우저에서 처음부터 끝까지, 목록에 남는다 |
| M5 | 실패해도 죽지 않는다 | ✅ 완료 (2026-09-22 실제 테스트) | 망가뜨린 레포에서 원인이 한국어로 나온다 |
| M6 | 사용자의 GitHub·AWS 권한 받기 | ✅ 2026-12-15 완료 기준 충족(아래) · 🟨 **같은 계정 기준 실제 검증 완료**(2026-12-06: 위임 역할로 private 레포 빌드·배포·`running` HTTP 200, 템플릿 v5) · **두 번째 AWS 계정 연결·확인 완료**(2026-12-15: Organizations 멤버 계정 809016157441, 서버 화면에서 퀵 생성 → `verified`) · **그 계정에 private 레포 실제 배포 성공**(2026-12-15: 서버→로그인→GitHub App→서버에서 빌드→그 계정 ECR→위임 역할→`running` HTTP 200. 첫 배포는 새 계정의 ECS 서비스 연결 역할이 없어 실패해 손으로 만든 뒤 성공 - 템플릿 v8 이 이를 자동으로 만들며 **v8 자체는 새 계정에서 아직 실행해 보지 않았다**) | 내 계정이 아닌 곳에, private 레포로 배포 |
| M7 | RDS 자동 생성 | ✅ 2026-12-08~09 실제 합격 (위임 역할, Node 앱이 설정 없이 `running`·SSL 접속) · `keep` 정리 수정(v7)도 실제 확인 | DB 쓰는 앱이 무설정으로 뜬다 |
| M8 | 프론트+백 동시 배포 | ✅ 2026-12-12 실제 합격 (private 시험 레포, 한 주소에서 화면+API, DB 저장·멈춤/다시 켜기 후 유지·삭제, 아래 "M8") | 풀스택 레포가 통째로 뜬다 |
| M9 | 운영 비서 | 🟨 **실제 AWS 확인**(2026-12-06: 불량 릴리스 감지·설명·앱 안 알림·자동 되돌리기→`resolved`, 응답 없음·프로세스 종료 시험 — `docs/fault-drills.md`) · **알림 메일 실제 확인**(2026-12-12: Gmail SMTP, 배포 완료·문제 발생·해결됨 메일 수신, 보낸이 이름 표시, 답장 주소 없는 주소) · **푸시 실기기 확인**(2026-12-15: 안드로이드 개발 빌드, 실제 Google 로그인, 기기 등록, 시험 푸시가 폰에 도착) · **실제 인시던트 푸시·알림 눌러 열기 확인**(2026-12-15: d_id 26, 불량 릴리스 R2 → 인시던트 7번 `incident_opened` 푸시 도착, 눌러서 인시던트 화면 열림; 이 배포는 자동 복구가 꺼져 있어 자동 되돌리기는 이번에 안 봄) | 죽였을 때 알림이 오고 복구된다 |
| M11 | 쇼케이스 갤러리 | 🟨 코드 완료(2026-12-13), 로컬 브라우저(웹) 확인, 앱 실기기·서버 공개 후 다른 사람 접속 미확인 (아래 "M11") | 주인이 공개를 켜면 다른 사람이 주소 없이 갤러리에서 보고 의견을 남긴다 |

🟨 = 코드는 있으나 완료 기준을 실제로 통과하지 못함. AWS 자격증명은 2026-10-06부터 있다(`aws login`, IAM 사용자).

## 앱·웹 확장 1단계 백엔드 (2026-11-09)

환경변수 감지·입력(`features/envvars/`, `needs_input` 상태)과 배포 전 분석(`features/advice/`) 백엔드가 들어왔다. 계획: [`superpowers/plans/2026-11-09-backend-env-and-advice.md`](./superpowers/plans/2026-11-09-backend-env-and-advice.md). `pytest`(mock)로만 확인했고 **실제 AWS 배포는 아직이다** — `primaryContainer.environment` 주입과 `needs_input` 멈춤·이어서 배포는 아래 "다음에 할 일" 4번의 실제 배포 때 같이 확인한다. 시크릿 값 저장(D8)과 사양 숫자·비용(D10)은 검증 전이라 비어 있고, 화면은 다음 단계다.

## 앱·웹 확장 D1 백엔드 (2026-11-10)

운영 복구·알림 백엔드가 들어왔다 (`features/health/`, `incidents/`, `notifications/`). 헬스 감시(1분) -> 연속 실패 3번이면 인시던트 -> 규칙 표 원인 설명 -> 알림(앱 안·메일·Expo 푸시) -> 자동 복구(재시작, 이전 정상 이미지로 되돌리기) -> 해제. `pytest`(전부 가짜)로만 확인했고 **실제 AWS 재시작·되돌리기 효과, 실제 SMTP·Expo 발송, 기존 `data/wizard.db`의 `ensure_columns` 첫 실행은 아직이다**. 로그·이벤트 수집과 운영 에이전트(D12)는 만들지 않았다. 앱 화면(D2)은 다음 단계. 구조는 [`architecture.md`](./architecture.md) "운영 감시와 자동 복구", 기록은 [`worklog/2026-11-10.md`](./worklog/2026-11-10.md).

## 로컬 MCP 서버 (2026-11-16)

Claude 에서 배포 마법사를 쓰는 로컬 MCP 서버(`features/mcp`, 도구 13개)가 들어왔다. 시험은 가짜 서버·인메모리 클라이언트로 했고, 2026-11-16 **실제 Claude Code 연결(등록 `✔ Connected`, 읽기 도구 호출, 허용하지 않은 `deploy`를 호스트가 거부)은 확인했다.** **확인 창(elicitation)이 사람에게 보이는지와 MCP 를 통한 실제 배포 한 바퀴(분석 → 배포 → 대기 → 로그 → 삭제)는 아직 확인 전이다.** 로그인 백엔드(사용자 정보 암호화)와 원격 MCP 는 설계서에만 있고 만들지 않았다. 설계: [`superpowers/specs/2026-11-16-mcp-design.md`](./superpowers/specs/2026-11-16-mcp-design.md), 사용법: [`README.md`](../README.md) "Claude에서 쓰기 (MCP)", 기록: [`worklog/2026-11-16.md`](./worklog/2026-11-16.md).

## 비용 확인 백엔드 (2026-11-16)

배포 전 비용 확인 백엔드가 들어왔다 — 가격 파일 읽기·캐시·추정(`features/pricing`), `GET /api/pricing/options`·`POST /api/pricing/estimate`, 분석 결과의 비용(`advice`), 배포 옵션(사양·자동 증설·예정 사용 시간) 저장과 Express 서비스 생성 때 적용, 예정 시간 초과 알림(`plan_exceeded`, 알림만), MCP `deploy` 미리보기의 비용 줄. `pytest`(가짜 가격 파일·가짜 Express)로만 확인했다. **프리셋 4개·`scalingTarget`·기본 사양의 실제 AWS 확인은 아직이다** ([`aws-notes.md`](./aws-notes.md) 체크리스트). 웹 화면은 아래 "비용 확인 웹"에 있다. 시간대 스케줄 자동 절전, 유휴 휴면, Kubernetes 는 설계만 있다 (스펙 7절). 구조는 [`architecture.md`](./architecture.md) "비용 확인", 설계는 [`superpowers/specs/2026-11-16-cost-confirm-design.md`](./superpowers/specs/2026-11-16-cost-confirm-design.md), 기록은 [`worklog/2026-11-16.md`](./worklog/2026-11-16.md).

## 비용 확인 웹 (2026-11-16)

웹 분석 화면에 배포 직전 비용 영역(`features/pricing/ui/`: 구성 요소별 시간당 가격, 기간별 금액, 사양·사용 계획·자동 증설 선택, 선택한 옵션으로 배포), 배포 상세의 사양·사용 계획 줄, 배포 설정의 예정 사용 시간 폼이 들어왔다. 알림 종류 `plan_exceeded`는 웹·앱 상수에 반영됐다. 순수 로직은 `npm run test:web`, 화면 코드는 `npm run build`로만 확인했다 그리고 2026-11-16에 실제 브라우저·실제 API로 분석 화면을 읽기 전용으로 확인했다(옵션 변경 시 재계산, 오류·503 문구, 320~1280px 넘침 없음). **다크 모드·배포 상세 사용 계획 줄·설정 예정 시간 입력·[배포] 버튼은 확인하지 않았다(배포를 만들면 요금이 나가서).** 앱(Expo)에는 이 화면이 없다. 모양은 [`ui-spec.md`](./ui-spec.md) "배포 전 비용 영역", 계획은 [`superpowers/plans/2026-11-16-cost-web.md`](./superpowers/plans/2026-11-16-cost-web.md), 기록은 [`worklog/2026-11-16.md`](./worklog/2026-11-16.md).

## 로그인 백엔드 (2026-11-17, 브랜치 `feat/login-backend`)

Google 로그인(`features/auth`)·토큰 회전·`current_user`·개인 토큰(MCP)·소유권 필터(배포·계정·알림 등)·사용자 정보 암호화·계정 삭제·옛 DB 이전 스크립트(`scripts/migrate_login.py`)가 들어왔다. 구조는 [`architecture.md`](./architecture.md) "로그인과 소유권", API 는 [`api-spec.md`](./api-spec.md) "인증 공통"·"Auth". **`AUTH_ENABLED` 기본은 `false`** — 웹·앱·MCP 는 지금처럼 동작한다. `pytest`·`npm run test:web`·`npm run build`로만 확인했고 **실제 Google 로그인, 실제 `data/wizard.db` 이전, 로그인을 켠 상태의 웹·앱은 아직 확인 전이다.** 웹·앱 로그인 화면은 이 시점에는 없었고 아래 "로그인 화면"에서 만들었다.

### 소유자가 할 일 (열린 항목)

1. `.env`에 `BLIND_INDEX_KEY`(로그인 켜기 전에는 `AUTH_JWT_KEY`도)를 추가하고, `SECRET_KEY`·`BLIND_INDEX_KEY`를 DB 백업과 따로 안전한 곳에 백업한다. 잃으면 암호화된 값은 되살릴 수 없다.
2. **이 코드를 실제 DB 에 돌리기 전에 이전을 한다**: 백업 → `status` → `encrypt --yes` → 서버 켜고 주인이 Google 로그인 → `assign-owner --email … --yes` → (한 번 더) → `AUTH_ENABLED=true`. 그 전까지 실제 DB 의 연결 계정·기기 정보는 읽히지 않고 `session_end.py`·`cleanup.py`가 경고와 함께 2로 끝난다 (README "로그인 이전"). 서버는 평문이 남은 DB 로는 시작하지 않는다.
3. **GitHub 설치 소유 확인 (코드는 닫힘, 소유자 일 P1·P2·P4 남음)**: 브랜치 `feat/security-gates`(계획 [`superpowers/plans/2026-11-17-security-gates.md`](./superpowers/plans/2026-11-17-security-gates.md))가 Setup URL → GitHub authorize → OAuth Callback 두 왕복으로 `GET /user/installations` 에 그 설치가 있을 때만 저장하게 했다. 한계는 "접근 권한 확인"까지라 설치자 증명이 아니라는 것([`architecture.md`](./architecture.md) "GitHub 설치 연결"). 소유자가 할 일: **P1** GitHub App 설정 변경(설치 중 OAuth 요청 끄기, Setup URL, Callback URL 맨 첫 줄, Client secret 만들기 - 값은 루트 `README.md`), **P2** `.env`에 `GITHUB_APP_CLIENT_ID`·`GITHUB_APP_CLIENT_SECRET`(선택 `GITHUB_APP_OAUTH_REDIRECT_URI`), **P4** 실제 GitHub 로 한 번 연결해 `docs/github-notes.md` "실제로 본 것"에 적기(G1b·G2·G6·G10c·G11 등 `확인 안 됨` 항목). **D7(설치 시작 쿠키 nonce)은 구현했다** (브랜치 `feat/github-d7-nonce`, **실제 GitHub 로 확인 안 됨 - P4**): `state` 를 시작한 브라우저의 쿠키에 묶어, 공격자가 만든 authorize·콜백 주소를 피해자가 열어도 저장되지 않는다([`architecture.md`](./architecture.md) "GitHub 설치 연결"). P4 에서 쿠키가 GitHub 의 두 리다이렉트에 실리는지도 함께 본다(G12).
4. **서버 자신의 AWS 세션 대체 경로 (코드는 닫힘, P3 남음)**: 같은 브랜치가 켬 모드에서 `aws_account_id` 없는 배포를 `users.server_aws_allowed` 가 참인 사용자만(소유자는 `assign-owner`가 켠다) 서버 세션으로 돌리게 하고, 연결이 끊긴 배포(`aws_binding=account`)는 항상 실패시킨다. 판정 표는 [`architecture.md`](./architecture.md). **P3**: 병합 뒤 `migrate_login.py` 로 새 열을 더하고 `assign-owner`(이미 했다면 `server-aws --email <본인> --allow --yes`) 뒤 `AUTH_ENABLED=true`(루트 `README.md`). 새 배포 폼이 `GET /api/accounts/server-aws` 로 "연결 없음" 선택지를 숨기는 것은 로그인 화면 계획으로 넘겼다(지금은 400 한국어 문구가 그대로 보인다).
   - 확인한 것: 가짜(MockTransport·가짜 세션)로 한 `pytest`·`npm run test:web` 뿐. **확인하지 않은 것**: 실제 GitHub 연결(P4)과 G1b·G2·G6·G10c·G11, 실제 AWS 로 서버 세션이 막히는지, 실제 `data/wizard.db` 의 새 열 이전.
5. (선택) 멈춘 배포가 ECR 이미지를 남겼으면 계정 삭제를 막을지 — 지금은 막지 않고 응답 `leftover_ecr_repositories`로 알린다.
6. Google Cloud OAuth 클라이언트 ID 만들기(웹 `GOOGLE_CLIENT_ID_WEB`, 안드로이드 `GOOGLE_CLIENT_ID_ANDROID`)와, 앱의 안드로이드 로그인을 위한 EAS 설정. iOS 는 2026-11-16 에 빠졌고 한 줄로 되살릴 수 있다 (`LOGIN_PLATFORMS`).
7. 에이전트가 실수로 만든 `C:\c` 폴더(시험용 가짜 DB 하나)를 소유자가 지운다 — 시스템 경로라 에이전트가 지우지 못했다.
8. 웹·앱 로그인 화면은 아래 "로그인 화면"에서 만들었다 (`test`에 합친 뒤부터 쓸 수 있다). 켜기 전까지 웹 UI·앱·MCP 는 토큰 없이 동작한다. 켜는 순서는 루트 `README.md`의 "Google 로그인과 켜는 순서".

## 로그인 화면 (2026-11-28, 브랜치 `feat/login-screens`, `test`에 병합 `7ab5c33`)

> **갱신 (`HISTORY.md` 2026-11-28, `worklog/2026-11-29.md`)**: Task 12 까지 끝나 `test`에 합쳤다. 같은 날 소유자 PC 에서 실제 `data/wizard.db` 를 이전하고 웹 Google 로그인을 했으며 `AUTH_ENABLED=true` 로 켰다 (코드 기본값은 `false` 그대로). 2026-11-29 첫 실제 GitHub 연결(P4, D7 쿠키 포함)도 확인했다 (G 항목 하나하나는 미관찰). 아래 본문과 위 "소유자가 할 일"의 해당 줄은 병합 전에 쓴 기록이다. 안드로이드 로그인·실제 기기는 여전히 미확인.

계획 [`superpowers/plans/2026-11-17-login-screens.md`](./superpowers/plans/2026-11-17-login-screens.md) Task 1~11 코드·문서가 끝났고, 최종 확인·전체 브랜치 리뷰·`test` 병합(Task 12)이 남았다. 웹(`/login`·`/me`·개인 토큰·경로 보호·탭 간 동기화)과 앱(안드로이드 네이티브 Google 로그인, 앱 웹 번들 GIS, `expo-secure-store`, `/login`·`/me`·`/delete-account`)에 화면이 생겼고, 서버에는 공개 `GET /api/auth/config` 하나만 더했다. 화면 설명은 [`ui-spec.md`](./ui-spec.md) "5. 로그인·내 정보"와 "앱", 구조는 [`architecture.md`](./architecture.md) "클라이언트 토큰 흐름", 기록은 [`worklog/2026-11-28.md`](./worklog/2026-11-28.md). **`AUTH_ENABLED`는 켜지 않았고 기본 `false` 그대로다.** `.env`·`data/wizard.db`도 건드리지 않았다.

- **확인한 것** (개발 중 보고 값, Task 12 에서 한 번에 다시 돈다): 웹 `npm run test:web` 190개·`npm run build`, `pytest`의 `tests/test_auth_config.py` 10개, 앱 `npx jest` 1290개·`npx expo export --platform web`. 모두 가짜 `fetch`·가짜 잠금·목 모듈이다.
- **하지 않은 것**: 실제 Google 로그인(웹 GIS·안드로이드 개발 빌드), 실제 `data/wizard.db` 이전, 로그인을 켠 서버와 웹·앱의 왕복, 실제 기기·에뮬레이터, 서버가 안드로이드 토큰의 `aud`(웹 클라이언트 ID)를 받아들이는지, 실제 GIS 버튼의 320px 폭과 다크 테마, 실제 두 탭·실제 쿠키, 안드로이드 뒤로가기 쌓임(jest 호출 순서로만 확인), 로그아웃 때 기기 해제·다시 등록의 실제 서버 반영. Task 12 의 최종 수정 묶음(로그아웃 뒤 늦은 갱신 버림, 쌓인 화면 걷기, 기기 해제 실패 시 번호 유지, 로그아웃 뒤 이동, 설정 읽기 경쟁, 사용자 바뀜, GIS 폭)은 끝났고 남은 것은 `app/README.md` "알려진 빈틈"과 `ui-spec.md` 5절(시계 되감김은 알려진 한계)에 적었다.
- **소유자가 하는 것** (계획의 "소유자 수동 확인" M-1~M-7): 끔 모드 그대로인지(M-1), 웹 실제 Google 로그인(M-2), 개인 토큰으로 MCP 호출(M-3), `AUTH_ENABLED=true` 뒤 새로고침·두 탭·로그아웃·GitHub 설치 복귀(M-4), 안드로이드 개발 빌드 로그인(M-5), 푸시 다시 등록·기기 해제(M-6), 시험 계정 삭제(M-7). 선행 작업은 Google Cloud 웹 클라이언트 ID·`.env` 키·EAS 프로젝트와 안드로이드 OAuth 클라이언트(P1~P4), 켜는 시점(D-S6)과 남이 쓰기 전 관문(D-S7)은 이 계획이 정하지 않았다.

## 월 사용량 요약 (2026-12-06, 브랜치 `feat/usage-report`)

매월 지난달에 서비스가 떠 있던 시간과 추정 금액을 알림으로 보낸다. 가동 구간 기록(`deploy_run_periods`), 월 루프(`features/usage_reports`, 한 시간마다 확인, 같은 달은 제목으로 한 번만), 알림 종류 `usage_report`(기본 꺼짐)와 웹·앱 알림 설정의 새 줄이 들어왔다. 금액은 **추정**이고 실제 청구액이 아니다. 달 경계는 UTC. **기록은 기능을 켠 날부터** 쌓이고, `running_since`가 있는 배포(실패했어도 서비스가 살아 있는 것 포함)는 서버가 켜질 때 `running_since`부터 채운다. 기능 이전에 이미 멈춘 배포는 없다. 구조는 [`architecture.md`](./architecture.md) "월 사용량 요약", 설계는 [`superpowers/specs/2026-12-06-usage-report-design.md`](./superpowers/specs/2026-12-06-usage-report-design.md), 기록은 [`worklog/2026-12-06.md`](./worklog/2026-12-06.md).

- **확인한 것**: `pytest` 1503개 통과·2개 건너뜀 (가짜 SMTP·가짜 푸시·가짜 가격 파일, 시계 고정), `npm run test:web` 277개 통과, `npm run build` 성공, 앱 `npx jest` 53개 묶음 1523개 통과 (처음 한 번은 `MainLogout.test.js` 한 개가 CPU 가 바쁠 때 실패했고 그 파일만 다시 돌리면, 전체를 다시 돌려도 통과 - 흔들리는 시험으로 보인다). 모두 가짜 값이다.
- **하지 않은 것**: 실제 SMTP 발송(소유자가 `.env`에 `MAIL_HOST`·`MAIL_FROM`·`MAIL_USER`·`MAIL_PASSWORD`를 채워야 하고 지금은 비어 있다), 실제 달 경계를 지나는 루프 동작, 실제 기기·실제 화면(웹 브라우저·앱), 실제 기기에서 푸시 알림을 눌러 앱이 열리는 것(앱이 `deploywizard://deploys`를 배포 목록으로 처리하도록 고쳤고 시험은 통과했지만 실기기에서는 확인하지 않았다), 실제 가격 파일로 낸 금액과 AWS 청구서의 비교.

## M7 - RDS 자동 생성 (2026-12-07 코드, 2026-12-08~09 실제 합격)

설계 [`superpowers/specs/2026-12-07-rds-design.md`](./superpowers/specs/2026-12-07-rds-design.md), 계획 [`superpowers/plans/2026-12-07-rds.md`](./superpowers/plans/2026-12-07-rds.md). Task 1~12(서명 시험·모델·감지·만들기·멈춤/복원/삭제·`provisioning_db` 단계·API/MCP·비용·템플릿 v6·정리 스크립트·웹·앱)와 AWS 전 보강, Task 0(R1 실제 확인)까지 끝났다. 구조는 [`architecture.md`](./architecture.md)·[`features.md`](./features.md) "databases".

- **확인한 것**: `pytest` 1925 통과·2 건너뜀, `npm run test:web` 300 통과, `npm run build` 성공, 앱 `npx jest` 1640/1641(`MainLogout.test.js` 한 개가 전체 실행에서만 흔들리고 따로 돌리면 통과). 실제 AWS(R1, 개발 계정 `db.t4g.micro`): 작업 보안그룹을 읽어 DB 보안그룹이 허용하게 하는 방식(`read_service_sg`)이 된다, 스냅샷·삭제·같은 식별자로 복원(엔드포인트 호스트 동일, 보안그룹 id는 새로 생김), 최종 스냅샷이 태그를 물려받음, 태그 API 다섯 필터. 시간과 숫자는 [`aws-notes.md`](./aws-notes.md) "M7에서 확인할 것".
- **완료 기준 "DB 쓰는 앱이 무설정으로 뜬다": 2026-12-08 충족.** 실제 합격 시험 결과(삭제 3종, 멈춤→다시 켜기 2번, 데이터 보존, 옛 멈춤 스냅샷 자동 정리)와 발견한 문제는 [`worklog/2026-12-08.md`](./worklog/2026-12-08.md). 아래 "남은 것"은 2026-12-07 기록이다.
- **2026-12-08 시험 전에 발견·수정**: Node(`pg`) 앱은 RDS 의 SSL 강제 때문에 접속하지 못했을 것이다(로컬 재현). 인증서를 이미지에 넣고 확인 접속 설정을 넣는다 (브랜치 `feat/rds-ssl`, [`aws-notes.md`](./aws-notes.md) "M7 RDS SSL 접속").
- **남은 것 (Task 13 2단계, 소유자 필요)**:
  1. `python scripts/setup_roles.py` - 개발 실행 역할이 `deploy-wizard/*` 비밀을 읽게 한다. 이것이 먼저다.
  2. 시험용 DB 앱 private GitHub 레포(생성은 소유자 승인 받음, 만든 뒤 지울지는 다시 묻기) 배포 → `running`·DB 내용 페이지 → [멈춤] → [다시 켜기](복원 시간 기록, 이전 멈춤 스냅샷 정리 확인) → 삭제 정책 3종 각각(`drop`은 마지막) → `session_end.py`·`cleanup.py`가 남은 것 없음을 보이는지.
  3. 아직 확인 안 된 것: 비밀 JSON 키 `valueFrom`이 작업 시작에서 읽히는지(위 1번 뒤), 위임 역할(템플릿 v6)로 `DeleteDBInstance`의 `aws:ResourceTag` 조건이 통하는지, 새 계정 첫 RDS의 서비스 연결 역할 문장, 비밀 KMS, `custom_sg`(시험 안 함). 웹·앱 화면의 실제 브라우저·기기 확인.
- **소유자가 할 것 (템플릿 v6)**: 연결된 계정마다 [스택 업데이트] → `python scripts/publish_template.py --yes` → `.env`의 `AWS_TEMPLATE_URL` 확인. 안 한 계정은 DB 없는 배포는 그대로 되고 DB가 필요하면 "권한 업데이트 필요"가 나온다. 그 전에 위 3번의 위임 역할 확인을 하는 편이 좋다.
  - 2026-12-09: v7 을 게시했고 서버 `.env` 의 `AWS_TEMPLATE_URL` 도 v7. 개발 계정 스택은 v7. 다른 연결 계정이 있으면 [스택 업데이트]만 남는다.
- 자동 조치가 하나 늘었다: 다시 켜기 성공·`running` 뒤 우리 이전 멈춤 스냅샷 정리 (`CLAUDE.md` 하드 룰 3 (c), 소유자 2026-12-07).
- **최종 검토 수정(2026-12-07)**: ① [멈춤]·[DB 멈춤 다시 시도]·[삭제]가 DB 스냅샷·삭제·대기를 요청 안에서 하던 것(실측 스냅샷 163초·DB 삭제 92초·복원 423초, 클라이언트는 15~60초에 포기)을 백그라운드 작업으로 옮겼다 - 서비스를 내리면 곧바로 `stopped`, 지울 DB가 있으면 `deleting`으로 응답하고 진행은 배포 로그에 남는다 (`api-spec.md`). ② 작업 종료가 만들다 실패한(`failed`) DB의 살아 있는 인스턴스도 멈추거나 알린다, 기다림(`wait_*`)이 연결 오류 한두 번에 포기하지 않는다. ③ AWS가 DB 삭제를 받아들인 뒤의 실패는 기록을 `deleting`으로 남기고 [다시 켜기]를 막는다. ④ MCP 미리보기가 `db_mode` 를 넘기라고 알린다.
- **알아 둘 한계**: 백그라운드 DB 작업의 중복 방지(같은 배포의 멈춤·삭제가 겹치지 않게)는 서버 프로세스 안에서만 지킨다. `scripts/session_end.py`는 다른 프로세스라 서버가 이미 멈추는 중인 DB를 알지 못한다 - 같은 스냅샷 이름으로 이어서 끝내는 흐름이라 안전하게 겹치지만, 서버가 도는 중에 실행할 때는 서버 로그의 진행이 끝난 뒤가 낫다.
- **M7 후속 (멀티 유저 배포 전 필수)**: 이름에 소유 구분을 넣거나 `d_id` 를 다시 쓰지 않게 한다 - 멀티 유저 모드에서 `DELETE /api/me` 가 DB 기록(`d_id`)을 지운 뒤 같은 번호가 다른 사람에게 다시 배정되면, AWS 에 남은 `dw-db-<d_id>`·스냅샷·비밀 이름과 겹친다 (현재는 `leftover_database_resources` 로 알리기만 한다).
- **남은 것 (2026-12-09)**: ①②③ `keep` 삭제의 서비스 정리 멈춤·로그 문구·`snapshot` 확인 문구는 2026-12-09 수정(템플릿 v7), 같은 날 실제 확인(`keep` 삭제 → 규칙 회수 → 약 9분 뒤 서비스 `INACTIVE`, 로드밸런서도 사라짐). ④ 웹 DB 화면은 2026-12-09 브라우저로 확인(문구·버튼 문제 5건 수정). 앱 실제 기기·다크 모드는 미확인. ⑤ 새 계정 첫 RDS 의 서비스 연결 역할, `publish_template.py --yes`(새 사용자용 템플릿 공개).

## M8 - 프론트+백 동시 배포 (2026-12-09 코드, 2026-12-12 실제 합격)

설계 [`superpowers/specs/2026-12-09-fullstack-design.md`](./superpowers/specs/2026-12-09-fullstack-design.md), 계획 [`superpowers/plans/2026-12-09-fullstack.md`](./superpowers/plans/2026-12-09-fullstack.md), 브랜치 `feat/fullstack`. Task 0~11(`features/stacks`, 파이프라인의 세 번 빌드, 분석 응답·배포 생성의 `app_mode`, 웹·앱·MCP 선택)과 문서까지. 구조는 [`architecture.md`](./architecture.md) "화면 + 백엔드 함께 배포", 기록과 숫자는 [`worklog/2026-12-09.md`](./worklog/2026-12-09.md).

- **확인한 것**: `pytest`·`npm run test:web`·`npm run build`·앱 `jest`·`expo export`(가짜 값). 내 PC Docker 로 합친 이미지를 띄우는 `scripts/stack_local_check.py`(요금 없음)는 Task 6 에서 OK 49 / FAIL 0, 문서 정리 때의 재실행은 PC 메모리 부족으로 중단돼 끝내지 못했다.
- **하지 않은 것**: 실제 AWS 배포 (Express 가 합친 이미지를 `18080`·`/__dw_health` 로 받는지, 멈춤→다시 켜기→삭제), 실제 브라우저·실제 기기의 "화면 + API" 영역, 실제 LLM 으로 만든 백엔드 Dockerfile 과 합치기.
- ~~남은 것 (Task 13)~~ 2026-12-12 끝남 (아래): GitHub 시험 레포(React(Vite) + FastAPI + PostgreSQL)를 만들고 요금이 나가는 실제 배포로 항목 저장 → [멈춤]·[다시 켜기] 뒤 유지 → 삭제.
- **실제 합격 (2026-12-12, d_id 24)**: private 레포 `kjfcvx12/deploy-test-app-fullstack`(React Vite + FastAPI + PostgreSQL)를 MCP 로 함께 배포 → `running`, 한 주소에서 화면·`/api`·화면 경로 새로고침·이동 주소의 `/api` 복원 확인, 화면에서 항목 추가가 RDS 에 저장, [멈춤]→[다시 켜기] 뒤 항목 2개 유지, 삭제(`drop`) 뒤 남은 요금 리소스 없음. 기록 [`worklog/2026-12-12.md`](./worklog/2026-12-12.md). 아직 안 한 것: 실제 LLM 이 만든 백엔드 Dockerfile 과 합치기, Node 백엔드·CRA 프론트 실제 배포, 실제 기기.

## M11 - 쇼케이스 갤러리 (2026-12-12~13 코드, 브랜치 `feat/gallery`)

설계 [`superpowers/specs/2026-12-12-gallery-design.md`](./superpowers/specs/2026-12-12-gallery-design.md), 계획 [`superpowers/plans/2026-12-12-gallery.md`](./superpowers/plans/2026-12-12-gallery.md). 표 5개와 공개 API·의견·신고·차단·운영자 스크립트·정리(`features/gallery`), 웹 화면(목록·상세·배포 상세 공개 카드), 앱 화면까지. 구조는 [`architecture.md`](./architecture.md) "공개 갤러리", 기록은 [`worklog/2026-12-12.md`](./worklog/2026-12-12.md).

- **확인한 것**: `pytest`(갤러리 파일 단위와 전체), `npm run test:web`, `npm run build`, 앱 `jest`·`expo export --platform web`(숫자는 [`worklog/2026-12-12.md`](./worklog/2026-12-12.md)). 웹은 시험용 서버·DB 로 브라우저 확인 17가지(320·390·1280px, 밝게·어둡게, 로그아웃 방문자·주인·사용자 3명, 신고·숨김·XSS 글자 그대로 표시)를 했고 코드 결함은 없었다. 마지막 전체 리뷰에서 나온 고칠 것(숨기기 확인 창, 3번째 신고자의 안내 유실, 공개 끄기 문구, 폰 폭 상단 바 구분선, 차단 사용자의 공개 켜기, 앱 시험 보강)은 2026-12-13 에 고쳤다.
- **하지 않은 것**: 인터넷 너머 **실제 두 번째 사람**의 접속(서버 공개 전), **실제 폰·앱 기기**(키보드·한 화면 맞춤 포함), 키보드 순서·스크린 리더, 768px, 실제 Google 로그인으로 여러 사용자, **실제 DB 에서 `scripts/gallery_admin.py`**, 앱 다크 모드, [더 보기] 쪽 넘김(20개 초과 목록), 마지막 수정 뒤 새로 넣은 웹 `HideDialog`·안내로 초점 옮기기·640px 이하 상단 바 구분선 숨김 CSS 의 **브라우저 확인**(빌드와 논리 시험만 했다).
- **서버를 공개할 때 할 것**: 프록시·ALB 뒤에서는 `TRUSTED_PROXY_HEADER` 를 꼭 켜고 그 헤더를 프록시가 덮어쓰게 한다 ([`deploy-ops.md`](./deploy-ops.md)). 안 켜면 모든 방문자가 한 키라 공개 읽기 상한(분당 60회)이 전체 공통이 된다.
- **이 단계에서 뺀 것**: AI 의견 정리(digest)·요금제 ([`app-web/07-community-and-plans.md`](./app-web/07-community-and-plans.md)).

## 다음에 할 일

> **2026-12-06 갱신**: 아래 1~6번 중 실제 배포·멈춤·다시 켜기·삭제·private 레포는 2026-12-06 시험에서 모두 실제로 확인했다(`worklog/2026-12-06.md`, `fault-drills.md`). 남은 것: 두 번째 AWS 계정, SMTP·FCM. 예산 알림(1번)은 걸었고, C1 시험은 통과, R4 시험은 돌렸으나 재시작이 경보로 취소돼 `needs_action` 이었다(`fault-drills.md`). 아래는 2026-10-07 기록이다.

지금 상태(2026-10-07): 연결 블록 `test` = AWS 계정(역할 위임 확인, 템플릿 버전 2) + GitHub(`kjfcvx12`, All repositories). 배포 기록은 아직 없다. 자세한 것은 [`worklog/2026-10-07.md`](./worklog/2026-10-07.md) "State at save point".

1. ~~예산 알림~~ — 2026-12-06 걸었다: `deploy-wizard-monthly-20usd`(월 $20, 크레딧 제외, 80%·100% 메일)
2. Docker Desktop 엔진 켜기 (`docker version`이 답하는지)
3. `aws login` 세션이 끝났으면 다시 (최대 12시간) → `python scripts/check_aws.py`
4. 화면에서 블록 `test`로 작은 public 레포 하나 배포 → `pushing`·`deploying`에서 권한 오류가 나오면 템플릿을 고친다(버전 태그와 `TEMPLATE_VERSION`을 같이 올린다) → 주소가 열리면 M3·M4·M6(같은 계정 기준)의 실제 확인
5. [`aws-notes.md`](./aws-notes.md)의 "M1에서 확인할 것", "멈춤 / 다시 켜기" 체크 → `[멈춤]`·`[다시 켜기]`·`[삭제]` 실제 확인 → `python scripts/cleanup.py`로 남은 것 확인
6. 앱 코드가 든 private 레포로 한 번 더
7. (선택) M0 — 콘솔에서 Express Mode로 nginx 배포, M1 — `scripts/setup_roles.py` + `scripts/m1_deploy.py`. 연결 블록 없이 내 계정에 바로 배포하는 경로를 확인하려면

## M5 남은 것

- [x] 단계별 실패 처리, 한국어 해설 (규칙 → LLM), 빌드 자가수정 2회/1회
- [x] 서버 재시작 시 끊긴 배포를 `failed`로
- [x] 중단 지점부터 이어서 하기 - `[다시 배포]`가 `error_step` 앞 단계는 저장된 값으로 건너뛴다 (`pipeline_resume_from`)
- [x] 문제 이력을 서비스별로 모아 보기 - `deploy_issues` 테이블에 실패마다 쌓는다 (`GET /{d_id}/issues`, `IssueHistory.jsx`)
- [x] 해설 결과를 에러 시그니처로 캐싱 - 규칙에 안 걸리는 LLM 해설만, `step`+정규화한 `error_msg` 해시로 (`services_explain_signature`)

## M6 - 코드는 끝, 실제 검증이 남음

설계·구현은 계획 문서(`~/.claude/plans/zany-questing-tower.md`) 1~11단계 전부 끝났고 `pytest`(mock)로 검증됨. 아래는 **실제 AWS 계정·GitHub App으로만** 확인할 수 있는 것 — 여기부터는 코드로 할 수 있는 게 없다.

- [x] `accounts` AWS 절반 — 연결·검증·삭제, CloudFormation 템플릿(미검증)
- [x] `accounts` GitHub 절반 — App 설치, JWT 서명, 설치 토큰 발급
- [x] `pipeline.py`/`services_deploy_delete`/`services_deploy_get_remote` 계정별 세션·토큰 배선
- [x] `watches` 폴링 — 떠 있는 배포의 원격 커밋 확인, 자동재배포/표시
- [x] `watches` 웹훅 — 서명 검증(HMAC-SHA256), 디바운스(30초)
- [x] (2026-10-06, **같은 계정으로**) CloudFormation 템플릿 실행 → 역할 ARN 붙여넣기 → `verified`. 스택 업데이트(변경 세트)와 템플릿 버전 표시도 실제 확인
- [x] (2026-12-20, 조직 멤버 계정 051323263116) **실제 두 번째 AWS 계정**에서 같은 것 — 완료 기준의 "내 계정이 아닌 곳"은 이것이 있어야 닫힌다 (`docs/aws-notes.md`의 "M6에서 확인할 것" 체크리스트도 여기서 채운다)
- [x] (2026-12-21, 같은 멤버 계정) 연결된 계정으로 실제 배포·삭제가 들어가는지 확인 (다른 계정일 때는 개발 계정에 아무것도 안 생겨야 함)
- [x] (2026-10-06~07) **실제 GitHub App** `deploy-ai-wizard` 등록 → 화면에서 설치 → 콜백 저장 → private 테스트 레포를 앱 토큰으로 조회·클론
- [x] (2026-12-06, 같은 계정의 위임 역할) private 레포를 끝까지 배포 — `running`, HTTP 200
- [x] (2026-10-06~07, 실제 검증 중 발견해 수정) 연결된 계정에 개발 계정 ECS 역할을 넘기던 것, GitHub 토큰을 우리 `g_id`로 요청하던 것, 클론 뒤 토큰이 `.git/config`에 남던 것, 템플릿의 `ecr:DeleteRepository` 누락
- [x] (2026-10-06) 요청으로 추가: 연결 블록(AWS+GitHub 한 묶음, [＋]), 안내 창 방식 연결, [연결 확인], 템플릿 버전·[스택 업데이트], [템플릿 파일 삭제], 배포 [멈춤]/[다시 켜기]
- [x] (2026-12-07) `smee.io`로 로컬 웹훅 중계 → 실제 푸시로 웹훅 도달 확인 (GitHub `push` 전달 200 → 서버 수신 200 → 자동 재배포 → 새 커밋으로 `running`, HTTPS 200)
- [x] (2026-12-21, CFN 스택 삭제만 - GitHub 앱 제거는 안 함) 연결 회수 후 다음 배포가 한국어로 깔끔하게 실패하는지 확인 - 아무것도 만들지 않고 8초 만에 실패, 안내 문구는 시험에서 고침. 실패하면 블록이 `invalid` 로 바뀐다 (2026-12-21 구현, 시험은 단위 시험)

## 실험 언어 승격 기록

같은 언어로 5개 레포 중 4개 이상 성공하면 템플릿을 만들어 정식으로 올린다.

| 언어 | 시도 | 성공 | 메모 |
|------|------|------|------|
| Java | 0 | 0 | |
| Go | 0 | 0 | |
| PHP | 0 | 0 | |
| Ruby | 0 | 0 | |
