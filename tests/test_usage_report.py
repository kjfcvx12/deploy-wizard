import asyncio
import json
from datetime import datetime

import pytest
from sqlalchemy import select

from shared.settings import settings

from features.deploys.models import Deploy, Deploy_Run_Period
from features.notifications.models import Notification
from features.notifications.services import Notification_Service
from features.pricing.scheme import Price_Table
from features.pricing.services import Pricing_Service
from features.usage_reports.services import Usage_Report_Service

from recovery_helpers import db, make_deploy

# 월 사용량 요약 시험 - 가동 구간·단가표·메일은 가짜를 끼운다 (진짜 AWS·SMTP·가격 파일 호출 없음)

NOW=datetime(2026, 12, 1, 3, 0, 0)
SEVEN=['incident_opened', 'incident_recovered', 'incident_needs_action', 'deploy_succeeded', 'deploy_failed', 'new_commit', 'plan_exceeded']


class Fake_Mailer:

    def __init__(self, error=None):
        self.calls=[]
        self.error=error

    async def __call__(self, subject, body, to=None):
        self.calls.append((subject, body, to))
        if self.error is not None:
            raise self.error


# 비용 추정 시험용 가짜 단가 표 - 값은 시험 안에서만 쓴다
def make_table(arm=True):
    return Price_Table(
        region="ap-northeast-2", basis_date="2026-11-11",
        fargate_vcpu_hour=0.04656, fargate_gb_hour=0.00511,
        fargate_arm_vcpu_hour=0.03725 if arm else None, fargate_arm_gb_hour=0.00403 if arm else None,
        alb_hour=0.0225, lcu_hour=0.008,
    )


# 배포 하나와 가동 구간 줄들 - periods 는 (시작, 끝 또는 None, cpu, memory)
async def add_usage(db, service_name, u_id, periods) -> int:
    d_id=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.service_name=service_name
    deploy.u_id=u_id
    await db.commit()

    for started_at, ended_at, cpu, memory in periods:
        db.add(Deploy_Run_Period(d_id=d_id, u_id=u_id, started_at=started_at, ended_at=ended_at, cpu=cpu, memory=memory))
    await db.commit()
    return d_id


# 사용자의 설정에 usage_report 를 켠다
async def enable_usage(db, u_id) -> None:
    setting=await Notification_Service.services_notification_setting_get(db, u_id)
    setting.kinds=json.dumps(SEVEN + ['usage_report'])
    await db.commit()


async def rows(db) -> list[Notification]:
    return (await db.execute(select(Notification).order_by(Notification.n_id))).scalars().all()


@pytest.fixture
def fixed_table(monkeypatch):
    async def fake_table(*args, **kwargs):
        return make_table()

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(fake_table))


@pytest.fixture
def mail_on(monkeypatch):
    monkeypatch.setattr(settings, "mail_host", "smtp.test")
    monkeypatch.setattr(settings, "mail_to", "me@test")


def test_usage_report_previous_month():
    assert Usage_Report_Service.services_usage_report_previous_month(datetime(2026, 12, 1, 3, 0)) == (datetime(2026, 11, 1), datetime(2026, 12, 1), "2026년 11월")

    start, end, label=Usage_Report_Service.services_usage_report_previous_month(datetime(2027, 1, 15, 9, 30))
    assert (start, end, label) == (datetime(2026, 12, 1), datetime(2027, 1, 1), "2026년 12월")


@pytest.mark.asyncio
async def test_usage_report_clips_to_month(db):
    await add_usage(db, "my-api", 1, [(datetime(2026, 10, 31, 20), datetime(2026, 11, 1, 4), "256", "512"),
                                      (datetime(2026, 11, 30, 20), None, "256", "512")])
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    report=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table())

    assert report is not None
    assert report.total_hours == 8.0
    assert len(report.lines) == 1 and report.lines[0].hours == 8.0


@pytest.mark.asyncio
async def test_usage_report_users_isolated(db):
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await add_usage(db, "bob-api", 2, [(datetime(2026, 11, 3), datetime(2026, 11, 3, 8), "256", "512")])
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    report=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table())

    assert [line.service_name for line in report.lines] == ["alice-api"]
    assert report.total_hours == 5.0


@pytest.mark.asyncio
async def test_usage_report_skips_empty_month(db, fixed_table, mail_on):
    await add_usage(db, "old-api", 1, [(datetime(2026, 9, 1), datetime(2026, 9, 2), "256", "512")])
    await enable_usage(db, 1)
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    assert await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table()) is None
    assert await Usage_Report_Service.services_usage_report_build(db, 9, start, end, label, make_table()) is None

    mailer=Fake_Mailer()
    assert await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer) == 0
    assert await rows(db) == []
    assert mailer.calls == []


