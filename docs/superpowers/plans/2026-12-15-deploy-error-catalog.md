# 배포 오류 목록 (문서·화면·자동 수집) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 배포 때 나는 오류를 목록으로 정리해 (1) 문서, (2) 웹·앱 화면으로 보여 주고, (3) 새 오류가 쌓이면 후보로 모아 규칙을 늘린다. 서버만 업데이트하면 앱·웹의 목록도 자동으로 늘어난다.

**Architecture:** 목록의 원본은 `features/explains/services.py` 의 `EXPLAIN_RULES`(지금 25개, 패턴·요약·원인·조치)다. 이 표에서 서버가 목록 API 로 내려 주고, 문서는 스크립트가 같은 표에서 만든다. 화면은 API 만 읽으므로 규칙이 늘면 앱 새 빌드 없이 서버 업데이트만으로 목록이 늘어난다. 규칙에 안 걸린 오류는 이미 `deploy_issues` 에 쌓이므로(`explain.source` 가 `llm`), 스크립트가 자주 나온 것을 후보로 뽑는다 - 규칙 추가는 사람이 검토한다(하드 룰 4: LLM 은 빈칸만 채우고 규칙은 코드로 확정).

**Tech Stack:** FastAPI, SQLAlchemy, React(웹), Expo(앱), pytest, node:test, jest.

**Spec:** 소유자 요청 2026-12-15 ("배포 시 오류 나는 것들 목록으로 정리해서 앱 업데이트 시 자동으로 추가" → 문서 목록 + 앱·웹 화면 + 자동 수집, 둘 다). 구조 규칙은 `docs/conventions.md`·`docs/architecture.md`.

## Global Constraints

- 한국어 주석·문구, 영어 식별자. 함수 위 한국어 한 줄 주석, docstring 없음. 기존 `=` 간격을 지킨다.
- 목록의 원본은 `EXPLAIN_RULES` 하나다. 문서·API·화면이 각자 복사본을 들지 않는다 (DRY).
- 목록 API 는 로그인 필요(`AUTH_ENABLED` 켬 모드) 이고 읽기 전용이며 비밀·사용자 데이터를 담지 않는다. 패턴(정규식) 문자열은 내려 주지 않는다.
- 규칙 자동 추가는 하지 않는다. 후보 수집만 자동, 채택은 사람.
- API 변경은 `docs/api-spec.md` 를 같은 변경에서 고친다 (하드 룰 10).
- 화면 규칙: 잘리거나 숨겨진 내용 없이, 어느 폭에서도 다 보인다 (`docs/conventions.md`).

## Review Focus

- 규칙이 0개이거나 요약이 빈 규칙: API 는 빈 목록·건너뜀으로 안전해야 한다 (Task 1 시험).
- 같은 요약이 두 규칙에 있는 경우: 화면 키가 겹치지 않아야 한다 → `id` 는 목록 순서가 아니라 요약 문자열의 짧은 해시 (Task 1 시험).
- 새 규칙을 추가하고 문서를 다시 만들지 않은 경우: 시험이 실패해 알린다 (Task 2 시험).
- 후보 수집이 비밀이 든 오류 문구를 그대로 출력하는 경우: `mask_text` 를 거친 값만 쓴다 (Task 3 시험).
- 아주 긴 조치 문장·긴 한글 줄: 화면이 줄바꿈으로 다 보여 준다 (Task 4·5 확인).

## File Structure

- Modify `features/explains/services.py`: `Explain_Service.services_explain_catalog() -> list[Explain_Catalog_Item]`.
- Modify `features/explains/scheme.py`: `Explain_Catalog_Item` (id, summary, cause, actions).
- Create `features/explains/router.py`: `GET /api/explains/catalog`. Modify `main.py`: 라우터 등록.
- Create `scripts/gen_error_catalog.py` → `docs/deploy-errors.md` (생성 파일).
- Create `scripts/error_candidates.py`: 규칙에 없는 오류 후보 집계 (읽기 전용).
- Create `features/explains/ui/` (웹 화면 `ErrorCatalogPage.jsx`, `api.js`) 와 앱 화면 `app/app/errors.js` + 컴포넌트.
- Modify `docs/api-spec.md`, `docs/ui-spec.md`, `docs/features.md`, `README.md`/`app/README.md` 해당 줄.
- Tests: `tests/test_explain_catalog.py`, `tests/test_error_catalog_doc.py`, `tests/test_error_candidates.py`, `tests/web/errorCatalog.test.js`, `app/src/__tests__/ErrorCatalog.test.js`.

