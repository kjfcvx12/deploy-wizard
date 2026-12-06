import pytest
from datetime import datetime

from shared.settings import settings

from features.express.services import Express_Service, Express_Error
from features.health.services import Health_Service
from features.incidents.recovery import Recovery_Service, ALARM_BLOCKED_DETAIL, ALARM_ROLLED_BACK_DETAIL

from recovery_helpers import (db, notified, aws_session, Fakes, make_deploy, make_incident, fresh_incident, action_rows,
                              CUR_IMAGE, PREV_IMAGE)

# 자동 복구가 Express 배포 경보가 꺼지길 기다렸다 보내고, AWS 가 취소하면 그대로 알리는지 (docs/worklog/2026-12-06.md "M9")

pytestmark=pytest.mark.usefixtures("aws_session")


# 헬스체크 멈춤은 클래스 변수라 시험 사이에 남지 않게 비운다
@pytest.fixture(autouse=True)
def clear_paused():
    Health_Service.paused_d_ids.clear()
    yield
    Health_Service.paused_d_ids.clear()


# 경보 상태를 차례로 돌려주는 가짜 - 부를 때마다 이 배포가 멈춰 있었는지와 그때까지의 갱신·기다림 수를 남긴다
class Alarm_Reader:

    def __init__(self, fakes:Fakes, states:list, d_id:int):
        self.fakes=fakes
        self.states=list(states)
        self.d_id=d_id
        self.calls=[]

    def __call__(self, session, service_arn):
        self.calls.append((self.d_id in Health_Service.paused_d_ids, len(self.fakes.updates), list(self.fakes.sleeps)))
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]


# 가짜 모음에 이 경보 읽기를 끼운다
def with_reader(fakes:Fakes, reader) -> dict:
    kwargs=fakes.kwargs()
    kwargs["alarm_reader"]=reader
    return kwargs


# 경보가 두 번 켜져 있다가 꺼지면 30초씩 두 번 기다린 뒤 한 번 갱신한다. 기다리는 동안 헬스체크는 멈추고, 끝나면 다시 켠다
@pytest.mark.asyncio
async def test_recovery_waits_for_alarm_then_updates(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_poll_seconds", 30)
    monkeypatch.setattr(settings, "recovery_alarm_wait_seconds", 600)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))
    reader=Alarm_Reader(fakes, ["ALARM", "ALARM", "OK"], d_id)

    await Recovery_Service.services_recovery_start(db, i_id, **with_reader(fakes, reader))

    assert len(fakes.updates) == 1
    assert [paused for paused, _, _ in reader.calls] == [True, True, True]
    assert [updates for _, updates, _ in reader.calls] == [0, 0, 0]
    assert reader.calls[-1][2] == [30, 30]
    assert fakes.sleeps[:2] == [30, 30]
    assert d_id not in Health_Service.paused_d_ids
    assert (await fresh_incident(i_id)).status == 'resolved'


# 경보가 끝내 꺼지지 않으면 갱신하지 않고 멈춘다 - 사람이 봐야 한다
@pytest.mark.asyncio
async def test_recovery_halts_when_alarm_never_clears(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_poll_seconds", 30)
    monkeypatch.setattr(settings, "recovery_alarm_wait_seconds", 60)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE, PREV_IMAGE))
    reader=Alarm_Reader(fakes, ["ALARM"], d_id)

    await Recovery_Service.services_recovery_start(db, i_id, **with_reader(fakes, reader))

    assert fakes.updates == [] and fakes.waits == []
    assert fakes.sleeps == [30, 30]
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('restart', 'failed')]
    assert rows[0].detail == ALARM_BLOCKED_DETAIL
    assert (await fresh_incident(i_id)).status == 'needs_action'
    assert d_id not in Health_Service.paused_d_ids


