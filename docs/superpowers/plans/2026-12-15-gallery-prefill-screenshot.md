# 갤러리 미리 채우기(리드미)·홈페이지 화면 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 배포를 갤러리에 올릴 때 (1) 리드미가 있으면 제목은 앱 이름, 설명은 리드미 요약으로 미리 채우고, (2) 그 배포의 홈페이지 화면(스크린샷)과 링크를 함께 보여 준다.

**Architecture:** 리드미는 배포 때 이미 읽는 레포(분석 단계)에서 앞부분만 `deploys.readme_excerpt` 에 저장하고, 게시 화면이 `GET /api/gallery/prefill/{d_id}` 로 규칙(코드)으로 만든 제목·설명 초안을 받아 채운다(LLM 없음, 사용자가 고친 뒤 게시). 화면은 게시할 때 서버가 **Docker 컨테이너 안의 헤드리스 Chromium** 으로 그 배포의 주소 하나만 열어 한 장 찍어 `data/gallery/` 에 저장하고, 공개 읽기 API 로 내려 준다. 사용자가 직접 올린 이미지도 허용한다(자동 캡처 실패 때의 대안). 컨테이너 격리는 사용자 앱의 자바스크립트가 서버 호스트·AWS 메타데이터에 닿지 않게 하는 핵심 안전장치다.

**Tech Stack:** FastAPI, SQLAlchemy, Docker(Playwright 이미지), React(웹), Expo(앱).

**Spec:** 소유자 요청과 결정 2026-12-15 — "리드미 있으면 갤러리 등록 때 제목=앱 이름·내용=리드미 요약 자동 작성, 갤러리에 작성하면 홈페이지 화면과 링크도 같이 출력". 결정: 요약은 **규칙으로 자름**, 화면은 **서버 자동 캡처를 기본으로 하고 사용자가 직접 올리는 것도 가능**. 갤러리 설계는 [`2026-12-12-gallery-design.md`](../specs/2026-12-12-gallery-design.md).

## Global Constraints

- 한국어 주석·문구, 영어 식별자. 함수 위 한국어 한 줄 주석, docstring 없음, 기존 `=` 간격.
- 갤러리 글자 한도: 제목 60자, 설명 200자 (`Gallery_Listing`). 초안은 그 안에서 만든다.
- 외부 명령은 `proc_run` 과 목록 인자로만 (하드 룰 7). 비밀값은 `mask_text` 를 거친다 (하드 룰 6).
- 자동 캡처는 **그 배포의 `endpoint` 한 주소**만 연다. 사용자가 넣은 임의 주소를 열지 않는다.
- 캡처 컨테이너: 읽기 전용 파일시스템, 메모리 1g·CPU 1개 제한, 제한 시간 30초, 호스트 경로는 출력용 임시 폴더 하나만 연결, 끝나면 삭제(`--rm`).
- 이미지 업로드: PNG·JPEG·WebP 만(파일 앞부분 바이트로 판별), 1MB 이하, 업로드 이미지는 서버가 다시 인코딩해 메타데이터를 제거한다.
- 화면: 잘리거나 숨은 내용 없이 320~1280px 모두 다 보인다 (`docs/conventions.md`).
- 요금·서버 변경(Docker 이미지 받기, IMDS 홉 제한)은 소유자 확인 후에만 서버에 적용한다.

## Review Focus

- 리드미가 없거나 비어 있음: 초안은 제목=저장소 이름, 설명 빈 값, 오류 없이 (Task 1 시험).
- 리드미가 배지·이미지·링크·코드 블록으로 시작: 첫 "글 문단"을 찾는다 (Task 1 시험).
- 제목·설명이 한도보다 김: 말줄임 없이 단어 경계에서 잘리고 한도를 넘지 않는다 (Task 1 시험).
- 배포 주소가 사설·링크로컬 IP(`169.254.*`, `10.*`)를 가리키는 경우: 캡처 안 함 (Task 2 시험).
- 캡처 실패·시간 초과: 게시는 성공하고 화면만 "화면 없음"으로 보인다 (Task 2 시험).
- 아주 큰 이미지·확장자 위장 파일 업로드: 거절 (Task 3 시험).

## File Structure

