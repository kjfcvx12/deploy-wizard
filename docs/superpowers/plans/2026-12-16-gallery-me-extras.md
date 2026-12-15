# 갤러리 탭·필터·링크 복사·통계 + 내 정보 추가 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use checkbox syntax.

**Goal:** (갤러리) 전체/내 글/좋아요한 글 탭, 언어·상태 필터, 링크 복사, 내 글 통계. (내 정보) 내 갤러리 글 바로가기, 내 데이터 내려받기(JSON), 알림 설정(웹), 로그인 기기 목록·끊기.
**Spec (owner 2026-12-16, 전부 선택):** 기존 데이터만 쓴다. 기존 화면(개인 토큰 `MeTokensPage`, 앱 `notification-settings`)이 있으면 새로 만들지 말고 보강·연결한다. 별명 줄과 같은 "내 정보 메뉴 줄" 형식을 따른다.

## Global Constraints
- 한국어 주석(함수 위 한 줄)·문구, 영어 식별자, docstring 없음, 기존 `=` 간격. 공개 카드에 이메일·실명·d_id·레포 주소 금지.
- 데이터 내려받기에는 비밀(토큰 해시·refresh 토큰·AWS 키·SECRET)과 남의 개인정보를 넣지 않는다. `mask_text` 통과. 파일명 `deploy-wizard-export-YYYYMMDD.json`, 로그인 필요, 분당 1회 제한.
- 로그인 기기 끊기는 본인 refresh 토큰만, 현재 기기 끊기는 로그아웃과 같다. 목록에는 기기 이름(User-Agent 요약)·마지막 사용 시각만, IP 저장·노출 없음.
- 갤러리 `scope=mine|liked` 는 로그인 필요(없으면 401), `language`/`state` 는 허용 목록 검사(없는 값 400), 기존 정렬·검색·페이지와 함께 동작.
- 화면: 320~1280px 잘림 없이. API 변경은 `docs/api-spec.md`, 화면은 `docs/ui-spec.md`, 앱은 `app/README.md`.
- 서버·AWS 변경 없음(서버는 내려 둠). 시험은 로컬만.

## Review Focus
- `scope=mine` 인데 숨김(hidden) 처리된 내 글: 내 목록에는 "숨김됨"으로 보이되 공개 목록에는 안 나온다.
- 좋아요한 뒤 글이 내려가거나 숨겨짐: 좋아요한 글 탭에서 빠진다(404 대신 제외).
- 데이터 내려받기에 다른 사용자의 이메일·별명이 섞이지 않는다(의견 작성자 포함).
- 기기 목록에서 남의 기기 끊기 시도: 404.
- 필터·탭 조합에서 빈 결과: 빈 상태 문구, 오류 아님.
- 통계의 접속자·좋아요 수가 목록 카드의 수와 같다.

## Tasks
### Task 1 (backend): 갤러리 탭·필터·통계
`GET /api/gallery?scope=all|mine|liked&language=&state=` (+기존 sort/q/after/offset), `GET /api/me/gallery/stats` → 내 글별 `{g_l_id, title, like_count, view_count, feedback_count, hidden}` + 합계. 시험: Review Focus 1·2·5·6.
### Task 2 (backend): 내 정보 — 내보내기·기기 목록
`GET /api/me/export`, `GET /api/me/sessions`, `DELETE /api/me/sessions/{id}`. 시험: Review Focus 3·4 + 분당 제한.
### Task 3 (web): 갤러리 탭·필터·링크 복사·통계, 내 정보 줄(내 갤러리 글, 내 데이터 내려받기, 알림 설정, 로그인 기기)
링크 복사는 `/gallery/{id}` 절대 주소(웹: 클립보드, 실패 시 선택 가능한 입력칸). 알림 설정(웹)은 기존 앱 `notification-settings` 가 쓰는 API를 확인해 같은 항목을 웹에 둔다(없으면 보고).
### Task 4 (app): 탭·필터·링크 공유(`Share`)·통계, 내 정보 줄(내 갤러리 글, 내 데이터 내려받기=공유 시트로 JSON 문자열, 로그인 기기). 알림 설정은 이미 있음.