@pytest.mark.asyncio
async def test_usage_report_without_price_table(db):
    await add_usage(db, "my-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 10), "256", "512")])
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    report=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, None)

    assert [line.usd for line in report.lines] == [None]
    assert report.total_usd is None and report.price_basis is None
    title, body, push_line=Usage_Report_Service.services_usage_report_compose(report)
    assert "금액을 계산할 수 없습니다" in body

    await add_usage(db, "odd-api", 1, [(datetime(2026, 11, 5), datetime(2026, 11, 5, 2), "999", "999")])
    mixed=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table())
    by_name={line.service_name: line for line in mixed.lines}
    assert by_name["odd-api"].usd is None
    assert by_name["my-api"].usd is not None
    assert mixed.total_usd is None


@pytest.mark.asyncio
async def test_usage_report_amount_matches_estimate(db):
    await add_usage(db, "my-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 10), "256", "512")])
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    report=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table())

    expected=round(10 * Pricing_Service.services_pricing_estimate(make_table(), "256", "512").hourly_usd, 2)
    assert report.lines[0].usd == expected
    assert report.total_usd == expected
    assert report.price_basis and "2026-11-11" in report.price_basis

    title, body, push_line=Usage_Report_Service.services_usage_report_compose(report)
    assert title == "2026년 11월 사용량 요약"
    assert f"${expected}" in body and "10.0시간" in body and "my-api" in body
    assert "추정이며 실제 청구액과 다를 수 있습니다" in body and "UTC 기준" in body and "월 사용량 요약" in body
    assert len(title) <= 200 and len(push_line) <= 120


def test_usage_report_compose_masks_and_truncates():
    from features.usage_reports.scheme import Usage_Line, Usage_Report

    secret="AKIAABCDEFGHIJKLMNOP"
    lines=[Usage_Line(service_name=f"{secret}-{'x' * 300}", cpu="256", memory="512", hours=1.0, usd=0.1)]
    report=Usage_Report(u_id=1, month_label="2026년 11월", lines=lines, total_hours=1.0, total_usd=0.1, price_basis="2026-11-11")

    title, body, push_line=Usage_Report_Service.services_usage_report_compose(report)

    assert secret not in body and secret not in title and secret not in push_line
    assert len(title) <= 200 and len(push_line) <= 120


@pytest.mark.asyncio
async def test_usage_report_send_due_once_per_month(db, fixed_table, mail_on, monkeypatch):
    from features.auth.services import Auth_Service

    async def fake_email(db, u_id):
        return f"u{u_id}@test"

    monkeypatch.setattr(Auth_Service, "services_auth_user_email", staticmethod(fake_email))
    monkeypatch.setattr(settings, "auth_enabled", True)
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await add_usage(db, "carol-api", 3, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, 1)
    mailer=Fake_Mailer()

    first=await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer)
    second=await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer)

    # 켜지 않은 carol 은 세지 않고, 이미 보낸 alice 는 둘째 확인에서 건너뛴다
    assert first == 1 and second == 0
    saved=await rows(db)
    assert [(row.u_id, row.channel) for row in saved if row.channel == 'inapp'] == [(1, 'inapp')]
    assert len(mailer.calls) == 1
    assert mailer.calls[0][0] == "[배포 마법사] 2026년 11월 사용량 요약" and mailer.calls[0][2] == "u1@test"
    assert [row for row in saved if row.u_id == 3] == []


@pytest.mark.asyncio
async def test_usage_report_auth_off_owner_less(db, fixed_table, mail_on, monkeypatch):
    await add_usage(db, "solo-api", None, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, None)

    monkeypatch.setattr(settings, "auth_enabled", True)
    mailer=Fake_Mailer()
    assert await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer) == 0
    assert await rows(db) == [] and mailer.calls == []

    monkeypatch.setattr(settings, "auth_enabled", False)
    assert await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer) == 1
    assert len([row for row in await rows(db) if row.channel == 'inapp']) == 1
    assert len(mailer.calls) == 1 and mailer.calls[0][2] is None
    assert "solo-api" in mailer.calls[0][1]