- Modify `features/deploys/models.py`(`readme_excerpt`), `shared/migrate.py` 또는 `ensure_columns` 경로(새 열), `features/deploys/pipeline.py`(분석 단계에서 저장).
- Create `features/gallery/prefill.py`: `readme_prefill(readme: str | None, repo_name: str) -> Prefill_Draft` (순수 함수).
- Create `features/gallery/screenshot.py`: 주소 검사 `screenshot_target_ok(url)`, 컨테이너 캡처 `screenshot_capture(url, out_path)`, 업로드 검사 `screenshot_validate_upload(data: bytes)`.
- Modify `features/gallery/{models,scheme,crud,services,router}.py`, `shared/settings.py`(`GALLERY_DIR`, `SCREENSHOT_IMAGE`).
- Create `deploy/screenshot/capture.js`(컨테이너 안에서 도는 한 장 찍기 스크립트), 이미지 이름은 설정값.
- Modify 웹 `features/gallery/ui/*`, 앱 `app/src/...gallery...`, `docs/api-spec.md`, `docs/ui-spec.md`, `docs/architecture.md`, `docs/deploy-ops.md`.
- Tests: `tests/test_gallery_prefill.py`, `tests/test_gallery_screenshot.py`, `tests/test_gallery_publish_screenshot.py`, 웹·앱 시험.

---

### Task 1: 리드미 저장과 초안 API

**Files:** Modify `features/deploys/models.py`, `features/deploys/pipeline.py`, 열 추가 경로; Create `features/gallery/prefill.py`; Modify `features/gallery/{scheme,services,router}.py`, `docs/api-spec.md`; Test `tests/test_gallery_prefill.py`

**Interfaces:**
- Produces: `Deploy.readme_excerpt: str | None`(최대 4000자, `mask_text` 적용). `readme_prefill(readme: str | None, repo_name: str) -> Prefill_Draft(title: str, description: str)`. `GET /api/gallery/prefill/{d_id}` → `Prefill_Draft` (배포 주인만, 없으면 404, 주인 아님 404).

