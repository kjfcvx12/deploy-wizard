# 기능

기능 하나 = `features/` 아래 폴더 하나. 1인 프로젝트라 담당자 대신 **책임과 경계**를 적는다.

| 기능 | 책임 | 가진 것 | 마일스톤 |
|------|------|---------|----------|
| `deploys` | 배포 기록, 파이프라인 조립, 다시 배포·삭제, 헬스체크 | models · scheme · crud · services · router · pipeline · ui | M3 M4 M5 |
| `repos` | 주소 검증, 클론, `ls-remote`, 언어 판별(규칙), LLM에 보낼 요약, 제외 필터 | scheme · services | M3 |
| `dockerfiles` | 템플릿, LLM 빈칸 채우기, 규칙 대체, 실험 경로, 자가수정, 캐시 | scheme · services · templates | M3 M5 |
| `builds` | `docker build`, ECR 리포지토리·로그인·푸시, 빌더 경계(`BUILDER`, 지금은 `local` 만) | services · builder | M2 |
| `databases` | RDS PostgreSQL 자동 생성(서브넷 그룹·보안그룹·비밀·인스턴스), 멈춤 스냅샷→삭제·복원, 삭제 정책 3종, 컨테이너에 넣을 비밀 참조, 남은 자원 목록 | models · scheme · crud · services | M7 (2026-12-08 실제 합격) |
| `stacks` | 화면 + 백엔드 함께 배포 - 판정(규칙만), 화면 코드의 API 호출 방식·개발 서버 중계 읽기, 빌드용 복사본과 `localhost` → `/api` 바꾸기, 화면·합치기 Dockerfile 과 nginx 설정 | scheme · services · scan · proxy · render · templates · ui | M8 (코드 있음, 실제 AWS 미확인) |
| `express` | Express Mode 생성·갱신·조회·대기·삭제, 태그로 리소스 찾기 | scheme · services | M1 |
| `explains` | 한국어 에러 해설 (규칙 → LLM), 오류 목록 API·화면 | scheme · services · router · ui | M5 |
| `envvars` | 소스에서 환경변수 이름 찾기(스캐너), 종류 분류(규칙 → AI 선택), 값 입력·건너뛰기, 컨테이너에 넣을 값, 실행 중 에러에서 이름 찾기 | models · scheme · crud · scan · services · router · ui | 백엔드 + 화면 (실제 AWS 검증 전) |
| `advice` | 배포 전 분석 - 사양 수준·필요한 것·확신도 (읽기 전용, 숫자는 검증 전이라 비움) | scheme · services · router · ui | 백엔드 + 화면 (실제 AWS 검증 전) |
| `pricing` | 비용 확인 - AWS 공개 가격 파일 읽기(24시간 캐시), 사양 프리셋 4개, 비용 추정(Fargate + ALB 고정분, ARM64 비교는 표시만), 자동 증설 값 검사 | scheme · services · router · ui | 백엔드 (가짜 가격·Express 로만 확인, 프리셋·`scalingTarget`·기본 사양 실제 AWS 미검증), 화면은 웹 `ui/`에 있음 (분석 화면은 실제 브라우저에서 확인, 배포 상세·설정 화면은 미확인) |
| `accounts` | 사용자 AWS 계정 연결(CloudFormation+AssumeRole) · GitHub App 연결 - 연결·파이프라인 배선(private 클론 포함) 완료. 켬 모드: GitHub 설치 접근 확인(`github_oauth.py`)·서버 AWS 계정 판정 | models · scheme · crud · services · router · github_oauth.py · limiter.py · cloudformation/ · ui | M6 (진행 중) |
| `watches` | 코드 변경 감지 - 폴링(백그라운드) + 웹훅(서명 검증 + 디바운스) 둘 다 코드 완료 | services | M6 (코드 완료, 실제 검증 남음) |
| `health` | 떠 있는 배포를 1분마다 점검해 이력을 남기는 감시 루프, 이력 정리(7일) | models · scheme · crud · services | D1 (코드 완료, 실제 AWS 미검증) |
| `incidents` | 연속 실패로 인시던트 열고 닫기, 규칙 표 원인 설명, 자동 복구(재시작·이전 정상 이미지로 되돌리기), 한도, 서버 재시작 때 정리, 조회 API | models · scheme · crud · services · recovery · router · ui | D1 (코드 완료, 실제 AWS 미검증), 화면은 계획 E |
| `notifications` | 앱 안·메일·Expo 푸시 알림, 기기 등록, 알림 설정, 알림 조회 API | models · scheme · crud · services · compose · dispatch · inbox · router · ui | D1 (코드 완료, 실제 SMTP·Expo 미검증), 화면은 계획 E |
| `auth` | Google 로그인(`id_token` 검증)·액세스/리프레시 토큰 회전·`current_user` 의존성(`AUTH_ENABLED`)·개인 토큰(MCP)·내 정보·계정 삭제(DB 기록만). 허용 플랫폼은 `LOGIN_PLATFORMS` 한 곳 | models · scheme · crud · google · services · router · ui (웹 로그인·내 정보·개인 토큰·경로 보호, 로그인 화면 계획) | 로그인 백엔드 + 웹·앱 로그인 화면 (`test`에 병합, 웹 Google 로그인은 2026-11-28 소유자 PC 에서 확인, 안드로이드 미확인, 기본 꺼짐). 공개 `GET /api/auth/config` 추가 |
| `mcp` | 로컬 MCP 서버 — Claude 에서 분석·배포·로그·멈춤·삭제 (REST 클라이언트, 확인 흐름, 살아 있는 배포 한도, 출력 마스킹) | client · guard · scheme · services · server | 로컬 MCP (코드 완료, 실제 Claude 연결·배포 검증 전) |
| `gallery` | 쇼케이스 갤러리 - 주인이 배포 공개를 켜고 끈다(제목·소개 마스킹, 멈춘 뒤에도 수정·끄기, 차단된 사용자는 켜기·수정 403). 공개 읽기 두 경로 `GET /api/gallery`·`/{g_l_id}`(로그인 없이, 허용 목록 필드만, 배포 상태로 `running`·`stopped`·`unresponsive` 판정, 클라이언트 키당 분당 60회 상한·`TRUSTED_PROXY_HEADER`). 의견·주인 답글(한 단계)·의견/서비스 신고(서로 다른 3명이면 자동 숨김)·주인의 [숨기기]·차단 사용자·하루/1분 쓰기 상한. 운영자 스크립트 `scripts/gallery_admin.py`(차단·해제·숨김 해제, 기본은 보기만 `--yes`로 실행). 계정 삭제 때 정리(`forget_user`)와 서버 시작 때 죽은 목록 청소(`sweep`). 표 5개: `gallery_listings`·`feedbacks`·`feedback_reports`·`listing_reports`·`gallery_blocks`. 화면: 웹 `/gallery`·`/gallery/:g_l_id` + 배포 상세 공개 카드, 앱 `app/gallery/*` + 배포 상세 공개 카드. **실제 서버 공개·실제 기기·다른 사람 접속은 확인 안 함** | models · scheme · crud · labels · limiter · services · router · ui | M11 (코드 완료 2026-12-13, 로컬 브라우저(웹) 확인, 실제 서버 공개·실제 기기 미확인) |

