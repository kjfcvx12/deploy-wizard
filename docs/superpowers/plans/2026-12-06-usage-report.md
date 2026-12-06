# 사용량·비용 요약 메일 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 켜 둔 유저에게 매월 1일, 지난달의 배포별 가동 시간·사양·**추정** 요금·합계를 그 유저의 메일(과 앱 안 알림)로 보낸다.

**Architecture:** 가동 구간(`deploy_run_periods`)을 `features/deploys`가 자기 표로 기록한다 (`Deploy_Crud.crud_deploy_update`가 `running_since`·사양 변화를 보고 열고 닫는다 — 모든 쓰기가 이 길을 지난다). 새 `features/usage_reports`가 구간을 `Deploy_Service`로 읽어 월 요약을 만들고, 발송은 `Notification_Service`의 새 공개 함수 하나로만 한다 (알림 종류 `usage_report`, 기본 꺼짐). 시간당 한 번 도는 루프가 아직 안 보낸 지난달 요약을 보낸다.

**Tech Stack:** FastAPI·SQLAlchemy 2.0 async(SQLite)·pytest(+pytest-asyncio)·React(web, `node --test`)·Expo(app, jest).

**Spec:** `docs/superpowers/specs/2026-12-06-usage-report-design.md` (소유자 승인 2026-12-06). 읽을 문서: `docs/conventions.md`(코드 전에 필수), `docs/architecture.md`(운영 감시), `docs/api-spec.md`(Notifications).

## Global Constraints

- 소유자 결정: 비용은 **추정**(실제 청구액 아님, 메일에 "추정이며 실제 청구액과 다를 수 있음"). 주기 **매월 1일 지난달**. 기본 **꺼짐**(유저가 알림 설정에서 켠다).
- 코드 스타일(`docs/conventions.md`): 클래스 `Pascal_Snake`, 함수 `<계층>_<도메인>_<동작>`, Service·Crud는 `@staticmethod` 클래스, CRUD는 `flush`까지, commit/rollback은 Service, 함수 위 한 줄 한국어 주석(docstring 없음), 사용자 문구·주석 한국어, `=` 간격은 기존 파일을 따른다.
- 의존 방향: `features/*`끼리는 **services로만**. `usage_reports`는 `Deploy_Service`·`Pricing_Service`·`Notification_Service` 세 가지 services만 부른다(받는 메일 주소는 Notification 쪽이 찾는다). 다른 기능의 crud·models를 import하지 않는다.
- 하드 룰: 메일·알림에 나가는 문자열은 `mask_text`/`dispatch_scrub`를 거친다. 메일 주소는 로그·알림 줄에 남기지 않는다. 자동 조치 없음(알림만).
- 시간은 기존처럼 **tz 없는 UTC**(`datetime.now(timezone.utc).replace(tzinfo=None)`). 월 경계도 UTC, 메일에 "(UTC 기준)"을 적는다 — 구현자 판단.
- 새 표는 `create_all`이 만든다(`ENSURE_COLUMNS` 불필요). 새 모델은 `main.py`와 `tests/conftest.py`가 import해야 한다면 기존 `features.deploys.models` 안에 두므로 추가 import 없음.
- API 변경 → `docs/api-spec.md` 같은 변경에서. 새 알림 종류 값은 서버·웹·앱이 같은 문자열 `usage_report`.
- 시험은 실제 SMTP·AWS를 부르지 않는다(가짜 mailer·가짜 단가표). `pytest`는 한 번에 하나만 돌린다(이 PC 메모리). 서버 프로세스는 이름이 아닌 PID로만 다룬다.

## Review Focus

