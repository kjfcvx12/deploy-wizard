# M11 쇼케이스 갤러리 설계 (2026-12-12)

기능 하나(`features/gallery`)로 "내가 배포한 서비스를 다른 사람에게 보여 주고, 의견을 받는다"를 만든다. 기초 결정은 [`docs/app-web/07-community-and-plans.md`](../../app-web/07-community-and-plans.md) 1·2절 (D13~D16, O-3). 이 문서는 그 중 **첫 단계**만 정한다.

## 1. 왜

배포 마법사가 끝나면 사용자에게 남는 것은 주소 하나다. 그 서비스를 다른 사람에게 자랑하고, 쓴 사람의 반응(댓글·개선 제안)을 받는 곳이 있으면 마법사가 "배포하고 끝"이 아니라 "만든 것을 보여 주는 곳"이 된다. 주인이 직접 켠 서비스만 올라간다는 점(D13)이 이 기능의 신뢰 바탕이다.

## 2. 목표 / 비목표 / 반(反)목표

**목표**
- 주인이 배포 상세에서 [갤러리에 공개]를 켜면 제목·한 줄 소개와 함께 목록에 오른다. 끄면 바로 사라진다.
- 누구나(로그인 없이) 목록·상세를 본다. 의견은 로그인한 사용자만 쓴다 (O-3).
- 의견은 `댓글`·`개선 제안` 두 종류. 주인은 답글을 달 수 있다.
- 누구나(로그인) 신고하고, 신고가 쌓이면 의견이 임시 숨김이 된다. 주인은 자기 서비스의 의견을 숨길 수 있다.
- 공개된 서비스가 죽어 있으면 카드에 "응답 없음"이 보인다.
- 웹과 앱(Expo) 둘 다에 화면이 있다 (앱이 뒤).

**비목표 (이번 단계에서 하지 않는다)**
- 의견 AI 정리·주인 메일 (07의 3절). 다음 단계. 그래서 `digested` 상태, `feedback_digests` 표도 만들지 않는다.
- 요금제·구독·결제 (07의 4절). 따로 진행.
- 새 의견이 달렸을 때의 알림. 주인은 배포 상세에서 의견 개수만 본다.
- MCP 도구, 갤러리 검색·정렬·태그·좋아요·팔로우.
- 이미지·스크린샷 업로드, 마크다운·링크가 걸린 본문.

**반목표 (기술적으로 돼도 실패인 것)**
- 주인이 모르는 사이에 서비스가 공개되는 것 (자동 공개 없음, 기본 비공개).
- 공개 API가 비공개 정보를 흘리는 것: 레포 주소(private 레포일 수 있음), 오류·로그, 계정·AWS 식별자, 이메일, 내부 `d_id`.
- 갤러리가 피싱·악성 주소를 퍼뜨리는 통로가 되는 것.

## 3. 제약

- 서버는 아직 내 PC에서만 돈다. 다른 사람이 실제로 보려면 [`docs/deploy-ops.md`](../../deploy-ops.md)의 서버 배포가 먼저다. 이 단계는 **로컬에서 두 사용자(또는 로그인 없이 보기)로 확인**하는 데까지 한다.
- `AUTH_ENABLED=true`(현재 .env)에서 공개 읽기 라우트만 인증 없이 열고, 나머지는 `Current_User`를 쓴다. 꺼짐 모드(`AUTH_ENABLED=false`)에서는 사용자가 없으므로 공개 켜기·의견 쓰기는 막고(한국어 안내) 읽기만 된다.
- 의견·제목·소개는 믿지 않는 입력이다: 화면은 텍스트로만 그리고(HTML 삽입·자동 링크 없음), 저장 전 `mask_text`(하드 룰 6), 길이 상한.
- 새 AWS 호출은 없다 (하드 룰 1·2·3 무관). 자동 숨김은 **의견 글 표시 여부**일 뿐 AWS 리소스 조치가 아니므로 하드 룰 3의 자동 조치 목록을 늘리지 않는다.
- 하드 룰 8, 파이프라인, `deploys` 상태값은 건드리지 않는다.

## 4. 접근

| | 방식 | 판단 |
|---|---|---|
| A | 07 초안 그대로: `deploys`에 공개 열 5개를 더하고 `gallery`가 그 열을 쓴다 | 기능끼리는 services로만이라는 규칙이 흔들리고, 배포 코드에 손이 간다 |
| **B (선택)** | `gallery`가 자기 표(공개 목록·의견·신고·차단)를 갖고 `deploys`는 건드리지 않는다. 주소·상태·응답 여부는 `deploys` services로 읽는다 | 구조와 맞고, 배포 경로에 영향이 없다 |

선택은 에이전트(저)의 판단이고, 07의 "`deploys`에 열 추가" 초안과 달라진 점이다.

## 5. 설계

### 5.1 표 (모두 `features/gallery/models.py`)