@pytest.mark.asyncio
async def test_usage_report_send_due_continues_after_user_failure(db, fixed_table, monkeypatch):
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await add_usage(db, "bob-api", 2, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    monkeypatch.setattr(settings, "auth_enabled", True)
    await enable_usage(db, 1)
    await enable_usage(db, 2)
    seen=[]

    async def fake_send(db, u_id, *args, **kwargs):
        seen.append(u_id)
        if u_id == 1:
            raise RuntimeError("boom")

    monkeypatch.setattr(Notification_Service, "services_notification_send_report", staticmethod(fake_send))

    assert await Usage_Report_Service.services_usage_report_send_due(NOW) == 1
    assert sorted(seen) == [1, 2]


@pytest.mark.asyncio
async def test_usage_report_loop_survives_error(monkeypatch):
    calls=[]

    async def boom(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("boom AKIAABCDEFGHIJKLMNOP")

    monkeypatch.setattr(Usage_Report_Service, "services_usage_report_send_due", staticmethod(boom))
    monkeypatch.setattr(settings, "usage_report_interval_seconds", 0.01)

    task=asyncio.create_task(Usage_Report_Service.services_usage_report_loop())
    for _ in range(100):
        if len(calls) >= 2:
            break
        await asyncio.sleep(0.02)

    assert len(calls) >= 2
    assert not task.done()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_usage_report_loop_start_disabled(monkeypatch):
    monkeypatch.setattr(settings, "usage_report_enabled", False)
    assert Usage_Report_Service.services_usage_report_loop_start() is None

    monkeypatch.setattr(settings, "usage_report_enabled", True)
    monkeypatch.setattr(settings, "usage_report_interval_seconds", 3600)

    async def idle(*args, **kwargs):
        return 0

    monkeypatch.setattr(Usage_Report_Service, "services_usage_report_send_due", staticmethod(idle))
    task=Usage_Report_Service.services_usage_report_loop_start()
    assert task is not None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# 주인 없는 사용자(인증 끔)의 요약은 다른 사용자의 같은 제목 줄 때문에 건너뛰지 않는다 (M1)
@pytest.mark.asyncio
async def test_usage_report_ownerless_not_deduped_by_other_users_row(db, fixed_table, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", False)
    await add_usage(db, "solo-api", None, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await add_usage(db, "alice-api", 5, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, None)
    db.add(Notification(u_id=5, d_id=None, i_id=None, kind='usage_report', channel='inapp', title="2026년 11월 사용량 요약", body="다른 사용자", status='sent'))
    await db.commit()

    await Usage_Report_Service.services_usage_report_send_due(NOW)
    await Usage_Report_Service.services_usage_report_send_due(NOW)

    mine=[row for row in await rows(db) if row.u_id is None and row.channel == 'inapp']
    assert len(mine) == 1 and "solo-api" in mine[0].body


# 모든 사용자가 종류를 꺼 두었으면 단가표도 읽지 않고 줄도 없다
@pytest.mark.asyncio
async def test_usage_report_send_due_all_off_skips_price_table(db, monkeypatch):
    async def must_not_call(*args, **kwargs):
        raise AssertionError("단가표를 읽으면 안 된다")

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(must_not_call))
    monkeypatch.setattr(settings, "auth_enabled", True)
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await add_usage(db, "bob-api", 2, [(datetime(2026, 11, 3), datetime(2026, 11, 3, 8), "256", "512")])

    assert await Usage_Report_Service.services_usage_report_send_due(NOW) == 0
    assert await rows(db) == []


# 이미 이달 요약이 나간 사용자만 남았을 때도 단가표를 읽지 않는다
@pytest.mark.asyncio
async def test_usage_report_send_due_already_sent_skips_price_table(db, fixed_table, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, 1)
    assert await Usage_Report_Service.services_usage_report_send_due(NOW) == 1

    async def must_not_call(*args, **kwargs):
        raise AssertionError("단가표를 읽으면 안 된다")

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(must_not_call))
    assert await Usage_Report_Service.services_usage_report_send_due(NOW) == 0
    assert len([row for row in await rows(db) if row.channel == 'inapp']) == 1


# 같은 달 제목이어도 사용자마다 자기 앱 안 알림을 받는다 (두 순서 모두)
@pytest.mark.asyncio
@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
async def test_usage_report_two_users_same_title_each_get_row(db, order):
    await enable_usage(db, 1)
    await enable_usage(db, 2)

    for u_id in order:
        await Notification_Service.services_notification_send_report(db, u_id, 'usage_report', "2026년 11월 사용량 요약", "본문", "한 줄", "deploys")

    inapp=[row for row in await rows(db) if row.channel == 'inapp']
    assert sorted(row.u_id for row in inapp) == [1, 2]


# 메일이 설정되지 않은 서버에서 같은 달에 두 번 돌려도 앱 안 알림은 한 줄 (l)
@pytest.mark.asyncio
async def test_usage_report_mail_unconfigured_twice_one_row(db, fixed_table, monkeypatch):
    monkeypatch.setattr(settings, "mail_host", "")
    monkeypatch.setattr(settings, "auth_enabled", True)
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, 1)

    await Usage_Report_Service.services_usage_report_send_due(NOW)
    await Usage_Report_Service.services_usage_report_send_due(NOW)

    saved=await rows(db)
    assert [row.channel for row in saved] == ['inapp']


# 나중에 메일이 설정되면 이미 나간 앱 안 알림은 그대로 두고 메일만 한 번 더 간다 (늦은 전달)
@pytest.mark.asyncio
async def test_usage_report_late_mail_delivery_once(db, fixed_table, monkeypatch):
    from features.auth.services import Auth_Service

    async def fake_email(db, u_id):
        return f"u{u_id}@test"

    monkeypatch.setattr(Auth_Service, "services_auth_user_email", staticmethod(fake_email))
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "mail_host", "")
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, 1)
    mailer=Fake_Mailer()

    await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer)
    assert mailer.calls == []

    monkeypatch.setattr(settings, "mail_host", "smtp.test")
    monkeypatch.setattr(settings, "mail_to", "me@test")
    await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer)
    await Usage_Report_Service.services_usage_report_send_due(NOW, mailer=mailer)

    assert len(mailer.calls) == 1
    assert len([row for row in await rows(db) if row.channel == 'inapp']) == 1