- **다른 유저의 데이터가 섞여 가는 것** — A의 요약에 B의 배포·시간이 들어가면 안 된다. (Task 3 `test_usage_report_users_isolated`)
- **같은 달 요약이 두 번 가는 것** — 루프가 한 시간마다 돌아도 달마다 유저당 한 번. 메일 설정이 없어 메일이 안 간 달도 앱 안 알림은 한 번만. (Task 3 `test_usage_report_send_due_once_per_month`, Task 2 `test_notification_exists_filters_by_user`)
- **켜지 않은 유저에게 가는 것** — 기본 목록·옛 설정(7종)에는 `usage_report`가 없어야 한다. (Task 2 `test_default_kinds_exclude_usage_report`, `test_legacy_seven_kinds_stay_off`)
- **월 경계를 걸친 구간** — 지난달 말에 시작해 이번 달에 끝난 구간, 아직 열린 구간은 지난달 몫만 센다. (Task 3 `test_usage_report_clips_to_month`)
- **단가표를 못 불러온 경우·사양이 이상한 줄** — 요약은 시간만 적고 금액은 "계산할 수 없음"으로 간다. 예외로 루프가 죽으면 안 된다. (Task 3 `test_usage_report_without_price_table`, `test_usage_report_loop_survives_error`)
- **가동이 하나도 없는 달** — 메일·알림을 보내지 않는다. (Task 3 `test_usage_report_skips_empty_month`)

---

### Task 1: 가동 구간 기록 (`features/deploys`)

**Files:**
- Modify: `features/deploys/models.py` (모델 `Deploy_Run_Period` 추가)
- Modify: `features/deploys/crud.py` (`crud_deploy_update` 훅, 구간 crud 4개, `crud_deploy_delete_forgettable` 모델 목록)
- Modify: `features/deploys/services.py` (`services_deploy_run_periods_usage`, `services_deploy_run_periods_backfill`)
- Modify: `main.py` (lifespan에서 backfill 한 번)
- Test: `tests/test_deploy_run_periods.py`

**Interfaces:**
- Produces:
  - 모델 `Deploy_Run_Period`(표 `deploy_run_periods`): `r_p_id` PK, `d_id` FK(`deploys.d_id`, ondelete CASCADE, index), `u_id` int|None(index, 배포 주인 복사본), `started_at` TIMESTAMP, `ended_at` TIMESTAMP|None, `cpu` str(10)|None, `memory` str(10)|None.
  - `Deploy_Crud.crud_deploy_run_period_open(db, deploy:Deploy, at:datetime) -> Deploy_Run_Period`
  - `Deploy_Crud.crud_deploy_run_period_close(db, d_id:int, at:datetime) -> int` (열린 구간을 닫고 닫은 수)
  - `Deploy_Crud.crud_deploy_run_period_overlapping(db, start:datetime, end:datetime) -> list[Deploy_Run_Period]` (`started_at < end` 이고 (`ended_at` is NULL 또는 `ended_at > start`))
  - `Deploy_Crud.crud_deploy_run_period_open_d_ids(db) -> set[int]`
  - `Deploy_Service.services_deploy_run_periods_usage(db, start:datetime, end:datetime) -> list[Deploy_Run_Usage]` — `Deploy_Run_Usage`는 `features/deploys/scheme.py`의 Pydantic: `d_id:int, u_id:int|None, service_name:str, cpu:str|None, memory:str|None, seconds:float` (구간을 [start,end)로 잘라 `(d_id, cpu, memory)`별로 합산, 열린 구간은 `end`까지. `service_name`은 `deploy.service_name` 또는 `repo_url` 끝 두 마디 또는 `배포 #<d_id>` — 이름 로직은 `features/deploys`가 자체로 둔다).
  - `Deploy_Service.services_deploy_run_periods_backfill(db) -> int` (`running_since`가 있는데 열린 구간이 없는 배포마다 `started_at=running_since`로 열고 커밋, 만든 수)

