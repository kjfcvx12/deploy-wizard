# Recovery vs Express RollbackAlarm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make automatic rollback/restart actually work on Express Mode by (1) waiting for the deployment our update created, (2) pausing our own health checks and waiting for the Express `RollbackAlarm` to clear before sending the update, and (3) reporting the true reason when AWS cancels the recovery deployment.

**Architecture:** `features/express/services.py` gains a `since` cut-off for `services_express_wait` and a read-only alarm-state reader. `features/health/services.py` gains an in-memory pause set the monitor skips. `features/incidents/recovery.py` wires them: pause -> wait alarm clear (or halt) -> update -> wait(since) -> resume -> verify. Template v5 adds the two read-only permissions the alarm reader needs in linked accounts.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async, boto3 (ECS, CloudWatch), pytest (no AWS).

**Spec:** owner decision 2026-12-06 ("감시 잠시 멈추고 되돌리기") + evidence in `docs/worklog/2026-12-06.md` section "M9". Read both.

## Global Constraints

- Code comments, user-facing strings: Korean. Identifiers English. One-line Korean comment above each function, no docstrings. Keep existing `=` spacing (no spaces around `=` in assignments in these files); never bulk-format.
- Hard rule 1: AWS calls take an injected `session` (`session.client(...)`), never a global client.
- Hard rule 2: only calls whose signatures are verified. New calls in this plan (botocore 1.43.x model, verified 2026-12-06 by the controller): `ecs.describe_services(cluster=str, services=[str])` -> `services[0].deploymentConfiguration.alarms.alarmNames: list[str]`; `cloudwatch.describe_alarms(AlarmNames=[str])` -> `MetricAlarms[].StateValue in {"OK","ALARM","INSUFFICIENT_DATA"}` (metric-math alarms are in `MetricAlarms`). `describe_service_deployments` items carry `createdAt` (aware datetime). Record each in `docs/aws-notes.md` in the same task.
- Hard rule 3: the only automatic AWS write stays `update_express_gateway_service`. Reading alarms/services is read-only. Never change the alarm or deployment configuration.
- Express service ARN form: `arn:aws:ecs:<region>:<acct>:service/<cluster>/<name>`; the cluster is the path segment after `service/` (same parsing as `services_express_list_managed`).
- New settings in `shared/settings.py`: `recovery_alarm_wait_seconds:int=Field(600, alias="RECOVERY_ALARM_WAIT_SECONDS")`, `recovery_alarm_poll_seconds:int=Field(30, alias="RECOVERY_ALARM_POLL_SECONDS")`.
- Exact Korean copy (constants in `features/incidents/recovery.py`):
  - `ALARM_BLOCKED_DETAIL="Express Mode 배포 경보(오류율)가 꺼지지 않아 복구 배포를 보내지 않았습니다. 사용자 요청이 계속 오류를 받고 있을 수 있습니다. 고친 버전을 배포하거나 AWS 콘솔에서 서비스를 직접 확인하세요"`
  - `ALARM_ROLLED_BACK_DETAIL="AWS 가 Express Mode 배포 경보 때문에 이번 복구 배포를 취소했습니다. 서비스는 복구 전 이미지 그대로입니다"`
- Tests run with `pytest` only (no AWS/LLM/Docker). Never point scripts at `data/wizard.db`.

## Review Focus

1. Linked account still on template v4 (no `cloudwatch:DescribeAlarms`) -> alarm reader returns `None` and recovery proceeds exactly as before (no new block). Test in Task 2 + Task 4.
2. Any exception between pause and resume (update raises, wait raises, alarm wait halts) -> the deploy is no longer paused afterwards. Test in Task 4.
3. `list_service_deployments` returns the previous deployment, nothing, or raises right after the update -> wait keeps polling (does not return SUCCESSFUL of the old deployment). Test in Task 1.
4. Several alarm names, one in `ALARM` -> treated as `ALARM`; `INSUFFICIENT_DATA` -> treated as clear. Test in Task 2.
5. AWS cancels our recovery deployment (`ROLLBACK_SUCCESSFUL`) -> detail is `ALARM_ROLLED_BACK_DETAIL`, the action is NOT marked "unrecorded" (AWS kept the old image, the DB is right). Test in Task 4.

---

### Task 1: Express wait waits for the deployment it caused

**Files:**
- Modify: `features/express/scheme.py` (`Express_Status`), `features/express/services.py:123-202` (`services_express_describe`, `services_express_wait`), `features/deploys/pipeline.py:360-380`
- Test: `tests/test_express_wait.py` (new)

**Interfaces:**
- Produces: `Express_Status.deployment_created_at: datetime | None = None`; `Express_Service.services_express_describe(session, service_arn) -> Express_Status` fills it from `describe_service_deployments[0]["createdAt"]`; `Express_Service.services_express_wait(session, service_arn, on_progress=None, since:datetime|None=None) -> Express_Status` — when `since` is given, a deployment with `deployment_created_at is None or < since` counts as "not started yet" (neither done nor failed; keep polling, progress message may say `배포 시작 대기`).
- Pipeline: take `since=datetime.now(timezone.utc)` immediately before `services_express_update` (existing service branch) and pass it to `services_express_wait`; for the create branch pass the time taken before `services_express_create`.