# 경보 상태를 모르면 (템플릿 v4 계정 등) 예전처럼 바로 갱신한다
@pytest.mark.asyncio
async def test_recovery_proceeds_when_alarm_unknown(db, notified):
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))
    reader=Alarm_Reader(fakes, [None], d_id)

    await Recovery_Service.services_recovery_start(db, i_id, **with_reader(fakes, reader))

    assert len(fakes.updates) == 1
    assert len(reader.calls) == 1
    assert (await fresh_incident(i_id)).status == 'resolved'


# AWS 가 배포 경보로 우리 복구 배포를 취소하면 그대로 알린다 - 이미지는 복구 전 그대로라 "기록 미반영" 표식을 남기지 않는다
@pytest.mark.asyncio
async def test_recovery_reports_aws_rollback_truthfully(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_retries", 0)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()

    def rolled_back_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=rolled_back_waiter

    kwargs["alarm_reader"]=lambda session, arn: "OK"

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert len(fakes.updates) == 1
    assert fakes.checked == []
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('rollback', 'failed')]
    assert rows[0].detail == ALARM_ROLLED_BACK_DETAIL
    assert (await fresh_incident(i_id)).status == 'needs_action'
    assert d_id not in Health_Service.paused_d_ids


# 갱신이 예외로 끝나도 헬스체크 멈춤은 풀린다
@pytest.mark.asyncio
async def test_recovery_resumes_health_when_update_raises(db, notified):
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(fail_update=RuntimeError("갱신 실패"))
    reader=Alarm_Reader(fakes, ["OK"], d_id)

    await Recovery_Service.services_recovery_start(db, i_id, **with_reader(fakes, reader))

    assert len(fakes.updates) >= 1
    assert reader.calls[0][0] is True
    assert d_id not in Health_Service.paused_d_ids
    assert (await fresh_incident(i_id)).status == 'needs_action'


# 기본 대기 함수에 갱신 직전 시각(since, 시간대 있음)을 넘긴다 - 직전 배포의 성공을 이번 배포로 착각하지 않게
@pytest.mark.asyncio
async def test_recovery_passes_since_to_waiter(db, notified, monkeypatch):
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))
    events=[]

    def updater(session, service_arn, image_uri, port, health_check_path="/", environment=None):
        events.append(('update', datetime.now().astimezone()))
        fakes.updater(session, service_arn, image_uri, port, health_check_path, environment)

    def default_wait(session, service_arn, on_progress=None, since=None):
        events.append(('wait', since))

    monkeypatch.setattr(Express_Service, "services_express_wait", staticmethod(default_wait))
    kwargs=fakes.kwargs()
    kwargs["updater"]=updater
    kwargs["waiter"]=None

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert [kind for kind, _ in events] == ['update', 'wait']
    since=events[1][1]
    assert isinstance(since, datetime) and since.tzinfo is not None
    assert since <= events[0][1]


# ROLLBACK_FAILED 는 서비스 이미지를 알 수 없다 - "그대로"라고 적지 않고, 되돌리기면 예전처럼 표식을 남긴다
@pytest.mark.asyncio
async def test_recovery_rollback_failed_is_not_reported_as_unchanged(db, notified):
    from features.incidents.recovery import UNRECORDED_DETAIL, BOOKKEEPING_DETAIL

    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()

    def failed_rollback_waiter(session, service_arn, on_progress=None, since=None):
        raise Express_Error("배포 실패 (ROLLBACK_FAILED) :rollback failed")

    kwargs["waiter"]=failed_rollback_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    rows=await action_rows(i_id)
    assert rows[0].detail != ALARM_ROLLED_BACK_DETAIL
    assert rows[0].detail.startswith((BOOKKEEPING_DETAIL, UNRECORDED_DETAIL))
    assert d_id not in Health_Service.paused_d_ids