- [ ] **Step 1: Write the failing tests** — `tests/test_deploy_run_periods.py`. 기존 `tests/recovery_helpers.py`의 `db`, `make_deploy` 픽스처 규칙을 따른다(다른 시험 파일 머리 참고). 이름과 단언:
  - `test_run_period_opens_when_running_since_is_set`: `crud_deploy_update(db, d_id, {"running_since": t0})` 후 열린 구간 1개, `started_at == t0`, `u_id == deploy.u_id`, `cpu/memory`가 배포 값과 같다.
  - `test_run_period_closes_when_running_since_cleared`: `{"running_since": None}` 후 `ended_at`이 비어 있지 않고 열린 구간 0개.
  - `test_run_period_not_reopened_while_running`: `running_since`가 이미 있는 배포에 다른 필드만 갱신해도 구간 수 불변.
  - `test_run_period_splits_when_spec_changes`: 열린 구간이 있는 배포에 `{"cpu": "512", "memory": "1024"}` → 이전 구간은 닫히고 새 구간(`cpu="512"`)이 열린다.
  - `test_run_period_usage_clips_and_groups`: 구간 `[3/31 20:00, 4/1 02:00]`, `[4/10, 열림]`을 만들고 `services_deploy_run_periods_usage(db, 4/1, 5/1)`이 첫 구간 2시간(4/1 0:00~02:00)과 둘째 구간 504시간(4/10~5/1)을 같은 사양이면 한 줄로 합쳐 506시간(`seconds == 506*3600`)으로, 사양이 다르면 줄을 나눠 돌려주고 `service_name`이 채워져 있다.
  - `test_run_period_backfill_creates_missing_open_period`: `running_since`만 있고 구간 없는 배포 → backfill 1, 다시 부르면 0.
  - `test_run_period_removed_with_forgettable_deploys`: `crud_deploy_delete_forgettable`로 배포를 지우면 그 구간 줄도 없다.

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_deploy_run_periods.py -v` → 모두 FAIL(모델/함수 없음).

- [ ] **Step 3: Implement** — 위 Interfaces대로. `crud_deploy_update`는 `setattr` 전에 `old_running=db_deploy.running_since`, `old_spec=(cpu, memory)`를 기억하고 flush 뒤에 판정한다: (`old_running is None` and 새 값 not None) → 열기(시각 = 새 `running_since`); (`old_running` not None and 새 값 None) → 닫기(시각 = 지금 UTC); 그 외 `running_since`가 남아 있는데 `cpu`/`memory`가 바뀌었고 열린 구간이 있으면 닫고 새로 열기. 열기 때 `cpu/memory/u_id`는 갱신된 `db_deploy`에서 복사. `crud_deploy_delete_forgettable`의 `(Deploy_Log, Deploy_Issue, Deploy_Release)`에 `Deploy_Run_Period` 추가. `main.py` lifespan에서 `pipeline_recover()` 다음에 backfill(실패해도 서버 시작은 막지 않고 `mask_text`한 경고만 남김).

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_deploy_run_periods.py -v` → PASS. 이어서 `pytest tests/test_deploys_api.py tests/test_pipeline.py tests/test_deploys_plan.py -q` → 기존 시험이 그대로 통과.

- [ ] **Step 5: Commit** — `git add features/deploys main.py tests/test_deploy_run_periods.py` / `git commit -m "feat(deploys): 가동 구간 기록 (월 사용량 요약의 바탕)"`

---

### Task 2: 알림 종류 `usage_report` (기본 꺼짐)와 발송 함수

**Files:**
- Modify: `features/notifications/models.py` (`NOTIFICATION_KINDS`에 `'usage_report'` 추가, `NOTIFICATION_DEFAULT_KINDS` 신설, 컬럼 기본값·주석)
- Modify: `features/notifications/services.py` (`kinds` 기본값, `kinds_migrate`, `fan_out`에 `subject`, 새 `services_notification_send_report`)
- Modify: `features/notifications/crud.py` (`crud_notification_exists`에 `u_id`)
- Modify: `features/notifications/scheme.py` (검증 주석 "일곱 가지"→"정해진 종류")
- Modify: `docs/api-spec.md` (Notifications의 kinds 목록·기본값 설명)
- Test: `tests/test_notification_usage_kind.py` (신규), `tests/test_notification_api.py:146`, `tests/test_notification_migration.py` (기존 단언 갱신)