- [ ] **Step 1: Write failing tests** in `tests/test_express_wait.py` with a fake session whose `client("ecs")` returns an object with `describe_express_gateway_service`, `list_service_deployments`, `describe_service_deployments` driven by a list of scripted responses; monkeypatch `settings.deploy_poll_seconds=0` and `time.sleep` to no-op.
  - `test_wait_ignores_previous_deployment_before_since`: polls return [old SUCCESSFUL createdAt=since-60s, old again, new IN_PROGRESS createdAt=since+3s, new SUCCESSFUL] -> returns status with `deployment_created_at == since+3s` after 4 describes.
  - `test_wait_without_since_keeps_old_behaviour`: first poll SUCCESSFUL old -> returns immediately.
  - `test_wait_new_deployment_rolled_back_raises`: new deployment `ROLLBACK_SUCCESSFUL`, reason `Service deployment rolled back because of one or more active alarms.` -> `Express_Error` whose message contains `ROLLBACK_SUCCESSFUL` and the reason.
  - `test_wait_no_deployment_listed_keeps_polling`: `list_service_deployments` returns `[]` twice then new SUCCESSFUL -> returns (no early return).
- [ ] **Step 2: Run** `pytest tests/test_express_wait.py -v` — expected FAIL (`since` unknown / old deployment accepted).
- [ ] **Step 3: Implement** the field, describe fill, `since` rule, and the two pipeline call sites. Compare aware datetimes (boto gives aware; `since` is aware UTC).
- [ ] **Step 4: Run** `pytest tests/test_express_wait.py tests/test_pipeline.py -v` — expected PASS.
- [ ] **Step 5: Commit** `fix(express): 갱신 뒤 대기가 직전 배포의 성공을 보고 바로 끝나던 것 - 갱신 시각 이후 배포만 본다`

### Task 2: Read the Express RollbackAlarm state (+ template v5)

**Files:**
- Modify: `features/express/services.py` (new function), `features/accounts/cloudformation/deploy_wizard_role.yaml` (v5), `features/accounts/services.py` (`TEMPLATE_VERSION=5`), `docs/aws-notes.md` (signatures + template change-log row "2026-12-06 v5")
- Test: `tests/test_express_alarm.py` (new)

**Interfaces:**
- Produces: `Express_Service.services_express_rollback_alarm_state(session, service_arn:str) -> str | None` — returns `"ALARM"` if any configured deployment alarm is `ALARM`, `"OK"` if all are `OK`/`INSUFFICIENT_DATA`, `None` when unknown (no alarm names, ARN without cluster, any `ClientError`/`BotoCoreError` incl. AccessDenied).
- Template v5 statement `Sid: RecoveryRead`, Actions `cloudwatch:DescribeAlarms`, `ecs:DescribeServices`, `Resource: "*"`, Korean comment: read-only, used by automatic recovery to wait for the Express deployment alarm.

- [ ] **Step 1: Write failing tests** with fake `ecs`/`cloudwatch` clients:
  - `test_alarm_state_alarm_when_any_alarm`: names `["default/dw-x/RollbackAlarm","other"]`, states ALARM + OK -> `"ALARM"`; assert `describe_services` got `cluster="default"`, `services=[arn]` and `describe_alarms` got `AlarmNames` equal to both names.
  - `test_alarm_state_ok_and_insufficient_is_clear`: OK + INSUFFICIENT_DATA -> `"OK"`.
  - `test_alarm_state_none_when_access_denied`: `describe_alarms` raises `ClientError` AccessDenied -> `None`.
  - `test_alarm_state_none_when_no_alarms_configured`: `deploymentConfiguration` without `alarms` -> `None`.
  - Template test (in the same file): load the YAML text, assert `template-version` tag `'5'` == `TEMPLATE_VERSION` and both actions present.
- [ ] **Step 2: Run** `pytest tests/test_express_alarm.py -v` — expected FAIL.
- [ ] **Step 3: Implement** the reader, template v5, version bump, aws-notes rows.
- [ ] **Step 4: Run** `pytest tests/test_express_alarm.py tests/test_publish_template.py tests/test_aws_quickcreate.py tests/test_accounts_api.py -v` — expected PASS.
- [ ] **Step 5: Commit** `feat(express): Express 배포 경보 상태 읽기 + 위임 역할 템플릿 v5 (읽기 전용 2개)`

### Task 3: Pause the health monitor per deploy

**Files:**
- Modify: `features/health/services.py:31-178`
- Test: `tests/test_health_monitor.py` (add)

**Interfaces:**
- Produces: class attribute `Health_Service.paused_d_ids:set[int]`; `Health_Service.services_health_pause(d_id:int) -> None`; `Health_Service.services_health_resume(d_id:int) -> None` (idempotent, no error if not paused). `services_health_check_once` skips paused deploys entirely (no request, no row, no incident hook).

