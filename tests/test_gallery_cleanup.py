import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, func

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import make_user, auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, feedback_make


# M11 Task 5 - 계정 삭제 정리(forget_user)와 죽은 목록 청소(sweep)


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 표의 줄 수
async def rows_count(model) -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


# 배포 상태를 바꾼다
async def deploy_status_set(d_id:int, status:str) -> None:
    from features.deploys.models import Deploy

    async with AsyncSessionLocal() as db:
        db_deploy=(await db.execute(select(Deploy).where(Deploy.d_id == d_id))).scalars().first()
        db_deploy.status=status
        await db.commit()


# 남아 있는 목록 번호들
async def listing_ids() -> list[int]:
    from features.gallery.models import Gallery_Listing

    async with AsyncSessionLocal() as db:
        return sorted((await db.execute(select(Gallery_Listing.g_l_id))).scalars().all())


# 남아 있는 의견 번호들
async def feedback_ids() -> list[int]:
    from features.gallery.models import Feedback

    async with AsyncSessionLocal() as db:
        return sorted((await db.execute(select(Feedback.f_id))).scalars().all())


# 사용자 a, b 를 만든다
async def users_make() -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        return await make_user(db, "a@example.com"), await make_user(db, "b@example.com")


# 사용자 정리 - 내 목록(남의 의견 포함)과 남의 목록에 쓴 내 의견은 지우고, 내 목록에 달린 남의 의견은 목록과 함께 지우되 남의 목록의 남의 의견은 둔다
@pytest.mark.asyncio
async def test_forget_user_removes_listings_and_own_feedback_but_not_others_feedback_on_other_listings(client):
    from features.gallery.services import Gallery_Service

    a, b=await users_make()
    a_listing=await listing_make(await deploy_make(a), a)
    b_listing=await listing_make(await deploy_make(b), b)
    # 내 목록에 달린 남의 의견 - 목록과 함께 간다
    on_mine=await feedback_make(a_listing, b)
    # 남의 목록에 쓴 내 의견과 거기 달린 주인의 답글 - 함께 간다
    mine_on_other=await feedback_make(b_listing, a)
    reply_to_mine=await feedback_make(b_listing, b, parent_id=mine_on_other)
    # 남의 목록에 달린 남의 의견 - 그대로
    others_kept=await feedback_make(b_listing, b)

    async with AsyncSessionLocal() as db:
        removed=await Gallery_Service.services_gallery_forget_user(db, a)
        await db.commit()

    assert removed == 1 + 3
    assert await listing_ids() == [b_listing]
    assert await feedback_ids() == [others_kept]
    assert on_mine not in await feedback_ids() and reply_to_mine not in await feedback_ids()


# 죽은 배포(삭제됨·삭제 중)의 목록은 하위 행과 함께 지운다
@pytest.mark.asyncio
async def test_sweep_removes_listing_of_deleted_deploy(client):
    from features.gallery.services import Gallery_Service
    from features.gallery.models import Gallery_Listing, Feedback

    a, b=await users_make()
    gone=await listing_make(await deploy_make(a, status="deleted"), a)
    going=await listing_make(await deploy_make(a, status="deleting"), a)
    alive=await listing_make(await deploy_make(b, status="running"), b)
    await feedback_make(gone, b)
    await feedback_make(going, b)
    kept_feedback=await feedback_make(alive, a)

    async with AsyncSessionLocal() as db:
        assert await Gallery_Service.services_gallery_sweep(db) == 2

    assert await listing_ids() == [alive]
    assert await feedback_ids() == [kept_feedback]
    assert await rows_count(Gallery_Listing) == 1 and await rows_count(Feedback) == 1


# 멈춘·실패한 배포의 목록은 그대로 둔다 (멈춤 배지로 보인다)
@pytest.mark.asyncio
async def test_sweep_keeps_stopped_deploy_listing(client):
    from features.gallery.services import Gallery_Service

    a, _=await users_make()
    kept=[await listing_make(await deploy_make(a, status=status), a) for status in ("stopped", "failed", "running", "queued")]

    async with AsyncSessionLocal() as db:
        assert await Gallery_Service.services_gallery_sweep(db) == 0

    assert await listing_ids() == sorted(kept)


# 배포 줄이 아예 없는 목록도 지운다 (FK 를 끄고 만든 옛 줄)
@pytest.mark.asyncio
async def test_sweep_removes_listing_whose_deploy_row_missing(client):
    from sqlalchemy import text
    from shared.database import async_engine
    from features.gallery.services import Gallery_Service

    a, _=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)
    await feedback_make(g_l_id, a)

    async with async_engine.connect() as conn:
        await conn.execute(text("PRAGMA foreign_keys=OFF"))
        await conn.execute(text("DELETE FROM deploys WHERE d_id=:d"), {"d": d_id})
        await conn.commit()

    async with AsyncSessionLocal() as db:
        assert await Gallery_Service.services_gallery_sweep(db) == 1

    assert await listing_ids() == []
    assert await feedback_ids() == []


# 계정 삭제 응답의 deleted.gallery 는 지운 목록+의견 수
@pytest.mark.asyncio
async def test_account_delete_includes_gallery_count(client):
    a, b=await users_make()
    a_listing=await listing_make(await deploy_make(a, status="stopped"), a)
    b_listing=await listing_make(await deploy_make(b), b)
    await feedback_make(a_listing, b)
    await feedback_make(b_listing, a)

    response=await client.request("DELETE", "/api/me", json={"confirm": True}, headers=auth_header(a))

    assert response.status_code == 200, response.text
    assert response.json()["deleted"]["gallery"] == 1 + 2
    assert await listing_ids() == [b_listing]
    assert await feedback_ids() == []


# 살아 있는 배포가 있어 409 로 막히면 갤러리 기록은 그대로 남는다
@pytest.mark.asyncio
async def test_account_delete_rolls_back_gallery_rows_when_live_deploy_blocks(client):
    a, b=await users_make()
    live=await deploy_make(a, status="running")
    a_listing=await listing_make(live, a)
    b_listing=await listing_make(await deploy_make(b), b)
    await feedback_make(a_listing, b)
    await feedback_make(b_listing, a)

    response=await client.request("DELETE", "/api/me", json={"confirm": True}, headers=auth_header(a))

    assert response.status_code == 409, response.text
    assert await listing_ids() == sorted([a_listing, b_listing])
    assert len(await feedback_ids()) == 2


# 시작 때 청소가 실패해도 서버 시작은 막지 않는다 (경고만 남긴다)
@pytest.mark.asyncio
async def test_startup_sweep_failure_only_warns(client, monkeypatch, caplog):
    import main
    from features.gallery.services import Gallery_Service

    async def boom(db):
        raise RuntimeError("청소 실패")

    monkeypatch.setattr(Gallery_Service, "services_gallery_sweep", staticmethod(boom))

    with caplog.at_level("WARNING"):
        await main.main_gallery_sweep()

    assert "갤러리 청소 실패" in caplog.text


# 시작 때 청소가 성공하면 죽은 배포의 목록이 사라진다
@pytest.mark.asyncio
async def test_startup_sweep_removes_dead_listing(client):
    import main

    a, _=await users_make()
    await listing_make(await deploy_make(a, status="deleted"), a)

    await main.main_gallery_sweep()

    assert await listing_ids() == []