**Interfaces:**
- Produces:
  - `NOTIFICATION_KINDS`(유효한 8종, 끝에 `usage_report`), `NOTIFICATION_DEFAULT_KINDS`(기존 7종, `usage_report` 제외)
  - `Notification_Crud.crud_notification_exists(db, kind, channel, i_id=None, d_id=None, title=None, u_id:int|None=None) -> bool` — `u_id`가 None이 아니면 `Notification.u_id == u_id` 조건 추가
  - `Notification_Service.services_notification_fan_out(..., u_id=None, subject:str|None=None)` — `subject`가 있으면 메일 제목에 그대로(마스킹) 쓰고 없으면 지금 규칙. `already()`가 `u_id=u_id`를 넘긴다.
  - `Notification_Service.services_notification_send_report(db:AsyncSession, u_id:int|None, kind:str, title:str, body:str, push_line:str, path:str, mailer=None, pusher=None) -> None` — `dispatch_scrub`한 `Composed`를 만들어 `fan_out(db, kind, composed, service="", d_id=0이 아닌 None, i_id=None, dedupe=True, u_id=u_id, subject=f"[배포 마법사] {title}")`. `d_id`는 None으로 넘기므로 `fan_out`의 `d_id` 타입을 `int|None`으로 바꾼다. 마지막 인자는 완성된 링크가 아니라 경로 문자열(`"deploys"`)이고 안에서 `compose_link(path)`를 쓴다.

- [ ] **Step 1: Write the failing tests**
  - `test_default_kinds_exclude_usage_report`: 새 설정의 `services_notification_kinds`가 `NOTIFICATION_DEFAULT_KINDS`(7종)와 같고 `usage_report` 없음; `GET /api/notifications/settings`의 `kinds`가 7종(`tests/test_notification_api.py:146`의 기대값은 이미 7종 — 그대로 통과해야 함).
  - `test_legacy_seven_kinds_stay_off`: `kinds_version=2`에 7종이 저장된 설정은 읽어도 `usage_report`가 더해지지 않는다. `kinds_version=None`+옛 6종 설정은 `plan_exceeded`만 더해진다(기존 `test_notification_migration.py` 단언이 통과).
  - `test_patch_accepts_usage_report_kind`: `PATCH /api/notifications/settings {"kinds": [..., "usage_report"]}` → 200 이고 응답 `kinds`에 포함; `"usage_report2"`는 422.
  - `test_notification_exists_filters_by_user`: 같은 제목·kind·channel의 알림이 u_id=1에만 있을 때 `crud_notification_exists(..., u_id=2)`는 False, `u_id=1`은 True.
  - `test_send_report_goes_only_to_enabled_user_and_once` (가짜 mailer, `mail_on` 대신 `monkeypatch`로 `settings.mail_host="smtp.test"`와 가짜 `Auth_Service.services_auth_user_email`가 `"u1@test"`를 돌려주게): u_id=1이 `usage_report`를 켜면 `inapp` 1줄 + mailer 호출 1번(제목 `[배포 마법사] <title>`, 수신자는 u1), 같은 인자로 한 번 더 불러도 줄·호출이 늘지 않는다; 켜지 않은 u_id=2는 아무 줄도 없다.
  - `test_send_report_scrubs_secrets`: `body`에 `AKIAABCDEFGHIJKLMNOP`를 넣으면 저장된 알림 본문에 없다.

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_notification_usage_kind.py -v` → FAIL.

- [ ] **Step 3: Implement** — `models.py`: 컬럼 `kinds` 기본값 lambda를 `NOTIFICATION_DEFAULT_KINDS`로, `kind` 컬럼 주석에 `usage_report` 추가. `services.py`: `services_notification_kinds`의 "읽을 수 없으면 전부"는 `NOTIFICATION_DEFAULT_KINDS` 반환(그리고 검증 필터 `kind in NOTIFICATION_KINDS`는 유지), `kinds_migrate`의 `legacy_default`는 `NOTIFICATION_DEFAULT_KINDS`에서 `plan_exceeded`를 뺀 집합. `NOTIFICATION_KINDS_VERSION`은 올리지 않는다(기존 유저 목록에 자동으로 더하지 않기 위해). 새 함수와 `subject`·`u_id` 변경은 위 Interfaces대로. `api-spec.md`에 종류 8종과 "`usage_report`는 기본 꺼짐" 명시.

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_notification_usage_kind.py tests/test_notification_api.py tests/test_notification_migration.py tests/test_notifications.py tests/test_notification_owner.py -q` → PASS.

