from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from shared.database import AsyncSessionLocal

from features.gallery.crud import Gallery_Crud
from features.gallery.models import Gallery_Listing, Feedback, Feedback_Report, Listing_Report, Gallery_Block

from auth_helpers import make_user
from gallery_helpers import db_reset, deploy_make, listing_make, feedback_make


@pytest_asyncio.fixture(autouse=True)
async def fresh_db():
    await db_reset()


# 사용자 N 명과 각자 배포 하나 - 반환: [(u_id, d_id)]
async def owners_make(count:int) -> list[tuple[int, int]]:
    result=[]

    async with AsyncSessionLocal() as db:
        u_ids=[await make_user(db, f"owner{i}@example.com") for i in range(count)]

    for u_id in u_ids:
        result.append((u_id, await deploy_make(u_id)))

    return result


async def table_count(model) -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.mark.asyncio
async def test_listing_d_id_unique():
    (u_id, d_id), = await owners_make(1)
    await listing_make(d_id, u_id)

    with pytest.raises(IntegrityError):
        await listing_make(d_id, u_id, title="두번째")


@pytest.mark.asyncio
async def test_report_unique_per_user():
    (u_id, d_id), = await owners_make(1)
    g_l_id=await listing_make(d_id, u_id)
    f_id=await feedback_make(g_l_id, u_id)

    async with AsyncSessionLocal() as db:
        assert await Gallery_Crud.crud_feedback_report_create(db, f_id, 99, "스팸") is True
        assert await Gallery_Crud.crud_feedback_report_create(db, f_id, 99, "또") is False
        assert await Gallery_Crud.crud_feedback_report_create(db, f_id, 100, None) is True
        assert await Gallery_Crud.crud_feedback_report_count(db, f_id) == 2

        assert await Gallery_Crud.crud_listing_report_create(db, g_l_id, 99, None) is True
        assert await Gallery_Crud.crud_listing_report_create(db, g_l_id, 99, "또") is False
        assert await Gallery_Crud.crud_listing_report_count(db, g_l_id) == 1
        await db.commit()


@pytest.mark.asyncio
async def test_listing_delete_removes_children():
    (u1, d1), (u2, d2) = await owners_make(2)
    g1=await listing_make(d1, u1)
    g2=await listing_make(d2, u2)
    parent=await feedback_make(g1, u2)
    await feedback_make(g1, u1, parent_id=parent)
    keep=await feedback_make(g2, u1)

    async with AsyncSessionLocal() as db:
        await Gallery_Crud.crud_feedback_report_create(db, parent, u1, None)
        await Gallery_Crud.crud_listing_report_create(db, g1, u2, None)
        await Gallery_Crud.crud_feedback_report_create(db, keep, u2, None)
        await db.commit()

    async with AsyncSessionLocal() as db:
        await Gallery_Crud.crud_listing_delete(db, g1)
        await db.commit()

    assert await table_count(Gallery_Listing) == 1
    assert await table_count(Feedback) == 1
    assert await table_count(Feedback_Report) == 1
    assert await table_count(Listing_Report) == 0


@pytest.mark.asyncio
async def test_feedback_count_visible_excludes_hidden():
    (u1, d1), (u2, d2) = await owners_make(2)
    g1=await listing_make(d1, u1)
    g2=await listing_make(d2, u2)
    top=await feedback_make(g1, u2)
    await feedback_make(g1, u2, status="hidden")
    await feedback_make(g1, u1, parent_id=top)

    async with AsyncSessionLocal() as db:
        counts=await Gallery_Crud.crud_feedback_count_visible(db, [g1, g2])

    assert counts[g1] == 2
    assert counts.get(g2, 0) == 0

    async with AsyncSessionLocal() as db:
        assert await Gallery_Crud.crud_feedback_count_visible(db, []) == {}


