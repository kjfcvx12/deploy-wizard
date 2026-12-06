import pytest
from datetime import datetime

from sqlalchemy import select

from features.deploys.models import Deploy, Deploy_Run_Period
from features.deploys.crud import Deploy_Crud
from features.deploys.services import Deploy_Service
from features.accounts.services import Aws_Account_Service
from features.express.services import Express_Service

from recovery_helpers import db, make_deploy

# 가동 구간 기록 시험 - running_since 가 서고 지는 순간과 사양이 바뀌는 순간을 구간 줄로 남기는지 (월 사용량 요약의 바탕)

T0=datetime(2026, 11, 1, 9, 0, 0)


# 배포의 구간 줄을 시작 순으로 모두 읽는다
async def periods_of(db, d_id) -> list[Deploy_Run_Period]:
    result=await db.execute(select(Deploy_Run_Period).where(Deploy_Run_Period.d_id==d_id).order_by(Deploy_Run_Period.r_p_id))
    return result.scalars().all()


@pytest.mark.asyncio
async def test_run_period_opens_when_running_since_is_set(db):
    d_id=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.u_id=7
    deploy.cpu="256"
    deploy.memory="512"
    await db.commit()

    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await db.commit()

    periods=await periods_of(db, d_id)
    assert len(periods)==1
    assert periods[0].started_at==T0
    assert periods[0].ended_at is None
    assert periods[0].u_id==7
    assert periods[0].cpu=="256"
    assert periods[0].memory=="512"
    assert await Deploy_Crud.crud_deploy_run_period_open_d_ids(db)=={d_id}


@pytest.mark.asyncio
async def test_run_period_closes_when_running_since_cleared(db):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": None})
    await db.commit()

    periods=await periods_of(db, d_id)
    assert len(periods)==1
    assert periods[0].ended_at is not None
    assert await Deploy_Crud.crud_deploy_run_period_open_d_ids(db)==set()


@pytest.mark.asyncio
async def test_run_period_not_reopened_while_running(db):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await Deploy_Crud.crud_deploy_update(db, d_id, {"health_state": 'healthy'})
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": datetime(2026, 11, 2)})
    await db.commit()

    periods=await periods_of(db, d_id)
    assert len(periods)==1
    assert periods[0].started_at==T0
    assert periods[0].ended_at is None


@pytest.mark.asyncio
async def test_run_period_splits_when_spec_changes(db):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await Deploy_Crud.crud_deploy_update(db, d_id, {"cpu": "512", "memory": "1024"})
    await db.commit()

    periods=await periods_of(db, d_id)
    assert len(periods)==2
    assert periods[0].ended_at is not None
    assert periods[1].ended_at is None
    assert periods[1].cpu=="512"
    assert periods[1].memory=="1024"
    # 첫 구간은 원래 사양을 지키고, 그 끝이 둘째 구간의 시작과 맞닿는다
    assert (periods[0].cpu, periods[0].memory)==(None, None)
    assert periods[0].ended_at==periods[1].started_at
    assert periods[0].ended_at>=periods[0].started_at


@pytest.mark.asyncio
async def test_run_period_usage_clips_and_groups(db):
    d_id=await make_deploy(db)
    other=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.service_name="my-api"
    deploy.u_id=3
    await db.commit()

    for (cpu, memory, started, ended, owner) in (
        ("256", "512", datetime(2026, 3, 31, 20), datetime(2026, 4, 1, 2), 3),
        ("256", "512", datetime(2026, 4, 10), None, 3),
        ("512", "1024", datetime(2026, 4, 5), datetime(2026, 4, 6), 3),
    ):
        db.add(Deploy_Run_Period(d_id=d_id, u_id=owner, started_at=started, ended_at=ended, cpu=cpu, memory=memory))
    # 이번 달 밖의 구간은 끼지 않는다
    db.add(Deploy_Run_Period(d_id=other, u_id=None, started_at=datetime(2026, 2, 1), ended_at=datetime(2026, 2, 2), cpu="256", memory="512"))
    await db.commit()

    usages=await Deploy_Service.services_deploy_run_periods_usage(db, datetime(2026, 4, 1), datetime(2026, 5, 1))

    assert {u.d_id for u in usages}=={d_id}
    by_spec={(u.cpu, u.memory): u for u in usages}
    assert len(usages)==2
    assert by_spec[("256", "512")].seconds==506*3600
    assert by_spec[("512", "1024")].seconds==24*3600
    assert by_spec[("256", "512")].service_name=="my-api"
    assert by_spec[("256", "512")].u_id==3

    overlapping=await Deploy_Crud.crud_deploy_run_period_overlapping(db, datetime(2026, 4, 1), datetime(2026, 5, 1))
    assert len(overlapping)==3