- [ ] **Step 5: Commit** — `git add features/notifications docs/api-spec.md tests/test_notification_usage_kind.py` / `git commit -m "feat(notifications): 월 사용량 요약 종류 usage_report (기본 꺼짐)"`

---

### Task 3: 월 요약 만들기·보내기 (`features/usage_reports`)

**Files:**
- Create: `features/usage_reports/__init__.py`, `features/usage_reports/scheme.py`, `features/usage_reports/services.py`
- Modify: `shared/settings.py` (`usage_report_enabled:bool=Field(True, alias="USAGE_REPORT_ENABLED")`, `usage_report_interval_seconds:int=Field(3600, alias="USAGE_REPORT_INTERVAL_SECONDS")`)
- Modify: `main.py` (루프 시작·종료 취소)
- Test: `tests/test_usage_report.py`

**Interfaces:**
- Consumes: Task 1 `Deploy_Service.services_deploy_run_periods_usage(db, start, end) -> list[Deploy_Run_Usage]`; Task 2 `Notification_Service.services_notification_send_report(...)`; `Pricing_Service.services_pricing_table() -> Price_Table | None`, `Pricing_Service.services_pricing_estimate(table, cpu, memory) -> Cost_Estimate`(`.hourly_usd`, `ValueError` 가능).
- Produces (`features/usage_reports/scheme.py`): `Usage_Line(service_name:str, cpu:str|None, memory:str|None, hours:float, usd:float|None)`, `Usage_Report(u_id:int|None, month_label:str, lines:list[Usage_Line], total_hours:float, total_usd:float|None, price_basis:str|None)`.
- Produces (`Usage_Report_Service`, 전부 `@staticmethod`):
  - `services_usage_report_previous_month(now:datetime) -> tuple[datetime, datetime, str]` — (지난달 1일 0시, 이번 달 1일 0시, `"2026년 11월"`)
  - `services_usage_report_build(db, u_id:int|None, start, end, label, table) -> Usage_Report | None` — 그 유저의 줄만(`u_id` 같은 것), 합칠 시간이 0이면 None. `table`이 None이거나 사양 오류면 그 줄 `usd=None`, 합계 `total_usd`는 모든 줄이 금액이 있을 때만.
  - `services_usage_report_compose(report:Usage_Report) -> tuple[str, str, str]` — (title `"<라벨> 사용량 요약"`, body, push_line). 본문: 줄마다 `서비스 · 사양 · N시간 · 약 $X`, 합계, "추정이며 실제 청구액과 다를 수 있습니다 (온디맨드 가격 목록 기준, 트래픽·ALB LCU·전송·로그 요금 제외, UTC 기준)", "받고 싶지 않으면 알림 설정에서 '월 사용량 요약'을 끄세요". `mask_text` 적용.
  - `services_usage_report_send_due(now:datetime|None=None, mailer=None, pusher=None) -> int` — 지난달에 구간이 있는 유저(`u_id`가 None이면 `settings.auth_enabled`가 꺼져 있을 때만)마다 빌드→`Notification_Service.services_notification_send_report(db, u_id, 'usage_report', title, body, push_line, "deploys")`; 보낸(빌드된) 유저 수 반환. 한 유저가 실패해도 다음 유저로 계속(마스킹한 경고 로그). `path`는 `"deploys"`(배포 목록; 기존 링크는 `deploys/<d_id>`, `incidents/<i_id>` 모양).
  - `services_usage_report_loop() -> None` (무한 루프, `usage_report_interval_seconds`마다 `send_due`, 예외는 삼키고 마스킹한 경고만, `CancelledError`는 올림), `services_usage_report_loop_start() -> asyncio.Task | None` (`usage_report_enabled`가 꺼져 있으면 None)