## 기능 사이의 흐름

```
[deploys/router] → [deploys/services] → [deploys/pipeline]
                                              │
        ┌──────────────┬──────────────┬───────┴──────┬──────────────┐
     [repos]     [dockerfiles]     [builds]      [express]      [explains]  [databases]
   클론·판별      생성·자가수정    빌드·푸시     배포·대기       실패 해설
                      │
                   [repos]  (레포 요약을 받는다)
```

`pipeline.py`만 다른 기능을 안다. 나머지 기능은 서로를 모르므로, 하나를 갈아끼워도(예: 빌드를 CodeBuild로) 나머지는 그대로다.

함께 배포(M8)를 고른 배포는 `pipeline.py`가 `stacks`를 더 부른다: 분석에서 판정·빌드용 복사본, 빌드에서 화면 → 백엔드 → 합치기 세 번. 파이프라인 밖에서는 `advice`(분석 화면의 `fullstack`)와 `incidents/recovery`(갱신 때 `PORT` 빼기)가 `stacks`의 services 를 부르고, `stacks`는 `repos`만 안다.

운영 쪽(D1)은 파이프라인 밖에서 따로 흐른다 (서버 안 백그라운드 태스크):

```
[health 감시 루프] → [incidents 훅] → (태스크) 원인 수집·설명 → [notifications] → [incidents/recovery] → [express 갱신]
                                                                        ▲                   │
                          [deploys.pipeline / watches] ── 배포 완료·실패·새 커밋 알림 ─────┘ (자동 조치 결과도 알림)
```

비용 확인(`pricing`)은 `advice`·`deploys`가 services 로만 부르고, 예정 사용 시간 초과 알림은 `health` 감시 루프가 `deploys`의 점검 함수를 불러 `notifications`로 보낸다 (알림만, 자동 멈춤·삭제 없음).

새 코드를 둘 곳: 점검 방식·주기·이력 → `health`, 인시던트 열기·닫기·원인 규칙 → `incidents/services.py`, 자동 조치와 한도 → `incidents/recovery.py`, 알림 글·발송 채널·설정 → `notifications`(`compose` 글, `dispatch` SMTP·Expo, `inbox` 조회용). 자동 조치를 늘리려면 CLAUDE.md Hard rule 3 을 먼저 고쳐야 한다 (지금은 재시작과 되돌리기 둘뿐).

## 기능별 메모

