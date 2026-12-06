import json

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from shared.settings import settings
from shared.database import Base, async_engine

from features.auth.services import Auth_Service
from features.notifications.crud import Notification_Crud
from features.notifications.models import Notification, Notification_Setting, NOTIFICATION_KINDS, NOTIFICATION_DEFAULT_KINDS
from features.notifications.services import Notification_Service

from recovery_helpers import db

# 월 사용량 요약 알림 종류 시험 - usage_report 는 유효한 종류지만 기본 꺼짐이다 (새 설정·옛 설정 모두 자동으로 켜지지 않는다)

AWS_KEY="AKIAABCDEFGHIJKLMNOP"
SEVEN=['incident_opened', 'incident_recovered', 'incident_needs_action', 'deploy_succeeded', 'deploy_failed', 'new_commit', 'plan_exceeded']


class Fake_Mailer:

    def __init__(self):
        self.calls=[]

    async def __call__(self, subject, body, to=None):
        self.calls.append((subject, body, to))


@pytest_asyncio.fixture
async def client():
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def rows(db) -> list[Notification]:
    return (await db.execute(select(Notification).order_by(Notification.n_id))).scalars().all()


# 사용자의 설정에 usage_report 를 켠다
async def enable_usage(db, u_id:int) -> None:
    setting=await Notification_Service.services_notification_setting_get(db, u_id)
    setting.kinds=json.dumps(SEVEN + ['usage_report'])
    await db.commit()


@pytest.mark.asyncio
async def test_default_kinds_exclude_usage_report(db, client):
    assert 'usage_report' in NOTIFICATION_KINDS and len(NOTIFICATION_KINDS) == 8
    assert list(NOTIFICATION_DEFAULT_KINDS) == SEVEN

    setting=await Notification_Service.services_notification_setting_get(db)
    kinds=Notification_Service.services_notification_kinds(setting)
    assert set(kinds) == set(NOTIFICATION_DEFAULT_KINDS) and 'usage_report' not in kinds

    got=await client.get("/api/notifications/settings")
    assert got.status_code == 200
    assert set(got.json()["kinds"]) == set(SEVEN)


@pytest.mark.asyncio
async def test_legacy_seven_kinds_stay_off(db):
    db.add(Notification_Setting(id=1, kinds=json.dumps(SEVEN), kinds_version=2))
    await db.commit()

    setting=await Notification_Service.services_notification_setting_get(db)
    assert Notification_Service.services_notification_kinds(setting) == SEVEN


@pytest.mark.asyncio
async def test_legacy_six_kinds_gain_only_plan_exceeded(db):
    db.add(Notification_Setting(id=1, kinds=json.dumps(SEVEN[:6]), kinds_version=None))
    await db.commit()

    setting=await Notification_Service.services_notification_setting_get(db)
    kinds=Notification_Service.services_notification_kinds(setting)
    assert kinds == SEVEN and 'usage_report' not in kinds


@pytest.mark.asyncio
async def test_patch_accepts_usage_report_kind(client):
    patched=await client.patch("/api/notifications/settings", json={"kinds": SEVEN + ["usage_report"]})
    assert patched.status_code == 200
    assert "usage_report" in patched.json()["kinds"]

    bad=await client.patch("/api/notifications/settings", json={"kinds": ["usage_report2"]})
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_notification_exists_filters_by_user(db):
    await Notification_Crud.crud_notification_create(db, dict(u_id=1, d_id=None, i_id=None, kind='usage_report', channel='inapp', title="요약", body="본문", status='sent'))
    await db.commit()

    assert await Notification_Crud.crud_notification_exists(db, 'usage_report', 'inapp', title="요약", u_id=1) is True
    assert await Notification_Crud.crud_notification_exists(db, 'usage_report', 'inapp', title="요약", u_id=2) is False


@pytest.mark.asyncio
async def test_send_report_goes_only_to_enabled_user_and_once(db, monkeypatch):
    monkeypatch.setattr(settings, "mail_host", "smtp.test")
    monkeypatch.setattr(Auth_Service, "services_auth_user_email", staticmethod(lambda db, u_id: _email(u_id)))
    await enable_usage(db, 1)
    mailer=Fake_Mailer()

    args=(db, 1, 'usage_report', "11월 사용량 요약", "본문입니다", "푸시 한 줄", "deploys")
    await Notification_Service.services_notification_send_report(*args, mailer=mailer)
    await Notification_Service.services_notification_send_report(*args, mailer=mailer)

    mine=await rows(db)
    assert [(row.u_id, row.channel, row.kind) for row in mine if row.channel == 'inapp'] == [(1, 'inapp', 'usage_report')]
    assert mailer.calls == [("[배포 마법사] 11월 사용량 요약", "본문입니다", "u1@test")]
    assert len([row for row in mine if row.channel == 'email']) == 1

    # 켜지 않은 사용자(기본 꺼짐)는 아무 줄도 없다
    await Notification_Service.services_notification_send_report(db, 2, 'usage_report', "11월 사용량 요약", "본문입니다", "푸시 한 줄", "deploys", mailer=mailer)
    assert [row for row in await rows(db) if row.u_id == 2] == []
    assert len(mailer.calls) == 1


async def _email(u_id:int) -> str:
    return f"u{u_id}@test"


@pytest.mark.asyncio
async def test_send_report_scrubs_secrets(db):
    await enable_usage(db, 1)

    await Notification_Service.services_notification_send_report(db, 1, 'usage_report', "요약", f"키 {AWS_KEY} 가 보입니다", "한 줄", "deploys")

    saved=await rows(db)
    assert saved and all(AWS_KEY not in row.body for row in saved)
