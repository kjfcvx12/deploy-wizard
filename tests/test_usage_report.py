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

    assert first == 2 and second == 2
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