---

### Task 1: 목록 API

**Files:** Modify `features/explains/scheme.py`, `features/explains/services.py`; Create `features/explains/router.py`; Modify `main.py`, `docs/api-spec.md`; Test `tests/test_explain_catalog.py`

**Interfaces:**
- Produces: `Explain_Catalog_Item(id: str, summary: str, cause: str, actions: list[str])`; `Explain_Service.services_explain_catalog() -> list[Explain_Catalog_Item]`; `GET /api/explains/catalog -> list[Explain_Catalog_Item]` (`id` = 요약 문자열 SHA-1 앞 10자).

- [ ] **Step 1: 시험 작성** — `test_catalog_has_one_item_per_rule`(개수 = `len(EXPLAIN_RULES)`), `test_catalog_ids_are_unique_and_stable`(두 번 불러도 같고 서로 다름), `test_catalog_hides_patterns`(응답 JSON 에 정규식 문자열이 없음), `test_catalog_endpoint_requires_login_when_auth_enabled`(토큰 없이 401), `test_catalog_endpoint_returns_list`(200, 첫 항목에 4개 키).
- [ ] **Step 2: 실패 확인** — `pytest tests/test_explain_catalog.py -v` → FAIL(없음).
- [ ] **Step 3: 구현** — 위 인터페이스대로. 라우터는 `Auth_Service.services_auth_current_user` 의존.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, `pytest tests/test_explains.py -q` 로 기존 해설 시험 유지.
- [ ] **Step 5: 문서·커밋** — `api-spec.md` 에 GET 한 줄. `git commit -m "feat(explains): 오류 해설 목록 API"`.

### Task 2: 문서 목록 생성

**Files:** Create `scripts/gen_error_catalog.py`, `docs/deploy-errors.md`; Test `tests/test_error_catalog_doc.py`

**Interfaces:**
- Consumes: `Explain_Service.services_explain_catalog()`.
- Produces: `render_catalog_markdown(items) -> str` (순수 함수), `python scripts/gen_error_catalog.py` 가 `docs/deploy-errors.md` 를 쓴다 (`--check` 면 쓰지 않고 다르면 종료 코드 1).

- [ ] **Step 1: 시험** — `test_render_contains_every_summary`, `test_doc_is_up_to_date`(파일 내용 == `render_catalog_markdown(...)`; 규칙을 더하고 문서를 안 만들면 실패).
- [ ] **Step 2: 실패 확인** → FAIL.
- [ ] **Step 3: 구현** — 요약을 제목으로, 원인·조치를 목록으로 쓰는 마크다운. 줄 끝 `\n` 고정.
- [ ] **Step 4:** `python scripts/gen_error_catalog.py` 실행해 문서 생성, 시험 PASS.
- [ ] **Step 5: 커밋** — `docs/deploy-errors.md` 맨 위에 "생성 파일 - 규칙은 `features/explains/services.py` 에서 고친다" 한 줄.

### Task 3: 새 오류 후보 수집

**Files:** Create `scripts/error_candidates.py`; Test `tests/test_error_candidates.py`

**Interfaces:**
- Produces: `collect_candidates(issues: list[tuple[str, str, str|None]]) -> list[Candidate]` — 입력 `(step, error_msg, explain_json)`, `explain.source != "rule"` 인 것만, `step`+정규화한 문구(`services_explain_signature` 와 같은 규칙)로 묶어 `(signature, step, count, sample)` 을 많이 나온 순으로. `sample` 은 `mask_text` 를 거친 앞 300자. CLI 는 DB 를 **읽기 전용**으로 열어 표로 출력하고 어떤 것도 바꾸지 않는다.