| 표 (PK) | 열 |
|---|---|
| `gallery_listings` (`g_l_id`) | `d_id`(unique, FK deploys), `u_id`(주인), `title`(≤60), `description`(≤200), `hidden_at`(운영자 숨김, 비면 정상), `published_at`, `created_at`, `updated_at` |
| `feedbacks` (`f_id`) | `g_l_id`, `u_id`(작성자), `kind`(`comment`\|`suggestion`), `body`(≤500), `status`(`visible`\|`hidden`), `parent_id`(주인 답글이면 원 의견 `f_id`, 한 단계만), `created_at` |
| `feedback_reports` (`f_r_id`) | `f_id`, `u_id`(신고자), `reason`(≤200, 비어도 됨), `created_at`, `(f_id, u_id)` unique |
| `gallery_blocks` (`g_b_id`) | `u_id`(unique), `reason`, `created_at` — 의견 쓰기 금지 |

- 목록에 있다 = `gallery_listings` 행이 있다. 끄기 = 행 삭제(의견도 함께 삭제). 다시 켜면 새 행이다 (의견은 이어지지 않는다). 숨김 `hidden_at`은 운영자가 쓴다.
- 새 열·표는 기존 방식대로 `shared/database.py`의 `ENSURE_COLUMNS`(옛 DB용)·모델 주석과 일치시킨다. 새 표는 `create_all`이 만든다.

### 5.2 공개 규칙

- 켤 수 있는 조건: 내 배포(`u_id` 일치)이고 상태가 `running`이며 `endpoint`가 있다. 한 배포에 목록 하나.
- 켠 뒤 배포가 `running`이 아니게 되면(`stopped`·`failed` 등) 카드는 남되 **"멈춤" 배지**를 보이고 [열기] 링크는 감춘다. 배포가 `deleting`·`deleted`면 목록·상세에서 보이지 않는다 (읽을 때 배포 상태로 판정하므로 삭제 훅이 필요 없다). 계정 삭제(`DELETE /api/me`)는 `services_auth_account_delete`의 기록 삭제 단계에서 `gallery`의 `services_gallery_forget_user`를 불러 주인의 목록과 쓴 의견을 지운다 (다른 기능과 같은 `..._forget_user` 방식).
- 응답 없음 표시(K-08): 새 점검 루프 없이 `deploys.health_state`(`unhealthy`)를 읽어 카드에 "응답 없음", `unknown`은 표시 없음.
- [열기] 링크는 사용자가 적은 주소가 아니라 **배포의 `endpoint`**(AWS가 준 https 주소)만 쓴다. 제목·소개는 일반 텍스트다. 이것이 피싱 1차 방어다.

### 5.3 API (경로·본문·오류는 구현 때 `docs/api-spec.md`에 같이 적는다)

| Method | Endpoint | 인증 | 설명 |
|---|---|---|---|
| GET | `/api/gallery` | 없음 | 목록 (숨김·삭제된 배포 제외), `after` 커서, 한 페이지 20 |
| GET | `/api/gallery/{g_l_id}` | 없음 | 상세 + 보이는 의견(주인 답글 포함, 숨김 제외) |
| PUT | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 공개 켜기·수정 `{title, description}` |
| DELETE | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 공개 끄기 |
| GET | `/api/deploys/{d_id}/gallery` | 로그인(주인) | 내 공개 상태와 의견 수 (배포 상세용) |
| POST | `/api/gallery/{g_l_id}/feedbacks` | 로그인 | 의견 쓰기 `{kind, body, parent_id?}` (`parent_id`는 주인만) |
| POST | `/api/feedbacks/{f_id}/report` | 로그인 | 신고 `{reason?}` |
| POST | `/api/feedbacks/{f_id}/hide` | 로그인(그 목록의 주인) | 숨김 |

공개 응답의 필드는 허용 목록으로 만든다: 목록·상세 — `g_l_id`, `title`, `description`, `language`, 열기 `url`(running일 때), `state`(`running`/`stopped`/`unresponsive`), 주인 표시 이름, `published_at`, 의견 수. 의견 — `f_id`, `kind`, `body`, 작성자 표시 이름, `created_at`, 답글. **스키마가 공개 필드만 담는 별도 Pydantic 클래스**여야 하고 `Deploy_Read`를 재사용하지 않는다.

### 5.4 신고·숨김·차단