### repos
- 판별은 규칙만 쓴다 — 결정적이고 빠르고 공짜. 루트부터 2단계 아래까지 매니페스트를 찾는다.
- 스크립트도 `main`도 없는 `package.json`은 앱으로 치지 않는다 (의존성 메모일 뿐).
- `backend/`·`server/`·`api/` 폴더의 앱을 우선한다. 함께 찾은 다른 앱은 `other_apps`에 담아 둔다 → `stacks`의 함께 배포 판정(M8)이 쓴다.
- UTF-16 `requirements.txt`(PowerShell `pip freeze >`)는 **클론한 사본에서만** UTF-8로 바꾼다.

### dockerfiles
- 정식(Node.js·Python): 템플릿 + `Dockerfile_Fill` 7개 빈칸. 값은 한 줄·허용 문자 검증 후에만 들어간다.
- LLM 은 `LLM_PROVIDER` 순서(기본 Claude → Gemini)로 시도하고 앞이 안 되면 다음 제공자로 넘어간다 (`docs/llm-notes.md`). 모두 못 쓰면 규칙으로 채운다 (`template_rule`). 이 결과는 캐시하지 않는다 — LLM이 돌아오면 다시 묻도록.
- 실험(그 외 언어): LLM 순수 생성. 화면에 "실험 지원" 표시, 자가수정 1회, 빌드 타임아웃 넉넉히.
- 레포에 Dockerfile이 있으면 그대로 쓰고 **자가수정하지 않는다** (사용자 코드다). Docker 엔진에 연결할 수 없다는 빌드 오류도 Dockerfile 문제가 아니므로 자가수정하지 않고 바로 실패 처리한다 (`Build_Service.services_build_docker_unreachable`).
- **승격 기준**: 같은 언어로 5개 레포 중 4개 이상 성공하면 템플릿을 만들어 정식으로 올린다.

### stacks (M8, 코드 있음 - 실제 AWS 미확인)
- **함께 배포 조건**: 앱이 정확히 둘이고, 정적 화면(Vite·CRA·Next 정적 export) 1 + 정식 지원 백엔드(Python·Node.js) 1. 아니면 이유 한 줄을 보이고 앱 하나만 배포한다.
- **화면이 API 를 부르는 방식**: API 주소 빌드 변수에는 `/api`를 넣고, 박힌 `localhost`·`127.0.0.1` 주소는 빌드용 복사본에서만 바꾸고(사용자가 함께 배포를 고르면 동의), Vite `server.proxy`·CRA `proxy`는 nginx 가 똑같이 전달한다. 셋 다 없거나, 포트가 둘 이상이거나, 중계 설정을 못 읽으면 제안하지 않는다. 그 밖의 화면 빌드 변수는 비운 채로 빌드하고 이름을 경고로 알린다.
- **세 번 빌드**: 화면 → 백엔드(`dockerfiles` 그대로) → 합치기. 구조·열 4개·다시 배포 규칙은 [`architecture.md`](./architecture.md) "화면 + 백엔드 함께 배포".
- **하지 않는 것**: 서버에서 그리는 화면(Next SSR·Nuxt·SvelteKit), 앱 3개 이상, WebSocket 주소 자동 바꾸기(Upgrade 헤더도 전달하지 않는다), 백엔드가 자기 폴더 밖을 읽는 모노레포.
- **내 PC 확인**: `python scripts/stack_local_check.py`(Docker 필요, 요금 없음, 만든 `dw-stackcheck-*` 는 스스로 지운다), 시험 앱은 `tests/fixtures/fullstack_app`·`fullstack_node_backend`.

### express
- 파라미터는 전부 검증된 것만 쓴다 → [`aws-notes.md`](./aws-notes.md).
- 완료 판정: 최신 서비스 배포가 `SUCCESSFUL`이고 공개 주소가 있을 때.

### explains
- 오류 목록: 규칙표가 원본 하나다. `GET /api/explains/catalog`(패턴 제외, `id` = 요약 해시), `docs/deploy-errors.md`(`python scripts/gen_error_catalog.py`, 시험이 최신인지 확인), 웹 `/errors`·앱 `/errors` 화면이 같은 표를 읽는다. 규칙에 없는 오류는 `python scripts/error_candidates.py --db <파일>` 이 후보로 모으고(읽기 전용), 규칙 채택은 사람이 한다.
- 규칙 표(`EXPLAIN_RULES`)에 걸리면 LLM을 부르지 않는다. 새 에러를 만날 때마다 표에 추가한다.
- 규칙에도 없으면 에러 시그니처(`step` + 정규화한 `error_msg`)로 캐시를 본다. 캐시에 있으면 LLM을 다시 부르지 않는다 (`Explain_Result.cached`).
- LLM이 만든 해설만 캐시한다. LLM도 못 쓰면 기본 안내를 돌려주고, 캐시하지 않는다 — LLM이 돌아오면 다시 묻도록. 해설 실패가 배포 실패 처리를 막지 않는다.