- [ ] **Step 1: Write failing test** `test_check_once_skips_paused_deploy`: two running deploys with endpoints, pause one, run `services_health_check_once` with a recording checker -> checker called only for the other URL and returned list excludes the paused `d_id`; after `services_health_resume`, both are checked. Clear `paused_d_ids` in the test's teardown.
- [ ] **Step 2: Run** `pytest tests/test_health_monitor.py -v` — expected FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest tests/test_health_monitor.py -v` — expected PASS.
- [ ] **Step 5: Commit** `feat(health): 배포별 헬스체크 잠시 멈춤 (자동 복구가 쓴다)`

### Task 4: Recovery waits for the alarm, waits for its own deployment, tells the truth

**Files:**
- Modify: `features/incidents/recovery.py:99-250`, `shared/settings.py` (two settings above), `docs/api-spec.md` "자동 복구" bullets, `docs/architecture.md` "운영 감시와 자동 복구" (one short paragraph), `docs/aws-notes.md` "운영 복구" (finding + behaviour)
- Test: `tests/test_recovery_alarm.py` (new; reuse `tests/recovery_helpers.py`)

**Interfaces:**
- Consumes: Task 1 `services_express_wait(..., since=)`; Task 2 `services_express_rollback_alarm_state`; Task 3 pause/resume.
- Produces: `services_recovery_start/run/act` accept `alarm_reader=None` (default `Express_Service.services_express_rollback_alarm_state`), threaded like `updater`/`waiter`. Order inside `services_recovery_act` once `halt is None` after `services_recovery_check_final`:
  1. `Health_Service.services_health_pause(d_id)`; everything below until step 5 inside `try/finally` that resumes.
  2. Poll `alarm_reader(session, service_arn)` via `asyncio.to_thread`: `"ALARM"` -> `sleeper(settings.recovery_alarm_poll_seconds)` and retry until `settings.recovery_alarm_wait_seconds` elapsed (count by sleeps, not wall clock); still `"ALARM"` -> `halt=ALARM_BLOCKED_DETAIL`, no update call. `"OK"`/`None` -> continue.
  3. `since=datetime.now(timezone.utc)`; update (unchanged rejection handling).
  4. `wait(session, service_arn, since=since)`; an `Express_Error` whose message contains `ROLLBACK_` -> `detail=ALARM_ROLLED_BACK_DETAIL`, `update_rejected=True` (so no "unrecorded" mark), result failed.
  5. resume (finally), then the existing `services_recovery_verify`.
  - A halt from step 2 follows the existing halt path (incident -> `needs_action`, notification as today).
  - Existing tests that inject `waiter` with the old 2-arg signature must keep passing: call `wait(session, service_arn, since=since)` only when `waiter` is None, or update the helpers' fake waiter to accept `**kw` — choose one and keep all `tests/test_recovery*.py` green.

- [ ] **Step 1: Write failing tests** (fake reader/updater/waiter/sleeper/checker from `recovery_helpers`):
  - `test_recovery_waits_for_alarm_then_updates`: reader returns ALARM, ALARM, OK -> updater called once, sleeper called with `recovery_alarm_poll_seconds` twice before the update, deploy paused during the reader calls (assert `d_id in Health_Service.paused_d_ids` inside the fake reader) and not paused at the end.
  - `test_recovery_halts_when_alarm_never_clears`: settings wait 60 / poll 30, reader always ALARM -> updater never called, action `failed` with detail `ALARM_BLOCKED_DETAIL`, incident `needs_action`, deploy not paused.
  - `test_recovery_proceeds_when_alarm_unknown`: reader returns None -> updater called once (old behaviour).
  - `test_recovery_reports_aws_rollback_truthfully`: waiter raises `Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")` -> action detail == `ALARM_ROLLED_BACK_DETAIL` (no unrecorded prefix), incident `needs_action`, deploy not paused.
  - `test_recovery_resumes_health_when_update_raises`: updater raises `RuntimeError` -> deploy not paused afterwards.
  - `test_recovery_passes_since_to_waiter`: default path records `since` kwarg is an aware datetime taken before the updater call.
- [ ] **Step 2: Run** `pytest tests/test_recovery_alarm.py -v` — expected FAIL.
- [ ] **Step 3: Implement** + docs.
- [ ] **Step 4: Run** `pytest tests/test_recovery_alarm.py tests/test_recovery.py tests/test_recovery_bookkeeping.py tests/test_recovery_limits.py tests/test_recovery_rejection.py tests/test_recovery_unrecorded.py tests/test_incidents.py tests/test_health_monitor.py -v` — expected PASS.
- [ ] **Step 5: Commit** `feat(incidents): 자동 복구가 Express 배포 경보가 꺼지길 기다렸다 보내고, AWS 가 취소하면 그대로 알린다`

## After the tasks (controller, real AWS — owner approved 2026-12-06)

- Full `pytest`, then publish template v5 (`publish_template.py --yes`), `.env` `AWS_TEMPLATE_URL`, change set on stack `deploy-wizard`, `template-status` 5/5.
- Known gap to record (not in scope): a normal redeploy of a fixed commit while the bad version serves 5xx hits the same alarm; the pipeline does not pause health checks.