- [ ] **Step 1: Write the failing tests** — `tests/test_usage_report.py` (가짜 `Fake_Mailer`는 `tests/test_notifications.py`의 것과 같은 모양을 파일 안에 복사; 단가표는 `tests/test_pricing.py`의 `make_table` 모양을 복사):
  - `test_usage_report_previous_month`: `now=2026-12-01 03:00` → (`2026-11-01`, `2026-12-01`, `"2026년 11월"`); `now=2027-01-15` → 라벨 `"2026년 12월"`.
  - `test_usage_report_clips_to_month`: 구간 `[10/31 20:00, 11/01 04:00]`·`[11/30 20:00, 열림]`이 11월에 각각 `4h`·`4h`(11/30 20:00~12/1 0:00)로 센다 → 합 8.0시간.
  - `test_usage_report_users_isolated`: 유저 1·2의 배포 구간이 있을 때 `build(db, 1, ...)`의 줄에 유저 2의 서비스 이름이 없고 합계도 1의 것만.
  - `test_usage_report_skips_empty_month`: 구간이 없는 유저·`total_hours==0` → `build`가 None, `send_due`는 0을 돌려주고 알림 줄이 없다.
  - `test_usage_report_without_price_table`: `table=None`이면 `lines[*].usd is None`, `total_usd is None`, 본문에 "금액을 계산할 수 없습니다"가 들어간다; 사양이 `("999","999")`인 줄은 그 줄만 금액 없음.
  - `test_usage_report_amount_matches_estimate`: 사양 256/512 10시간 → `usd == round(10 * Pricing_Service.services_pricing_estimate(make_table(), "256", "512").hourly_usd, 2)`.
  - `test_usage_report_send_due_once_per_month`: 유저 1이 `usage_report`를 켠 설정, 구간 있음 → `send_due(now)` 2번 호출해도 `inapp` 알림 1줄·mailer 1회; 켜지 않은 유저 3은 0줄.
  - `test_usage_report_auth_off_owner_less`: `settings.auth_enabled=False`일 때 `u_id=None` 구간의 요약이 `u_id=None` 설정(id=1)이 켜져 있으면 `MAIL_TO`로 간다; `auth_enabled=True`이면 `u_id=None` 구간은 건너뛴다.
  - `test_usage_report_loop_survives_error`: `send_due`가 예외를 던지도록 `monkeypatch`하고 `usage_report_interval_seconds`를 0.01로 두면 루프 태스크가 두 번째 틱에도 살아 있고 취소하면 `CancelledError`로 끝난다.
  - `test_usage_report_loop_start_disabled`: `usage_report_enabled=False`면 `services_usage_report_loop_start()`는 None.

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_usage_report.py -v` → FAIL.

- [ ] **Step 3: Implement** — 위 Interfaces대로. 단가표는 `send_due` 안에서 한 번만 `services_pricing_table()`로 읽어 모든 유저에 재사용(None 허용). 시간은 `seconds/3600`을 소수 첫째 자리로 반올림해 보여 주고 금액은 반올림 전 합으로 `hourly_usd * hours`를 계산한 뒤 소수 둘째 자리. `main.py`: 기존 `poll_task`·`health_task`와 같은 방식으로 `report_task=Usage_Report_Service.services_usage_report_loop_start()`를 만들고 `background_tasks`에 `None` 아닌 것만 넣는다.

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_usage_report.py -v` → PASS, 이어서 `pytest tests/test_deploy_run_periods.py tests/test_notification_usage_kind.py -q`.

- [ ] **Step 5: Commit** — `git add features/usage_reports shared/settings.py main.py tests/test_usage_report.py` / `git commit -m "feat(usage_reports): 매월 지난달 사용량·추정 비용 요약 발송"`

---

### Task 4: 웹·앱 알림 설정에 새 종류 보이기

**Files:**
- Modify: `features/notifications/ui/constants.js` (종류 목록·이름·아이콘·배지·`KIND_HINT`)
- Modify: `app/src/ops/constants.js`, `app/src/ops/notificationSettings.js`, `app/src/components/ops/NotificationItem.js` (종류별 문구·색·이동 경로)
- Test: `tests/web/notificationLogic.test.js`, `app/src/__tests__/opsLogic.test.js`, `app/src/__tests__/NotificationSettings.test.js`, `app/src/__tests__/Notifications.test.js`