### envvars (백엔드 + 화면 - 실제 AWS 배포로는 아직 검증 전)
- **이름만 찾는다.** 스캐너(`Env_Scan_Service`)가 `.py` `.js` `.jsx` `.mjs` `.cjs` `.ts` `.tsx`, `docker-compose`, `.env.example` 계열에서 이름과 `파일:줄` 위치만 모은다. 값은 읽어도 저장하지 않고 "기본값이 있는지"만 남긴다. `.env`·`.env.local`·키 파일은 열지 않는다 (`repos`의 제외 필터를 느슨하게 하지 않았다). 한도: 파일 500개, 파일당 200KB.
- **필수/기본값 판정.** 기본값이 없으면 필수. 예시 파일 값은 비어 있지 않고 `your`·`xxx`·`changeme`·`<`·`example`이 없을 때만 기본값으로 치되, 이름에 `KEY` `SECRET` `TOKEN` `PASSWORD` `PASSWD` `PWD` 낱말이 있으면(`SECRET_NAME_PARTS`) 예시 값이 있어도 기본값이 아니다 (예시에 진짜 키를 붙여 넣는 경우를 막는다). Vite 내장값(`import.meta.env.DEV` `MODE` `BASE_URL` `PROD` `SSR`)은 건너뛰고, pydantic `Field(alias=...)`는 대문자 이름처럼 생긴 별칭만 센다. pydantic-settings의 별칭 없는 필드명은 아직 못 찾는다.
- **종류 분류.** 규칙이 먼저(변수를 쓰는 줄·같은 파일에서 그 변수를 받은 지역 변수의 쓰임 → 이름 낱말), 그래도 `unknown`인 것만 AI가 `database` `cache` `external_api` `secret` `config` `unknown` 중 하나를 고른다 (`Env_Kind_Pick`, `LLM_Client.llm_parse`). 프롬프트에는 이름과 주변 코드 최대 7줄(줄당 200자, `mask_text`)만 싣는다 — 경로·값·레포 전체는 보내지 않는다. 한 번에 최대 20개, AI를 못 쓰면 `unknown`으로 두고 정식 언어는 그대로 끝까지 간다.
- **값 저장.** `config`만 `plain_value`에 저장하고 컨테이너 `environment`로 들어간다. 시크릿 종류는 값을 받지 않는다 (PUT 501, 결정 D8의 AWS 보안 저장소 검증 후). 응답에는 `has_value`만, 값은 쓰기 전용.
- **첫 배포만 멈춘다.** 값이 빈 필수 변수가 있으면 `needs_input`으로 `deploying` 직전에 멈춘다. 서비스가 이미 있는 재배포는 멈추지 않고 경고 로그만 남기고, 값이 있는 변수는 갱신 때도 다시 보낸다. `skipped`는 멈춤 조건에서 빠진다.
- **실행 중 에러에서 이름 찾기.** `pipeline_fail`이 에러 글(`KeyError: 'X'`, `Missing required environment variable X`, `X is not defined`)에서 대문자 이름만 최대 10개 뽑아 `source: runtime_error`, 필수로 올린다. 사용자가 이미 넣은 값·상태는 건드리지 않지만, 이미 있던 행의 `source`·`source_hint`는 덮어쓴다. 이 처리가 실패해도 배포 실패 기록은 막지 않는다. 해설 규칙 "필요한 환경변수가 설정되지 않았습니다."는 헬스체크 규칙보다 앞에 둔다 (변수가 없어 죽은 앱은 헬스체크 실패도 같이 나오기 때문).
- **화면 (계획 B)**: `ui/api.js`(라우터와 같은 모양) · `ui/constants.js`(종류 라벨, `groupEnvVars`, `canContinue`) · `ui/EnvVarsCard.jsx`. 배포 상세에 붙는 카드이고 자기 행을 스스로 읽는다. 시크릿 종류는 값 입력창을 주지 않고 건너뛰기만 준다(서버 501과 맞춤). 저장된 값은 화면에 남기지 않는다 (저장에 성공하면 입력칸을 비운다). 자세한 모양은 [`ui-spec.md`](./ui-spec.md) "환경변수 카드".
- 남은 것: 시크릿 값 저장(D8), 컨테이너 로그 기반 이름 찾기(D4 로그 접근 확인 후).