- [ ] **Step 1: 시험 작성** — `test_title_is_first_h1`(`# My App` → `My App`), `test_title_falls_back_to_repo_name`, `test_description_skips_badges_images_links_and_code`(배지·`![..]`·` ``` ` 블록·HTML 줄을 건너뛰고 첫 글 문단), `test_description_is_cut_at_word_boundary_within_200`, `test_title_within_60`, `test_empty_or_none_readme`, `test_endpoint_returns_draft_for_owner`, `test_endpoint_404_for_other_user`.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_gallery_prefill.py -v` → FAIL.
- [ ] **Step 3: 구현** — 마크다운을 최소 규칙으로 줄 단위 처리(외부 라이브러리 추가 없음). 파이프라인 분석 단계에서 README 후보 파일(`README.md`·`README.rst`·`README`)을 읽어 4000자까지 저장.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS + `pytest tests -k "deploy" -q`.
- [ ] **Step 5: 문서·커밋** — `api-spec.md` 에 GET 한 줄, `git commit -m "feat(gallery): 리드미 초안 API"`.

### Task 2: 자동 캡처 (컨테이너)

**Files:** Create `features/gallery/screenshot.py`, `deploy/screenshot/capture.js`; Modify `features/gallery/{models,services}.py`, `shared/settings.py`; Test `tests/test_gallery_screenshot.py`

**Interfaces:**
- Produces: `screenshot_target_ok(url: str, resolver=socket.getaddrinfo) -> bool` (https, 호스트가 `.on.aws` 로 끝남, 해석된 모든 IP 가 전역 공인 주소); `screenshot_capture(url: str, out_path: Path, runner=proc_run) -> bool` (컨테이너 한 번, 성공이면 파일 존재·크기 0 초과); `Gallery_Listing.screenshot_path: str | None`.

- [ ] **Step 1: 시험 작성** — `test_target_rejects_http`, `test_target_rejects_non_on_aws_host`, `test_target_rejects_private_and_link_local_ip`(가짜 resolver), `test_target_accepts_public_on_aws`, `test_capture_builds_locked_down_docker_args`(가짜 runner 가 받은 인자에 `--rm`, `--read-only`, `--memory`, 출력용 마운트 하나만 있고 `--privileged`·`-v /` 가 없음), `test_capture_failure_returns_false_and_publish_still_succeeds`(게시 서비스 시험).
- [ ] **Step 2: 실패 확인** → FAIL.
- [ ] **Step 3: 구현** — 게시 서비스가 성공한 뒤 백그라운드 작업으로 캡처(요청을 막지 않는다), 결과 경로를 `screenshot_path` 에 저장. 컨테이너는 `deploy/screenshot/capture.js` 로 URL 하나만 받아 1280×720 한 장.
- [ ] **Step 4: 통과 확인** — PASS. 실제 컨테이너 시험은 Task 6 에서.
- [ ] **Step 5: 커밋.**

### Task 3: 직접 올리기와 이미지 읽기

**Files:** Modify `features/gallery/{router,services,scheme}.py`, `features/gallery/screenshot.py`, `docs/api-spec.md`; Test `tests/test_gallery_publish_screenshot.py`

**Interfaces:**
- Produces: `screenshot_validate_upload(data: bytes) -> bytes` (허용 종류·크기 검사 후 다시 인코딩한 WebP, 아니면 `ValueError`); `PUT /api/gallery/{g_l_id}/screenshot`(주인만, 본문은 이미지 바이트, 1MB 상한) ; `GET /api/gallery/{g_l_id}/screenshot` (게시된 항목이고 숨김이 아니면 이미지, 없으면 404); `Gallery_Card.screenshot_url: str | None`.

- [ ] **Step 1: 시험 작성** — `test_upload_rejects_non_image_with_image_extension`, `test_upload_rejects_over_1mb`, `test_upload_strips_metadata`(EXIF 가 있는 JPEG → 결과에 없음), `test_upload_requires_owner`, `test_get_hidden_listing_404`, `test_card_has_screenshot_url_only_when_present`.
- [ ] **Step 2: 실패 확인** → FAIL.
- [ ] **Step 3: 구현** — 이미지 다시 인코딩에는 이미 의존성에 있는 라이브러리를 쓰고, 없으면 Pillow 를 추가한다 (추가 시 `requirements.txt`).
- [ ] **Step 4: 통과 확인** — PASS.
- [ ] **Step 5: 커밋.**

### Task 4: 웹 화면

**Files:** Modify `features/gallery/ui/*`(게시 폼, 카드, 상세), `docs/ui-spec.md`; Test `tests/web/` 의 갤러리 로직

**Interfaces:**
- Consumes: Task 1 `GET /api/gallery/prefill/{d_id}`, Task 3 `screenshot_url`, `PUT .../screenshot`.
- Produces: 게시 폼이 열리면 제목·설명이 초안으로 채워지고(고칠 수 있음), 카드·상세에 화면 이미지와 배포 링크가 함께 보인다. 이미지가 없으면 자리 대신 "화면 없음" 글자. 게시 뒤 [화면 직접 올리기].

- [ ] **Step 1: 시험** — 초안을 폼 값으로 바꾸는 순수 함수(`prefillToForm`)의 빈 값·긴 값 시험.
- [ ] **Step 2~4:** 구현 후 `npm run test:web`, `npm run build`, 브라우저 확인(320·1280px, 밝게·어둡게, 이미지 있음·없음).
- [ ] **Step 5: 커밋.**

### Task 5: 앱 화면

**Files:** Modify 앱 갤러리 화면·게시 폼, `app/README.md`; Test `app/src/__tests__`

**Interfaces:** 웹과 같다. 앱의 [화면 직접 올리기]는 이미지 선택기(`expo-image-picker`)가 필요하므로, 의존성 추가는 EAS 빌드가 다시 필요한 변경임을 문서에 적는다. 첫 단계는 자동 캡처·초안·표시만 하고 앱의 직접 올리기는 뺀다.

- [ ] **Step 1~4:** 초안 채움, 이미지 표시, 링크 표시 시험 → 구현 → `cd app && npx jest ...`, `npx expo export --platform web`.
- [ ] **Step 5: 커밋.**

### Task 6: 서버 적용 (소유자 확인 필요)

- [ ] `docs/deploy-ops.md` 에 캡처 이미지 받기(약 1~2GB 디스크)와 메모리 영향 기록. 서버 스택에서 IMDS 홉 제한을 1 로 낮춰도 서버 프로세스가 역할을 얻는지 확인한다 (컨테이너가 메타데이터에 닿지 않게).
- [ ] 소유자 확인 뒤: 서버에서 이미지 `docker pull`, 실제 배포 주소 하나로 캡처, 갤러리에 올려 웹에서 확인.
- [ ] 기록: `docs/milestones.md` M11, `HISTORY.md`, `docs/worklog`, 서버 반영.

## Self-Review

- 요청 두 가지: 리드미 초안(Task 1, 웹·앱 4·5), 화면+링크(Task 2·3, 웹·앱 4·5). 결정(규칙 요약, 자동 캡처 + 직접 올리기)을 반영했다.
- 이름 일치: `readme_prefill`, `Prefill_Draft`, `screenshot_target_ok`, `screenshot_capture`, `screenshot_validate_upload`, `screenshot_url` 이 Task 간 같다.
- 가장 큰 불확실성: 서버 컨테이너에서 실제로 캡처가 도는지(Task 6)와 앱의 직접 올리기(빌드 필요). 둘 다 마지막에 확인한다.