# 한 사용자의 실패 경고에는 이메일 주소가 남지 않는다 (n)
@pytest.mark.asyncio
async def test_usage_report_failure_log_hides_email(db, fixed_table, monkeypatch, caplog):
    import logging

    monkeypatch.setattr(settings, "auth_enabled", True)
    await add_usage(db, "alice-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    await enable_usage(db, 1)

    async def fake_send(db, u_id, *args, **kwargs):
        raise RuntimeError("보내지 못함 user@example.com")

    monkeypatch.setattr(Notification_Service, "services_notification_send_report", staticmethod(fake_send))

    with caplog.at_level(logging.WARNING):
        assert await Usage_Report_Service.services_usage_report_send_due(NOW) == 0

    assert "user@example.com" not in caplog.text
    assert "RuntimeError" in caplog.text


# 금액은 $0.00 형식, 시간은 소수 한 자리로 일정하게 보인다 (h)
def test_usage_report_compose_number_format():
    from features.usage_reports.scheme import Usage_Line, Usage_Report

    lines=[Usage_Line(service_name="a-api", cpu="256", memory="512", hours=0.0, usd=0.5), Usage_Line(service_name="b-api", cpu="256", memory="512", hours=12.0, usd=3.0)]
    report=Usage_Report(u_id=1, month_label="2026년 11월", lines=lines, total_hours=12.0, total_usd=3.5, price_basis="2026-11-11")

    title, body, push_line=Usage_Report_Service.services_usage_report_compose(report)

    assert "0.0시간 · 약 $0.50" in body and "12.0시간 · 약 $3.00" in body
    assert "합계 12.0시간 · 약 $3.50" in body
    assert push_line.endswith("약 12.0시간 · 약 $3.50")
    assert "서비스마다 작업 1개 기준" in body


# 루프 간격이 0 이하여도 바쁜 루프가 되지 않는다 (j)
@pytest.mark.asyncio
async def test_usage_report_loop_interval_clamped(monkeypatch):
    sleeps=[]
    calls=[]

    async def idle(*args, **kwargs):
        calls.append(1)
        return 0

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 2:
            raise asyncio.CancelledError()

    monkeypatch.setattr(Usage_Report_Service, "services_usage_report_send_due", staticmethod(idle))
    monkeypatch.setattr(settings, "usage_report_interval_seconds", 0)
    import features.usage_reports.services as module
    monkeypatch.setattr(module.asyncio, "sleep", fake_sleep)

    with pytest.raises(asyncio.CancelledError):
        await Usage_Report_Service.services_usage_report_loop()

    assert sleeps == [1, 1]


# 같은 (배포, 사양)이라도 주인이 다르면 따로 센다 (M3)
@pytest.mark.asyncio
async def test_usage_report_usage_groups_by_owner(db):
    d_id=await add_usage(db, "shared-api", 1, [(datetime(2026, 11, 2), datetime(2026, 11, 2, 5), "256", "512")])
    db.add(Deploy_Run_Period(d_id=d_id, u_id=2, started_at=datetime(2026, 11, 3), ended_at=datetime(2026, 11, 3, 2), cpu="256", memory="512"))
    await db.commit()
    start, end, label=Usage_Report_Service.services_usage_report_previous_month(NOW)

    first=await Usage_Report_Service.services_usage_report_build(db, 1, start, end, label, make_table())
    second=await Usage_Report_Service.services_usage_report_build(db, 2, start, end, label, make_table())

    assert first.total_hours == 5.0 and second.total_hours == 2.0