### advice (백엔드 + 화면 - 실제 AWS 배포로는 아직 검증 전)
- `POST /api/deploys/advice`는 임시 폴더에 얕게 클론해 읽고 항상 지운다. 배포 기록·AWS 호출·DB 쓰기가 없다. 같은 `(repo_url, commit_sha)`는 메모리 캐시(최대 100, 프로세스 재시작 시 사라짐)를 쓴다.
- 판정은 규칙뿐이다: 의존성 파일(`requirements.txt` `pyproject.toml` `package.json`)과 소스 일부를 읽어 신호를 모으고 `small/medium/large`와 확신도를 낸다. AI는 환경변수 종류 분류(`envvars`)에서만 쓴다. 심볼릭 링크는 따라가지 않고 테스트 파일은 건너뛴다.
- **`cpu`·`memory`는 비워 둔다.** 둘은 항상 `null`이다(기본 사양은 AWS가 정한다). `cost`의 금액·기준일은 비용 확인 백엔드(`pricing`)가 채운다 — 기본 사양 기준 추정이고 `spec_is_default`로 표시한다. Express Mode가 허용하는 CPU·메모리 조합을 실제 배포로 확인한 뒤(D10) 사양 추천도 채운다. 사용자가 수준을 고르는 기능(I-08)과 `deploys`의 `size_tier` 등 열도 그때까지 미룬다.
- 정적 사이트는 마법사의 Node 템플릿이 `start` 없는 사이트를 처리하는지 확인하지 않았다 — `needs`에 `static_site`(`supported: true`)로 알리기만 한다.
- `disk_write`는 정규식·AST 추정이라 임시·로그 쓰기를 잘못 잡을 수 있다.
- **화면 (계획 B)**: `ui/api.js` · `ui/constants.js`(수준·확신도·필요한 것 라벨, 모르는 키는 원문 그대로) · `ui/AdvicePanel.jsx`(보여 주기만 하는 패널). 새 배포 폼(`deploys/ui/DeployForm.jsx`)이 [분석] -> 패널 -> [이 레포로 배포]의 두 단계를 조립한다 - `advice`가 `deploys`를 알지 않도록 배포 생성은 폼이 한다. 비용 영역은 `features/pricing/ui/CostPanel.jsx`가 그린다 (아래 `pricing` 화면). 예전의 "최소·최대" 비용 줄은 없어졌다. 수준을 고르는 UI는 `size_tier` 백엔드(D10)가 생길 때까지 미룬다. 자세한 모양은 [`ui-spec.md`](./ui-spec.md) "분석 결과 패널".
- **화면 (`pricing/ui/`, 비용 확인 웹)**: `api.js`(`/api/pricing/*` 호출) · `constants.js`(만들어지는 리소스 문구, 요금 안내, 디바운스 300ms, 증설 기본값) · `costLogic.js`(순수 로직: 표시 형식, 입력 검증, 요청 본문, 추정 응답 -> 표시 글자, `estimateFromCost`, 남은 시간) · `latest.js`(요청 번호 가드) · `rejectText.js`(서버 거절 문구 한국어 보정) · `CostPanel.jsx`(표시). `advice/ui/AdvicePanel.jsx`가 `CostPanel`을 그리고, `deploys/ui/DeployForm.jsx`가 고른 옵션을 `deployApi.create`로 넘기며, `DeployDetailPage.jsx`·`DeploySettingsPage.jsx`가 `costLogic`을 가져다 쓴다 (화면 코드는 `pricing/ui`의 파일을 직접 가져온다 - "services 로만" 규칙은 파이썬 쪽 이야기다). 가격 숫자는 JS 에 적지 않는다. 모양은 [`ui-spec.md`](./ui-spec.md) "배포 전 비용 영역".