@pytest.mark.asyncio
async def test_run_period_usage_falls_back_to_repo_name(db):
    d_id=await make_deploy(db)
    db.add(Deploy_Run_Period(d_id=d_id, u_id=None, started_at=datetime(2026, 4, 2), ended_at=datetime(2026, 4, 3), cpu=None, memory=None))
    await db.commit()

    usages=await Deploy_Service.services_deploy_run_periods_usage(db, datetime(2026, 4, 1), datetime(2026, 5, 1))

    assert len(usages)==1
    assert usages[0].service_name=="o/r"
    assert usages[0].seconds==24*3600


@pytest.mark.asyncio
async def test_run_period_backfill_creates_missing_open_period(db):
    d_id=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.running_since=T0
    await db.commit()
    assert await periods_of(db, d_id)==[]

    assert await Deploy_Service.services_deploy_run_periods_backfill(db)==1
    assert await Deploy_Service.services_deploy_run_periods_backfill(db)==0

    periods=await periods_of(db, d_id)
    assert len(periods)==1
    assert periods[0].started_at==T0
    assert periods[0].ended_at is None


@pytest.mark.asyncio
async def test_run_period_removed_with_forgettable_deploys(db):
    d_id=await make_deploy(db, status='failed', service_arn=None)
    deploy=await db.get(Deploy, d_id)
    deploy.u_id=5
    await db.commit()
    db.add(Deploy_Run_Period(d_id=d_id, u_id=5, started_at=T0, ended_at=datetime(2026, 11, 1, 10), cpu=None, memory=None))
    await db.commit()

    deleted=await Deploy_Crud.crud_deploy_delete_forgettable(db, 5, ['running'])
    await db.commit()

    assert deleted==1
    assert await periods_of(db, d_id)==[]


@pytest.mark.asyncio
async def test_run_period_close_never_ends_before_it_started(db):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": datetime.utcnow()})
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": None})
    await db.commit()

    periods=await periods_of(db, d_id)
    assert len(periods)==1 and periods[0].ended_at>=periods[0].started_at


@pytest.mark.asyncio
async def test_run_period_spec_change_without_open_period_creates_nothing(db):
    d_id=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.running_since=T0
    await db.commit()
    assert await periods_of(db, d_id)==[]

    await Deploy_Crud.crud_deploy_update(db, d_id, {"cpu": "512", "memory": "1024"})
    await db.commit()

    assert await periods_of(db, d_id)==[]
    assert await Deploy_Crud.crud_deploy_run_period_has_open(db, d_id) is False


@pytest.fixture
def fake_aws(monkeypatch):
    async def fake_build(db, aws_account_id, cleanup=False):
        return "FAKE_SESSION"

    monkeypatch.setattr(Aws_Account_Service, "services_aws_account_session_for_deploy", staticmethod(lambda db, *args, **kwargs: fake_build(db, None)))
    monkeypatch.setattr(Express_Service, "services_express_delete", staticmethod(lambda *args, **kwargs: None))
    monkeypatch.setattr(Express_Service, "services_express_delete_repository", staticmethod(lambda *args, **kwargs: None))


# 진짜 멈춤 경로(services_deploy_stop)가 열린 구간을 닫는다
@pytest.mark.asyncio
async def test_run_period_closed_by_real_stop(db, fake_aws):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await db.commit()
    assert await Deploy_Crud.crud_deploy_run_period_has_open(db, d_id) is True

    stopped=await Deploy_Service.services_deploy_stop(db, d_id)

    assert stopped.status=="stopped" and stopped.running_since is None
    periods=await periods_of(db, d_id)
    assert len(periods)==1 and periods[0].ended_at is not None and periods[0].ended_at>=periods[0].started_at


# 진짜 삭제 경로(services_deploy_delete)도 열린 구간을 닫는다
@pytest.mark.asyncio
async def test_run_period_closed_by_real_delete(db, fake_aws):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {"running_since": T0})
    await db.commit()

    await Deploy_Service.services_deploy_delete(db, d_id)

    periods=await periods_of(db, d_id)
    assert len(periods)==1 and periods[0].ended_at is not None


# 이름이 없으면 repo 주소 끝 두 마디 - .git 은 끝에서만 뗀다 (이름 속 ".git" 은 그대로)
@pytest.mark.asyncio
@pytest.mark.parametrize("url, expected", [
    ("https://github.com/o/my.github-app.git", "o/my.github-app"),
    ("https://github.com/o/my.github-app", "o/my.github-app"),
    ("https://github.com/o/r.git/", "o/r"),
])
async def test_run_period_usage_name_keeps_dots_in_repo(db, url, expected):
    d_id=await make_deploy(db)
    deploy=await db.get(Deploy, d_id)
    deploy.repo_url=url
    await db.commit()
    db.add(Deploy_Run_Period(d_id=d_id, u_id=None, started_at=datetime(2026, 4, 2), ended_at=datetime(2026, 4, 3), cpu=None, memory=None))
    await db.commit()

    usages=await Deploy_Service.services_deploy_run_periods_usage(db, datetime(2026, 4, 1), datetime(2026, 5, 1))

    assert usages[0].service_name==expected