# 경보를 기다리는 사이 자동 복구가 꺼지면 갱신을 보내지 않는다
@pytest.mark.asyncio
async def test_recovery_rechecks_after_alarm_wait(db, notified, monkeypatch):
    from shared.database import AsyncSessionLocal
    from features.deploys.models import Deploy

    monkeypatch.setattr(settings, "recovery_alarm_poll_seconds", 30)
    monkeypatch.setattr(settings, "recovery_alarm_wait_seconds", 600)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))
    reader=Alarm_Reader(fakes, ["ALARM", "OK"], d_id)
    kwargs=with_reader(fakes, reader)

    # 경보 대기 중 사용자가 자동 복구를 끈다
    async def sleeper(seconds):
        fakes.sleeps.append(seconds)
        async with AsyncSessionLocal() as session:
            deploy=await session.get(Deploy, d_id)
            deploy.auto_recover=False
            await session.commit()

    kwargs["sleeper"]=sleeper

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert fakes.updates == []
    assert (await fresh_incident(i_id)).status == 'needs_action'
    assert d_id not in Health_Service.paused_d_ids


# 회로 차단기 같은 다른 이유로 AWS 가 취소하면 경보 탓으로 적지 않는다 - 사유(마스킹)를 붙이고, 이미지는 그대로라 표식도 남기지 않는다
@pytest.mark.asyncio
async def test_recovery_aws_rollback_other_reason_not_blamed_on_alarm(db, notified):
    from features.incidents.recovery import AWS_ROLLED_BACK_DETAIL, UNRECORDED_DETAIL, BOOKKEEPING_DETAIL
    from recovery_helpers import TOKEN

    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()

    def breaker_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        raise Express_Error(f"배포 실패 (ROLLBACK_SUCCESSFUL) :ECS deployment circuit breaker: tasks failed to start. {TOKEN}")

    kwargs["waiter"]=breaker_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('rollback', 'failed')]
    detail=rows[0].detail
    assert detail != ALARM_ROLLED_BACK_DETAIL
    assert detail.startswith(AWS_ROLLED_BACK_DETAIL)
    assert "circuit breaker" in detail
    assert TOKEN not in detail
    assert not detail.startswith((BOOKKEEPING_DETAIL, UNRECORDED_DETAIL))
    assert len(detail) <= 500
    assert (await fresh_incident(i_id)).status == 'needs_action'


# 재시작을 AWS 가 취소해도 계획대로 되돌리기를 이어서 한다
@pytest.mark.asyncio
async def test_recovery_cancelled_restart_still_tries_rollback(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_retries", 0)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()

    def first_cancelled_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        if len(fakes.waits) == 1:
            raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=first_cancelled_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert [update[2] for update in fakes.updates] == [CUR_IMAGE, PREV_IMAGE]
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('restart', 'failed'), ('rollback', 'ok')]
    assert rows[0].detail == ALARM_ROLLED_BACK_DETAIL
    assert (await fresh_incident(i_id)).status == 'resolved'


# 마지막 동작을 AWS 가 취소하면 인시던트 근거·알림에 "복구했지만 정상으로 안 돌아옴" 대신 취소 사유가 남는다
@pytest.mark.asyncio
async def test_recovery_cancelled_final_action_reason_in_evidence(db, notified):
    from features.incidents.recovery import NOT_RECOVERED_REASON

    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()

    def cancelled_waiter(session, service_arn, on_progress=None, since=None):
        raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=cancelled_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    incident=await fresh_incident(i_id)
    assert incident.status == 'needs_action'
    assert incident.evidence.endswith(f"자동 복구: {ALARM_ROLLED_BACK_DETAIL}")
    assert NOT_RECOVERED_REASON not in incident.evidence
    assert (i_id, 'incident_needs_action') in notified