### databases (M7, 2026-12-08 실제 합격 시험 통과)
- **어디에 무엇이**: 감지·이름 규칙·만들기·대기·복원·삭제·정리 전부 `features/databases/services.py`(상태 기계 포함: `detected→creating→available→snapshotting→snapshotted→restoring→available`, `deleting→deleted`, `failed`). `models.py`는 `deploy_databases` 표, `scheme.py`는 공개 `Database_Read`(비밀 ARN·SG id 없음)와 내부 `Database_Record`, `crud.py`는 flush 만. 라우터는 없다 - 선택·삭제 정책 엔드포인트는 `deploys/router.py`([`api-spec.md`](./api-spec.md) "DB(RDS)").
- **파이프라인**: 분석이 `DATABASE_URL` 꼴을 찾으면 규칙으로 PostgreSQL 여부를 판단하고(LLM 없음), 사용자가 [DB 만들기]/[취소]를 고를 때까지 `needs_input`으로 멈춘다(`deploys.db_mode`). `pushing` 뒤 `provisioning_db` 단계가 만들거나(복원) 기다리고, 서비스 생성 때 `environment`+`secrets`(`valueFrom`)·`networkConfiguration` 값을 넘긴다. 서비스가 만들어진 뒤 작업 보안그룹을 읽어 DB 보안그룹이 그 그룹만 허용하게 한다(`DB_NETWORK_STRATEGY='read_service_sg'`, 2026-12-07 실제 확인).
- **SSL (2026-12-08, 소유자: 인증서까지 확인)**: RDS PostgreSQL 15 이상은 SSL 접속만 받는다(`rds.force_ssl` 기본 1). DB 가 감지된 배포(만들지 않기를 고른 것 제외)는 `Dockerfile.dw`(원본 + `ADD --chmod=644 <AWS global-bundle.pem> /deploy-wizard-rds-ca.pem`)로 빌드하고, DB 를 연결할 때 `PGSSLMODE`·`PGSSL`=`verify-full`, `PGSSLROOTCERT`·`NODE_EXTRA_CA_CERTS`=그 파일을 기본값으로 넣는다(사용자가 넣은 같은 이름이 이긴다). 로컬 SSL 전용 PostgreSQL 로 node-pg·postgres.js·psycopg·psycopg2·asyncpg 를 확인했다. Prisma 등 다른 클라이언트는 확인하지 않았다.
- **훅**: [멈춤]=서비스 삭제 뒤 스냅샷→DB 삭제, [다시 켜기]=`provisioning_db` 복원(보안그룹이 새로 생기므로 `allow_from` 다시) 뒤 `running`이면 이전 멈춤 스냅샷 정리(하드 룰 3 (c)), [삭제]=`snapshot`(기본, 비밀 남김)·`keep`·`drop`(스냅샷·비밀 지움, 한 번 더 확인), `session_end.py`=멈춤과 같은 길(비밀·스냅샷은 남김), `cleanup.py`=태그 자원을 순서대로 지움.
- **`deploys.live_snapshot`**: 재배포 중 DB 질문을 [취소]하면 이미 떠 있는 서비스를 `running`으로 되돌려야 해서, 재배포 시작 때 서비스의 실제 값(이미지·커밋·포트·헬스)을 JSON으로 저장해 둔다. 되돌릴 값이 믿을 수 없으면 `failed`(`error_step=deploying`)로 둔다.
- **의존**: `databases -> shared/*`만. `deploys`(파이프라인·서비스·라우터)·`advice`·`incidents/recovery`(재시작·되돌리기 때도 같은 DB 값을 넣는다)가 services 로만 부른다. 자세한 방향은 [`architecture.md`](./architecture.md) "의존 방향".
- 비밀번호는 로그·DB·LLM·응답 어디에도 평문으로 없다(`mask_text`, 하드 룰 6). 위임 역할 권한은 템플릿 v7. 서비스를 지우는 모든 길(멈춤·삭제·작업 종료)은 `services_deploy_service_delete` 를 거친다 - 지운 뒤 DB 보안그룹의 작업 보안그룹 허용 규칙만 거둔다.