@pytest.mark.asyncio
async def test_forget_user_removes_everything():
    (u1, d1), (u2, d2) = await owners_make(2)
    g1=await listing_make(d1, u1)
    g2=await listing_make(d2, u2)
    mine_on_g2=await feedback_make(g2, u1)
    await feedback_make(g1, u2)
    reply=await feedback_make(g2, u2, parent_id=mine_on_g2)
    other=await feedback_make(g2, u2)

    async with AsyncSessionLocal() as db:
        await Gallery_Crud.crud_feedback_report_create(db, other, u1, None)
        await Gallery_Crud.crud_feedback_report_create(db, mine_on_g2, u2, None)
        await Gallery_Crud.crud_listing_report_create(db, g2, u1, None)
        await Gallery_Crud.crud_block_create(db, u1, "시험")
        await Gallery_Crud.crud_block_create(db, u2, "다른 사람")
        await db.commit()

    async with AsyncSessionLocal() as db:
        result=await Gallery_Crud.crud_forget_user(db, u1)
        await db.commit()

    assert result["listings"] == 1
    assert result["feedbacks"] >= 3
    assert result["blocks"] == 1

    async with AsyncSessionLocal() as db:
        assert await Gallery_Crud.crud_listing_get_by_g_l_id(db, g1) is None
        assert await Gallery_Crud.crud_listing_get_by_g_l_id(db, g2) is not None
        assert await Gallery_Crud.crud_block_get(db, u1) is None
        assert await Gallery_Crud.crud_block_get(db, u2) is not None
        left=await Gallery_Crud.crud_feedback_list_by_listing(db, g2)

    # 내가 쓴 의견과 거기 달린 답글은 사라지고 남이 쓴 의견만 남는다
    assert [item.f_id for item in left] == [other]
    assert reply not in [item.f_id for item in left]
    assert await table_count(Feedback_Report) == 0
    assert await table_count(Listing_Report) == 0


@pytest.mark.asyncio
async def test_list_before_cursor_descending():
    owners=await owners_make(4)
    ids=[await listing_make(d_id, u_id) for u_id, d_id in owners]

    async with AsyncSessionLocal() as db:
        first=await Gallery_Crud.crud_listing_list(db, None, 20)
        assert [item.g_l_id for item in first] == sorted(ids, reverse=True)

        page=await Gallery_Crud.crud_listing_list(db, ids[2], 20)
        assert [item.g_l_id for item in page] == [ids[1], ids[0]]

        limited=await Gallery_Crud.crud_listing_list(db, None, 2)
        assert [item.g_l_id for item in limited] == [ids[3], ids[2]]


@pytest.mark.asyncio
async def test_hidden_listing_not_listed():
    owners=await owners_make(2)
    shown=await listing_make(owners[0][1], owners[0][0])
    hidden=await listing_make(owners[1][1], owners[1][0])

    async with AsyncSessionLocal() as db:
        db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, hidden)
        await Gallery_Crud.crud_listing_update(db, db_listing, {"hidden_at": datetime.utcnow()})
        await db.commit()

    async with AsyncSessionLocal() as db:
        items=await Gallery_Crud.crud_listing_list(db, None, 20)

    assert [item.g_l_id for item in items] == [shown]


@pytest.mark.asyncio
async def test_feedback_counts_by_period():
    (u1, d1), (u2, d2) = await owners_make(2)
    g1=await listing_make(d1, u1)
    g2=await listing_make(d2, u2)
    await feedback_make(g1, u2)
    await feedback_make(g1, u2)
    await feedback_make(g2, u2)

    since=datetime.utcnow() - timedelta(minutes=1)
    future=datetime.utcnow() + timedelta(minutes=5)

    async with AsyncSessionLocal() as db:
        assert await Gallery_Crud.crud_feedback_count_since(db, u2, since) == 3
        assert await Gallery_Crud.crud_feedback_count_since(db, u2, future) == 0
        assert await Gallery_Crud.crud_feedback_count_since(db, u1, since) == 0
        assert await Gallery_Crud.crud_feedback_count_recent_in_listing(db, u2, g1, since) == 2
        assert await Gallery_Crud.crud_feedback_count_recent_in_listing(db, u2, g1, future) == 0


@pytest.mark.asyncio
async def test_feedback_crud_and_block():
    (u1, d1), = await owners_make(1)
    g1=await listing_make(d1, u1)

    async with AsyncSessionLocal() as db:
        created=await Gallery_Crud.crud_feedback_create(db, {"g_l_id": g1, "u_id": u1, "kind": "suggestion", "body": "제안"})
        assert created.status == "visible" and created.f_id is not None
        got=await Gallery_Crud.crud_feedback_get(db, created.f_id)
        await Gallery_Crud.crud_feedback_set_status(db, got, "hidden")
        await db.commit()

    async with AsyncSessionLocal() as db:
        items=await Gallery_Crud.crud_feedback_list_by_listing(db, g1)
        assert [item.status for item in items] == ["hidden"]

        assert await Gallery_Crud.crud_block_get(db, u1) is None
        await Gallery_Crud.crud_block_create(db, u1, None)
        assert await Gallery_Crud.crud_block_get(db, u1) is not None
        assert await Gallery_Crud.crud_block_delete(db, u1) is True
        assert await Gallery_Crud.crud_block_delete(db, u1) is False
        await db.commit()