- 신고는 사용자당 대상당 한 번. 서로 다른 신고자 **3명**이 되면 의견 `status`가 `hidden`이 된다 (자동 숨김 값 3은 `shared/settings.py`에서 바꿀 수 있게). **목록 자체도 신고할 수 있다** (피싱 방어, 에이전트 판단): `POST /api/gallery/{g_l_id}/report`, 같은 3명 규칙으로 `hidden_at`이 채워져 목록·상세에서 사라지고 주인에게는 "숨겨짐"으로 보인다. 표는 `feedback_reports`에 `g_l_id`(nullable)와 `f_id`(nullable) 중 하나만 채우는 방식 또는 `gallery_reports` 따로 - 빌더 판단.
- 제목·소개에는 별도 필터를 두지 않는다 (신고와 운영자 스크립트가 방어, 에이전트 판단).
- 숨김 의견은 의견 수·공개 목록에서 빠지고, 작성자와 주인에게는 "숨겨짐"으로 보인다. 부모 의견이 숨겨지면 그 답글도 함께 숨긴다. 답글도 신고·숨김 대상이다. 주인 답글은 주인만 쓸 수 있고, 의견 쓰기 폼은 `parent_id` 없는 의견만 받는다.
- 주인은 자기 목록의 의견을 `hide`할 수 있다 (되돌리기는 이 단계에 없음).
- 차단(K-07)·운영자 숨김 해제는 화면 없이 **운영자 스크립트** `scripts/gallery_admin.py`(`block`/`unblock`/`unhide`/`hide-listing`, 기본은 보기만, `--yes`로 실행)로 한다. 차단된 사용자의 쓰기는 한국어 403.
- 남용 방지: 사용자당 하루 의견 20개, 목록당 같은 사용자 1분에 3개. 공개 GET은 IP당 분당 상한(`features/accounts/limiter.py`의 방식을 재사용하거나 같은 모양으로). IP는 기본으로 직접 연결 주소만 쓰고, `X-Forwarded-For`는 설정(`TRUSTED_PROXY_HEADER`, 기본 꺼짐)을 켠 때만 믿는다 (서버 공개 때 켠다, 에이전트 판단).
- [공개 끄기]는 의견이 함께 지워지므로 확인 창을 거친다. 배포가 삭제돼 숨겨진 목록과 그 의견은 서버가 켜질 때·주인 계정 삭제 때 정리한다.

### 5.5 화면

- **웹**: 상단 메뉴에 [갤러리](로그인 없이 접근, 경로 보호의 예외), `/gallery` 목록(카드: 제목, 소개, 언어, 상태 배지, 의견 수), `/gallery/:g_l_id` 상세(소개, [열기] 새 탭 `noopener noreferrer nofollow`, 의견 목록, 의견 쓰기 폼, 신고·숨김·답글 버튼), 배포 상세에 공개 설정 영역(켜기·끄기, 제목·소개 입력, 의견 수 링크). 문구·"?" 도움말·320~1280px 넘침 없음·숨김 내용 없음은 기존 규칙(`docs/ui-spec.md`, `docs/conventions.md`)을 따른다.
- **앱**: 같은 흐름의 화면(목록, 상세, 의견 쓰기, 신고). 한 화면 규칙(고정 내용은 스크롤 없이, 목록만 안에서 스크롤).
- 표시 이름 정책은 6절 열린 결정 1.

### 5.6 검증

- `pytest`(가짜 DB·시계): 공개 필드 허용 목록(비공개 정보 누수 없음), 켜기 조건, 상태별 카드, 의견 상한·마스킹, 신고 3명 숨김, 차단, 계정 삭제 정리, 꺼짐 모드 동작.
- 웹은 `npm run test:web`·`npm run build`와 mocked-API Playwright + 가능하면 실제 서버로 두 사용자(또는 하나 + 로그아웃 상태) 확인. 앱은 `jest`·`expo export`. 실제 기기·실제 다른 사람의 접속은 이 단계 밖(서버 공개 전).

## 6. 열린 결정 (소유자)

(빌더 점검 결과 나온 나머지 질문 - 목록 신고, 제목 필터, 숨김의 영향, 프록시 IP, 끄기 확인 - 은 5.4에 에이전트 판단으로 적었다.)

1. ~~공개 화면에 보일 이름~~ **확정 (소유자 2026-12-12)**: 자동 익명 "사용자 N". 목록(서비스)마다 번호를 매기고(주인은 "주인"), 같은 사람은 그 목록 안에서 같은 번호. 이메일·Google 이름은 공개 응답에 절대 넣지 않는다. 표시 이름을 만드는 함수는 한 곳에 둔다.

## 7. 빌더에게 맡기는 것

파일 분할과 함수 이름(컨벤션 따라), 표·열의 정확한 타입과 인덱스, 커서 방식, 오류 문구, 카드·폼의 정확한 모양, 상한 값 미세 조정, 시험 구성, 웹·앱 작업 순서(백엔드 → 웹 → 앱, 앱이 뒤).

## 8. 같이 고칠 문서

`docs/api-spec.md`, `docs/features.md`(gallery 행), `docs/architecture.md`, `docs/ui-spec.md`, `docs/milestones.md`(M11), `docs/app-web/07-community-and-plans.md`(접근 B로 달라진 점 한 줄).