### accounts (M6, 진행 중)
- **AWS 연결 완료**: `POST /aws`로 `external_id` 발급 → 사용자가 스택을 만든다 - 서버에 `AWS_TEMPLATE_URL`(`scripts/publish_template.py` 가 S3 에 올린 템플릿 주소)이 있으면 응답의 `quick_create_url`(퀵 생성 링크)로 열어 IAM 승인만 체크하고 계정 번호 12자리를 `POST /aws/{a_id}/connect` 로 보내면 서버가 역할 ARN 을 만들어 같은 검증을 한다(스택이 아직 없으면 200 pending 으로 계속 확인). 번호를 입력하면 화면이 `POST /aws/lookup` 으로 내 기존 연결을 찾아 "새로 만들면 기존 연결이 끊어진다"고 먼저 알린다(막지 않음). `connect` 는 사용자마다 서로 다른 번호 10개/시간으로 제한한다(`features/accounts/limiter.py`, 프로세스 메모리). 주소가 없으면 `cloudformation/deploy_wizard_role.yaml`을 직접 다운로드해 콘솔에서 스택 생성(수동 업로드) → 역할 ARN을 `PATCH /aws/{a_id}/role-arn`에 붙여넣으면 `sts:AssumeRole`로 검증(`verified`/`invalid`).
- `Aws_Account_Service.services_aws_account_build_session(db, aws_account_id)`가 파이프라인이 쓸 세션을 만든다. `aws_account_id`가 없으면(연결 안 함) 지금까지처럼 개발 세션 — M1~M5 동작 그대로 유지된다. `deploys/pipeline.py`·`services_deploy_delete`에 이미 배선됨.
- **GitHub 연결 완료**: `GET /github/install-url`(우리 서버의 `/github/start?t=<티켓>` 주소) → 그 주소를 연 브라우저에 `/start` 가 nonce 쿠키를 굽고 GitHub 설치 화면으로 이동(D7) → GitHub 콜백(쿠키 확인 뒤 `installation_id`)을 받아 계정 정보 조회 후 저장 (로그인을 켠 서버는 Setup URL 콜백이 저장하지 않고 GitHub 사용자 인증 `authorize` → `oauth-callback` 을 한 번 더 거쳐 `GET /user/installations` 에 그 설치가 있을 때만 저장). `Github_Service.services_github_app_jwt`(RS256, App 개인키로 서명) → `services_github_installation_token`(설치 토큰, contents/metadata 읽기 권한만, 저장 안 함 - 매번 새로 발급).
- **`github_oauth.py` (보안 관문 Task 2·3)**: `Github_Oauth` — 로그인을 켠 서버에서 GitHub 설치 연결의 접근 확인. `github_oauth_authorize_url`(authorize 주소, 네트워크 없음) · `github_oauth_exchange_code`(`code`→사용자 토큰, 재시도 없음) · `github_oauth_installation_ids`(`GET /user/installations` 최대 10쪽) · `github_oauth_revoke`(토큰 폐기, 실패해도 예외 없음). 토큰은 메모리에서만 쓰고 저장·로그하지 않는다. `Github_Oauth_Error.reason` 은 `exchange_failed`|`list_failed`|`not_configured` 뿐이고 메시지에 응답 본문·토큰을 싣지 않는다. 흐름은 [`architecture.md`](./architecture.md) "GitHub 설치 연결". 끔 모드에서는 쓰이지 않는다 (Setup URL 에서 바로 저장). 새 `.env` 값 `GITHUB_APP_CLIENT_ID`·`GITHUB_APP_CLIENT_SECRET`(·선택 `GITHUB_APP_OAUTH_REDIRECT_URI`).
- **서버 AWS 계정 판정 (보안 관문 Task 4·5)**: `Aws_Account_Service.services_aws_account_session_for_deploy`가 배포의 AWS 세션을 만드는 유일한 길이다 (`aws_binding`·`users.server_aws_allowed` 판정, 표는 [`architecture.md`](./architecture.md)). `GET /api/accounts/server-aws`는 그 허락을 알려 주는 읽기 전용 경로이고 MCP 가 미리 안내하는 데 쓴다.
- **연결이 실제로 클론에 쓰인다**: `Repo_Service.services_repo_clone`/`services_repo_remote`가 `token` 파라미터를 받아 `x-access-token:{token}@github.com/...`으로 바꿔 쓴다(`services_repo_auth_url`). `pipeline.py` 클론 단계·`services_deploy_get_remote`(브랜치 조회) 둘 다 `deploy.github_installation_id`/`github_installation_id` 쿼리로 설치 토큰을 받아 넘긴다. 연결 안 하면 지금까지처럼 public 클론.
- `DeployForm.jsx`에 `AccountPicker.jsx`(AWS/GitHub 드롭다운, `verified`/`active`인 것만 보임)를 얹어서 배포 생성 화면에서 바로 고를 수 있다.
- 전체 설계는 `~/.claude/plans/zany-questing-tower.md` 참고.

### watches (M6, 코드 완료 - 실제 GitHub App/웹훅으로만 검증 가능)
- **폴링**: `Watch_Service.services_watch_poll_loop`이 `main.py` `lifespan()`에서 백그라운드 태스크로 계속 돈다(`WATCH_POLL_SECONDS`, 기본 1시간). `services_deploy_get_pollable`(status='running'인 배포만) → `services_repo_commit_sha`로 원격 커밋 확인(GitHub 연결 있으면 설치 토큰으로) → 바뀌었으면 `auto_redeploy` 켜져 있으면 `services_deploy_redeploy`, 꺼져 있으면 `services_deploy_mark_new_commit`으로 표시만. 배포 하나가 실패해도 나머지는 계속(각자 try/except).
- **웹훅**: `POST /api/watches/webhook` - `X-Hub-Signature-256`(HMAC-SHA256, `GITHUB_WEBHOOK_SECRET`) 검증 후 `push` 이벤트만 처리. `services_deploy_get_by_repo_branch`로 레포+브랜치 매칭(브랜치 미지정 배포는 push의 `repository.default_branch`와 비교) → 매칭된 배포마다 `auto_redeploy` 켜져 있으면 디바운스(`WATCH_DEBOUNCE_SECONDS`, 기본 30초 - 짧은 시간 연속 푸시는 마지막 것만) 예약, 꺼져 있으면 표시만.
- **DB 없는 기능** — `repos`/`builds`처럼 `services.py`뿐. 감시 상태는 전부 `Deploy`(`watch_commit_sha`/`watch_checked_at`)에 얹혀 있다. 디바운스 타이머(`Watch_Service.debounce_tasks`)는 메모리뿐 — 재시작하면 다음 웹훅·폴링이 다시 잡는다.
- 로컬 개발은 공개 URL이 없어 실제 웹훅을 못 받는다 - `smee.io` 중계 필요 (`README.md`).

## 모바일 앱 (`app/`, C1)