# 재시작이 취소된 뒤 되돌리기가 평범하게 정상으로 안 돌아오면, 근거는 마지막 동작 기준("정상으로 돌아오지 않음")이다
@pytest.mark.asyncio
async def test_recovery_cancelled_restart_then_failed_rollback_reason(db, notified):
    from features.incidents.recovery import NOT_RECOVERED_REASON

    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=())
    kwargs=fakes.kwargs()

    def first_cancelled_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        if len(fakes.waits) == 1:
            raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=first_cancelled_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    incident=await fresh_incident(i_id)
    assert incident.status == 'needs_action'
    assert incident.evidence.endswith(f"자동 복구: {NOT_RECOVERED_REASON}")


# 경보는 오류보다 몇 분 늦게 켜진다 - 보낼 때 OK 였어도 대기 중에 켜져 AWS 가 취소하면, 경보가 꺼지길 다시 기다렸다 한 번 더 보낸다 (2026-12-06 R1 실제 확인)
@pytest.mark.asyncio
async def test_recovery_retries_after_alarm_cancel(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_retries", 1)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()
    reader=Alarm_Reader(fakes, ["OK", "ALARM", "OK"], d_id)
    kwargs["alarm_reader"]=reader

    def cancelled_once_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        if len(fakes.waits) == 1:
            raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=cancelled_once_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert len(fakes.updates) == 2
    assert len(reader.calls) == 3
    assert [paused for paused, _, _ in reader.calls] == [True, True, True]
    assert d_id not in Health_Service.paused_d_ids
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('rollback', 'ok')]
    assert (await fresh_incident(i_id)).status == 'resolved'


# 다시 보내도 경보로 취소되면 거기서 멈춘다 - 두 번째 취소 사유를 그대로 알린다
@pytest.mark.asyncio
async def test_recovery_stops_after_retry_is_also_cancelled(db, notified, monkeypatch):
    monkeypatch.setattr(settings, "recovery_alarm_retries", 1)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()
    kwargs["alarm_reader"]=lambda session, arn: "OK"

    def always_cancelled(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=always_cancelled

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert len(fakes.updates) == 2
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('rollback', 'failed')]
    assert rows[0].detail == ALARM_ROLLED_BACK_DETAIL
    assert (await fresh_incident(i_id)).status == 'needs_action'
    assert d_id not in Health_Service.paused_d_ids


# 다시 보내기 전에 경보가 끝내 안 꺼져 멈춰도 첫 갱신은 AWS 가 취소했다 - "기록 미반영" 표식을 붙이면 이후 자동 복구가 막힌다
@pytest.mark.asyncio
async def test_recovery_retry_halt_after_cancel_leaves_no_unrecorded_mark(db, notified, monkeypatch):
    from features.incidents.recovery import UNRECORDED_DETAIL

    monkeypatch.setattr(settings, "recovery_alarm_retries", 1)
    monkeypatch.setattr(settings, "recovery_alarm_poll_seconds", 30)
    monkeypatch.setattr(settings, "recovery_alarm_wait_seconds", 60)
    d_id=await make_deploy(db)
    i_id=await make_incident(db, d_id, kind='bad_release')
    fakes=Fakes(healthy_images=(PREV_IMAGE,))
    kwargs=fakes.kwargs()
    reader=Alarm_Reader(fakes, ["OK", "ALARM"], d_id)
    kwargs["alarm_reader"]=reader

    def cancelled_waiter(session, service_arn, on_progress=None, since=None):
        fakes.waits.append(service_arn)
        raise Express_Error("배포 실패 (ROLLBACK_SUCCESSFUL) :Service deployment rolled back because of one or more active alarms.")

    kwargs["waiter"]=cancelled_waiter

    await Recovery_Service.services_recovery_start(db, i_id, **kwargs)

    assert len(fakes.updates) == 1
    rows=await action_rows(i_id)
    assert [(row.action, row.result) for row in rows] == [('rollback', 'failed')]
    assert rows[0].detail == ALARM_BLOCKED_DETAIL
    assert not rows[0].detail.startswith(UNRECORDED_DETAIL)
    assert (await fresh_incident(i_id)).status == 'needs_action'
