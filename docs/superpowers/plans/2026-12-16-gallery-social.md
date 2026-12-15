# 갤러리 수정·게시자·좋아요·접속자·검색·정렬 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use checkbox syntax.

**Goal:** 갤러리에서 (1) 게시자가 상세에서 바로 수정·화면 다시 찍기·(웹)직접 올리기, (2) 게시자 별명·게시일·접속자수·좋아요, (3) 검색과 정렬(최신·좋아요·접속자)을 쓴다.
**Spec (owner 2026-12-16):** 게시자=기본 자동 별명, 사용자가 수정 가능. 접속자수=상세 열람, 사람(로그인 사용자 또는 비로그인 브라우저)당 하루 1회, 게시자 본인 열람은 세지 않음, IP 저장 없음(해시만). 좋아요=로그인 사용자 1인 1표(다시 누르면 취소), 본인 글 불가. 기본 정렬 최신순, 정렬 최신·좋아요·접속자, 검색은 제목·설명. 앱 직접 올리기는 새 EAS 빌드가 필요해 이번엔 제외하고 문서에 남긴다.

## Global Constraints
- 한국어 주석(함수 위 한 줄)·문구, 영어 식별자, docstring 없음, 기존 `=` 간격. 공개 카드에 이메일·실명·d_id·레포 주소를 넣지 않는다(공개 허용 목록).
- 별명: 2~20자, `mask_text` 통과, 욕설 필터는 기존 갤러리 입력 검사와 같은 경로를 쓴다. 자동 별명은 사용자별 고정(예: `익명-` + 안정적 해시 4~6자). 별명은 사용자 표(users)가 아니라 갤러리용 열에 둔다(`users.display_nick` 새 열, `ENSURE_COLUMNS` 에 등록). 의견의 `author_label` 도 같은 별명을 쓴다(기존 규칙과 충돌하면 기존 규칙을 바꾸지 말고 보고).
- 새 표: `gallery_likes(g_l_id, u_id, unique)`, `gallery_views(g_l_id, viewer_hash, day, unique)`; 카드에 `like_count`, `view_count`, `liked_by_me`(로그인 시), `author_nick`.
- 검색어·정렬 값은 허용 목록으로 검사, 검색은 파라미터 바인딩(`LIKE` 이스케이프). 조회수 기록은 요청 속도 제한과 같은 공개 제한 안에서.
- 화면: 320~1280px 잘림 없이, 웹·앱 같은 규칙. API 변경은 `docs/api-spec.md`, 화면은 `docs/ui-spec.md`.
- 요금·서버 적용은 이 계획 밖(소유자 확인 후 별도).

## Review Focus
- 같은 사람이 좋아요 두 번/연타: 1표만(unique 제약 + 멱등).
- 본인 글 좋아요·본인 열람: 세지 않고 오류 대신 무시/409 메시지.
- 숨김(hidden)·내려간 글의 상세/좋아요/조회: 404.
- 검색어가 `%`·`_`·아주 긴 값·빈 값: 안전하게 처리(상한 60자).
- 정렬 값이 목록 밖: 400, 동점은 최신순으로 안정 정렬.
- 별명 수정으로 이메일·비밀처럼 생긴 문자열 입력: 마스킹/거절.

## Tasks
### Task 1 (backend): 별명·좋아요·접속자수·검색·정렬
Files: features/gallery/{models,crud,scheme,services,router}.py, features/auth(별명 읽기·수정은 auth services 경유), shared/database.py(ENSURE_COLUMNS), docs/api-spec.md; tests/test_gallery_social.py
- `GET /api/gallery?sort=latest|likes|views&q=` ; 카드에 `author_nick, like_count, view_count, liked_by_me, published_at`.
- `POST /api/gallery/{g_l_id}/like`(로그인) 토글 → `{liked, like_count}`; 본인 글 409.
- `POST /api/gallery/{g_l_id}/view` 또는 상세 조회 시 기록(둘 중 단순한 쪽): 하루 1회·본인 제외.
- `GET/PUT /api/me/nick` (또는 기존 me 라우터에 맞춰) 별명 조회·수정.
- 시험: Review Focus 6개 + 정렬 3종 + 검색 기본.
### Task 2 (backend): 화면 다시 찍기
- `POST /api/gallery/{g_l_id}/recapture`(주인, 숨김 불가) → 백그라운드 캡처 재실행, 분당 1회 제한. 시험: 주인만, 제한, 캡처 꺼짐이면 409 안내.
### Task 3 (web): 갤러리 화면
- 목록 상단: 검색칸 + 정렬 선택(최신/좋아요/접속자), 카드에 별명·게시일·좋아요 수·접속자수·좋아요 버튼(로그인 시).
- 상세: 게시자(`is_owner`)는 같은 화면에서 [수정](제목·설명)·[화면 다시 찍기]·[화면 직접 올리기]; 별명 수정은 **내 정보 화면**(웹 `/me` 류, 앱 `me`)에서만 한다(소유자 2026-12-16). 갤러리 화면에는 별명 입력을 두지 않는다.
### Task 4 (app): 같은 내용에서 직접 올리기만 제외. 별명 수정은 앱 내 정보(me) 화면. `app/README.md` 에 이유(expo-image-picker·새 빌드) 기록.
### Task 5: 전체 시험·병합·소유자 확인 뒤 push·서버 반영.