`app/`는 `features/`·`shared/`와 따로 있는 Expo 앱(독립 패키지, 순수 JS)이다. 기존 API만 부른다 (서버는 바꾸지 않았다. 다만 D2 에서 `Deploy_Read` 에 `open_incident_status` 를 더하고 `open_incident_id` 가 `needs_action` 인시던트도 덮게 했다). C1 범위는 배포 목록, 새 배포(분석 → 배포), 배포 상세(진행·로그·해설·이력·다시 배포·멈춤·다시 켜기·삭제), 환경변수 입력 카드, C2 에서 더한 계정 연결 화면(`/accounts`: 블록, AWS·GitHub 연결·확인·해제)까지다. D2 에서 인시던트 상세(`/incidents/[i_id]`), 배포 설정, 알림 목록·종 배지, 푸시 권한·토큰 등록, 알림 설정 화면이 더해졌다(푸시는 기기에서 미확인, EAS 프로젝트 id 없음. 웹 대응은 계획 E 에서 만들었다). 로그인, 스토어 빌드, 딥링크 복귀는 아직 없다. 웹과 같은 문구·상태 값을 쓰도록 웹 `ui/` 파일을 보고 옮겼으므로 양쪽을 같이 고친다 (목록은 `app/README.md`와 `docs/ui-spec.md`의 "앱"). 실제 기기에서는 확인하지 못했다.

### health / incidents / notifications (D1, 코드 완료 - 실제 AWS·SMTP·Expo 로는 아직 검증 전)
- 흐름·한도·재시작 때 정리는 [`architecture.md`](./architecture.md) "운영 감시와 자동 복구", 엔드포인트와 응답은 [`api-spec.md`](./api-spec.md) "Incidents", "Notifications · Devices".
- **원인 설명은 규칙 표뿐이다.** 서비스 상태 조회(`describe`)와 최근 헬스체크 5줄을 마스킹한 증거로 규칙에 맞추고, 없으면 기본 안내(`source: "none"`). 컨테이너 로그·ECS 이벤트 수집은 AWS 호출을 검증하지 않아 만들지 않았다. 운영 에이전트(D12)도 같은 이유로 없다.
- **재시작 = 같은 이미지로 서비스 갱신.** 실제로 작업이 다시 뜨는지 검증 전이다. 되돌릴 이전 이미지가 없으면(`bad_release` 제외) 재시작만 해 보고 사람에게 넘긴다.
- **`auto_recover` 기본값은 켜짐.** 배포별로 `PATCH /api/deploys/{d_id}/settings`로 끈다.
- **메일 설정이 없으면(`MAIL_HOST`·`MAIL_TO`) 메일은 건너뛴다** (줄도 남기지 않음). 푸시 `sent`는 Expo 가 받았다는 뜻일 뿐 기기 도착이 아니다 (영수증 확인 안 함).
- **웹 화면 (계획 E, 서버 변경 없음)**: 새로 생긴 `ui/` 폴더 둘과 `deploys/ui`·`shared/ui` 추가분. 코드 위치와 의존 방향은 [`architecture.md`](./architecture.md) "웹 운영 화면", 화면 모양은 [`ui-spec.md`](./ui-spec.md) "4. 운영 화면".
  - `incidents/ui/`: `api.js`(`getOne`만) · `constants.js`(상태·종류·조치 글, `problemLabel`) · `health.js`(15분 칸) · `timeline.js`(마법사가 한 일) · `IncidentDetailPage` `IncidentCard` `IncidentBadge` `IncidentExplain` `IncidentTimeline` `HealthBar` `ProblemBanner`
  - `notifications/ui/`: `api.js`(기기 등록 없음) · `constants.js` · `logic.js`(이동 경로·설정 값·배지 글) · `useUnreadCount.js` · `NotificationsPage` `NotificationSettingsPage` `NotificationItem` `BellLink`
  - `deploys/ui/` 추가: `DeploySettingsPage`(자동 재배포·자동 복구 스위치) · `HealthDot` · `StopDialog`(상세와 인시던트 상세가 공유)
  - `shared/ui/` 추가: `time.js`(UTC `Z` 없는 서버 시각) · `polling.js` · `usePolling.js` · `SettingSwitch.jsx`
- 알림은 사용자별이다 (로그인 계획 Task 7): 알림·기기·설정에 `u_id`가 있고, 로그인을 끈 모드와 주인 없는 배포는 옛 한 줄(`id=1`)·`MAIL_TO`를 쓴다. 규칙은 [`architecture.md`](./architecture.md) "로그인과 소유권".
- 알려진 한계(미뤄 둠): 같은 커밋 재배포 시 복구 막힘 유지, 설정 첫 읽기 경쟁, 알림 표 정리 없음, 검증 점검이 헬스 행으로 남지 않음 등. 목록은 `docs/worklog/2026-11-10.md`.

## 앞으로 생길 기능

| 기능 | 내용 | 마일스톤 |
|------|------|----------|
| `monitors` | 로그 감시(규칙) → 이상 감지 → 해설 → 조치안 | M9 |