- [ ] **Step 1: 시험** — `test_rule_hits_are_excluded`, `test_same_signature_is_grouped_and_counted`, `test_sample_is_masked`(토큰 모양 문자열이 출력에 없음), `test_empty_input_returns_empty`.
- [ ] **Step 2: 실패 확인** → FAIL.
- [ ] **Step 3: 구현** — 서명 규칙은 기존 `services_explain_signature` 를 재사용한다 (새로 만들지 않는다).
- [ ] **Step 4: 통과 확인**, 이어서 `data/wizard.db` 가 아닌 시험 DB 로만 돌린다.
- [ ] **Step 5: 커밋.**

### Task 4: 웹 화면

**Files:** Create `features/explains/ui/ErrorCatalogPage.jsx`, `features/explains/ui/api.js`, `features/explains/ui/logic.js`; Modify 라우터·상단 메뉴·`docs/ui-spec.md`; Test `tests/web/errorCatalog.test.js`

**Interfaces:**
- Consumes: `GET /api/explains/catalog`.
- Produces: `/errors` 화면 — 요약 목록(검색 입력 하나), 항목을 누르면 원인·조치가 펼쳐진다. `filterCatalog(items, query) -> items` (요약·원인·조치에서 대소문자 무시 부분 일치, 빈 검색어는 전체).

- [ ] **Step 1: 시험** — `filterCatalog` 의 빈 검색어·일치·불일치·한글 부분 일치.
- [ ] **Step 2: 실패 확인** — `npm run test:web` 한 줄 FAIL.
- [ ] **Step 3: 구현** — 불러오는 중·실패·빈 목록 상태 문구를 둔다 (실패는 "목록을 불러오지 못했습니다" + [다시 시도]).
- [ ] **Step 4:** `npm run test:web`, `npm run build`, 브라우저로 320·1280px, 밝게·어둡게 한 번씩 확인(넘침 없음).
- [ ] **Step 5: 커밋.**

### Task 5: 앱 화면

**Files:** Create `app/app/errors.js`, `app/src/components/errors/ErrorCatalog.js`; Modify 앱 내비게이션·`app/README.md`; Test `app/src/__tests__/ErrorCatalog.test.js`

**Interfaces:**
- Consumes: 웹과 같은 API. 필터 함수는 웹과 같은 동작(앱 쪽 복사본은 시험으로 같은 케이스를 고정).
- Produces: `/errors` 화면, 한 화면에 목록(자체 스크롤), 항목 펼침. 앱 설정 메뉴에 "배포 오류 모음" 진입.

- [ ] **Step 1: 시험** — 렌더(항목 수), 검색 입력으로 걸러짐, 불러오기 실패 시 [다시 시도], 긴 문장 줄바꿈 접근성 이름.
- [ ] **Step 2: 실패 확인**, **Step 3: 구현**, **Step 4:** `cd app && npx jest src/__tests__/ErrorCatalog.test.js`, `npx expo export --platform web`.
- [ ] **Step 5: 커밋.**

### Task 6: 마무리 (기록·서버 반영)

- [ ] 문서: `docs/features.md`(explains 줄), `docs/ui-spec.md`, `docs/milestones.md` 에 한 줄, `HISTORY.md`, `docs/worklog/2026-12-15.md`.
- [ ] 전체 확인: `pytest tests/test_explain_catalog.py tests/test_error_catalog_doc.py tests/test_error_candidates.py tests/test_explains.py -q`, `npm run test:web`, `npm run build`.
- [ ] 서버 반영 (push 후 SSM 으로 pull·빌드·재시작, 진행 중인 배포가 없을 때만). 앱은 다음 EAS 빌드에 들어간다.

## Self-Review

- 요청 3가지: 목록 문서(Task 2), 앱·웹 화면(Task 4·5), 자동 추가(규칙이 늘면 API 가 늘어 화면이 자동 반영 = Task 1, 새 오류 후보 자동 수집 = Task 3). 규칙 채택은 자동이 아니라 사람이 한다 - 하드 룰 4 와 맞춘 선택이다.
- 이름 일치: `Explain_Catalog_Item`, `services_explain_catalog`, `render_catalog_markdown`, `collect_candidates`, `filterCatalog` 가 각 Task 의 Interfaces 와 같다.
- 비율: 화면 두 개가 가장 크다. 서버·스크립트 부분은 짧게 유지한다.