**Interfaces:**
- Consumes: 서버 알림 종류 문자열 `usage_report`(Task 2).
- Produces: 웹 `NOTIFICATION_KINDS`에 `'usage_report'`를 **끝에** 추가(서버 순서와 같게), `NOTIFICATION_KIND_LABEL.usage_report='월 사용량 요약'`, 아이콘·배지는 기존 값 하나(구현자 선택, `deploy_failed`와 다르게), `KIND_HINT.usage_report='매월 1일, 지난달에 켜 둔 시간과 추정 요금을 메일과 알림으로 보냅니다 (추정이며 실제 청구액과 다를 수 있습니다)'`. 앱도 같은 값(`notificationKind` 목록, 힌트, 알림 항목 색 `accent`). `usage_report` 알림은 `d_id`가 없으므로 눌렀을 때 배포 목록으로 간다.

- [ ] **Step 1: Write the failing tests**
  - web: `SERVER_KINDS`에 `usage_report`를 더한 8종 목록을 정확히 단언하는 시험(기존 7종 시험을 8종으로 갱신)과, `NOTIFICATION_KIND_LABEL.usage_report === '월 사용량 요약'`, `KIND_HINT.usage_report.includes('추정')`; `kindsAfterToggle(7종기본, 'usage_report')`가 8종이 되고 다시 누르면 7종으로 돌아온다.
  - app: `opsLogic.test.js`의 `notificationKind` 기대 목록에 `usage_report` 추가; `NotificationSettings.test.js`에 `usage_report` 항목이 힌트와 함께 보이고 켜면 PATCH 본문 `kinds`에 포함된다; `Notifications.test.js`의 이동 경로 표(`['plan_exceeded', '/deploys/3']` 줄 근처)에 `d_id` 없는 `usage_report`가 배포 목록 경로로 가는 줄 추가.

- [ ] **Step 2: Run to verify fail** — `npm run test:web` (한 번에 하나만), `cd app && npx jest src/__tests__/opsLogic.test.js src/__tests__/NotificationSettings.test.js src/__tests__/Notifications.test.js` → 새 단언 FAIL.

- [ ] **Step 3: Implement** — 위 Interfaces대로. 색은 CSS 변수/테마 토큰만, 새 색 하드코딩 금지. 글이 잘리지 않아야 한다(`docs/conventions.md` 화면 규칙). 앱은 `Text` 래퍼만 쓴다.

- [ ] **Step 4: Run to verify pass** — `npm run test:web`, `npm run build`, `cd app && npx jest` → 전부 PASS. (서버 다섯 알림 화면은 건드리지 않는다.)

- [ ] **Step 5: Commit** — `git add features/notifications/ui app tests/web` / `git commit -m "feat(ui): 알림 설정에 월 사용량 요약 종류 추가 (웹·앱)"`

---

### Task 5: 문서와 전체 확인

**Files:**
- Modify: `docs/architecture.md` ("운영 감시와 자동 복구" 근처에 "월 사용량 요약" 짧은 절), `docs/ui-spec.md` (알림 설정에 새 종류 한 줄), `docs/milestones.md` (사용량 요약 절: 확인한 것·안 한 것), `HISTORY.md` 한 줄, `docs/worklog/2026-12-06.md`(영문 간략) , `.env.example`(있다면 `USAGE_REPORT_*`)

- [ ] **Step 1: 문서 갱신** — 위 파일에 변경을 적는다. `milestones.md`에는 정직하게: 확인한 것 = `pytest`(가짜 SMTP·가짜 단가표)·`npm run test:web`·`npm run build`·앱 `jest`; **하지 않은 것 = 실제 SMTP 발송(소유자가 `MAIL_HOST`·`MAIL_FROM`·`MAIL_USER`·`MAIL_PASSWORD`를 준비해야 함), 실제 달 경계를 지난 루프 동작, 앱 실기기 화면**.
- [ ] **Step 2: 전체 확인(한 번에 하나)** — `pytest -q` → 모두 통과(기존 1456개 이상, 실패 0), `npm run test:web`, `npm run build`, `cd app && npx jest`. 결과를 그대로 보고한다.
- [ ] **Step 3: Commit** — `git add docs HISTORY.md` / `git commit -m "docs: 월 사용량 요약 (구조·확인한 것과 안 한 것)"`. 병합은 `test`에 로컬로(푸시 없음). Notion 작업 기록은 병합 뒤 컨트롤러가 올린다.
