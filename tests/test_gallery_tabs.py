import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, deploy_set, listing_make, listing_set, users_make, feedback_make


# 갤러리 탭(전체·내 글·좋아요한 글)·언어/상태 필터·내 글 통계 (사용자 A 가 주인, B 가 방문자)


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 글 하나 - 반환: (d_id, g_l_id)
async def post_make(u_id:int, title:str="제목", language:str|None=None, status:str="running") -> tuple[int, int]:
    d_id=await deploy_make(u_id, status=status)
    if language:
        await deploy_set(d_id, language=language)
    return d_id, await listing_make(d_id, u_id, title)


# 좋아요 줄을 바로 넣는다
async def like_add(g_l_id:int, u_id:int) -> None:
    from features.gallery.models import Gallery_Like

    async with AsyncSessionLocal() as db:
        db.add(Gallery_Like(g_l_id=g_l_id, u_id=u_id))
        await db.commit()


# 접속 줄을 바로 넣는다
async def view_add(g_l_id:int, count:int) -> None:
    from features.gallery.models import Gallery_View

    async with AsyncSessionLocal() as db:
        for i in range(count):
            db.add(Gallery_View(g_l_id=g_l_id, viewer_hash=f"h{i}", day="2026-12-16"))
        await db.commit()


# scope=mine 은 숨김 포함 내 글만, 공개 목록에는 숨김이 안 나온다
@pytest.mark.asyncio
async def test_scope_mine_includes_hidden_public_does_not(client):
    from datetime import datetime

    a, b=await users_make()
    _, g1=await post_make(a, "보임")
    _, g2=await post_make(a, "숨김")
    _, g3=await post_make(b, "남의 글")
    await listing_set(g2, hidden_at=datetime(2026, 12, 1))

    mine=(await client.get("/api/gallery?scope=mine", headers=auth_header(a))).json()
    assert [c["g_l_id"] for c in mine] == [g2, g1]
    assert {c["g_l_id"]: c["hidden"] for c in mine} == {g1: False, g2: True}

    public=(await client.get("/api/gallery", headers=auth_header(a))).json()
    assert [c["g_l_id"] for c in public] == [g3, g1]
    assert all(c["hidden"] is False for c in public)


# scope=liked 는 좋아요한 글만, 글이 내려가거나 숨겨지면 빠진다 (404 가 아니다)
@pytest.mark.asyncio
async def test_scope_liked_drops_gone_and_hidden(client):
    from datetime import datetime

    a, b=await users_make()
    d1, g1=await post_make(a, "그대로")
    d2, g2=await post_make(a, "내려감")
    _, g3=await post_make(a, "숨김")
    _, g4=await post_make(a, "안 누름")
    for g in (g1, g2, g3):
        await like_add(g, b)

    assert [c["g_l_id"] for c in (await client.get("/api/gallery?scope=liked", headers=auth_header(b))).json()] == [g3, g2, g1]

    await deploy_set(d2, status="deleted")
    await listing_set(g3, hidden_at=datetime(2026, 12, 1))
    response=await client.get("/api/gallery?scope=liked", headers=auth_header(b))
    assert response.status_code == 200
    cards=response.json()
    assert [c["g_l_id"] for c in cards] == [g1] and cards[0]["liked_by_me"] is True


# mine·liked 는 로그인 필요 (없으면 401), 모르는 scope·language·state 는 400
@pytest.mark.asyncio
async def test_scope_needs_login_and_values_checked(client):
    a, _=await users_make()
    await post_make(a)

    assert (await client.get("/api/gallery?scope=mine")).status_code == 401
    assert (await client.get("/api/gallery?scope=liked")).status_code == 401
    assert (await client.get("/api/gallery?scope=all")).status_code == 200
    assert (await client.get("/api/gallery?scope=zzz", headers=auth_header(a))).status_code == 400
    assert (await client.get("/api/gallery?language=cobol")).status_code == 400
    assert (await client.get("/api/gallery?state=weird")).status_code == 400


# 언어·상태 필터와 정렬·검색 조합, 빈 결과는 오류가 아니다
@pytest.mark.asyncio
async def test_filters_combine_and_empty_is_ok(client):
    a, _=await users_make()
    _, g1=await post_make(a, "파이썬 앱", "python")
    _, g2=await post_make(a, "노드 앱", "node")
    _, g3=await post_make(a, "파이썬 멈춤", "python", status="stopped")

    ids=lambda r: [c["g_l_id"] for c in r.json()]
    assert ids(await client.get("/api/gallery?language=python")) == [g3, g1]
    assert ids(await client.get("/api/gallery?language=python&state=running")) == [g1]
    assert ids(await client.get("/api/gallery?state=stopped")) == [g3]
    assert ids(await client.get("/api/gallery?language=python&q=멈춤")) == [g3]
    assert ids(await client.get("/api/gallery?language=python&sort=likes")) == [g3, g1]
    assert ids(await client.get("/api/gallery?scope=mine&language=node", headers=auth_header(a))) == [g2]

    empty=await client.get("/api/gallery?language=go")
    assert empty.status_code == 200 and empty.json() == []


# 통계 - 글별 수가 목록 카드의 수와 같고 합계가 맞다, 숨김도 표시하고 남의 글은 없다
@pytest.mark.asyncio
async def test_stats_match_cards(client):
    from datetime import datetime

    a, b=await users_make()
    _, g1=await post_make(a, "첫째")
    _, g2=await post_make(a, "둘째")
    _, g3=await post_make(b, "남의 글")
    await like_add(g1, b)
    await like_add(g3, a)
    await view_add(g1, 3)
    await view_add(g3, 5)
    await feedback_make(g1, b, "보이는 의견")
    await feedback_make(g1, b, "숨긴 의견", status="hidden")
    await listing_set(g2, hidden_at=datetime(2026, 12, 1))

    stats=(await client.get("/api/me/gallery/stats", headers=auth_header(a))).json()
    items={i["g_l_id"]: i for i in stats["items"]}
    assert set(items) == {g1, g2} and items[g2]["hidden"] is True and items[g1]["hidden"] is False
    assert stats["total"] == {"listings": 2, "like_count": 1, "view_count": 3, "feedback_count": 1}

    card=(await client.get("/api/gallery?scope=mine", headers=auth_header(a))).json()
    card={c["g_l_id"]: c for c in card}
    for g_l_id, item in items.items():
        for key in ("like_count", "view_count", "feedback_count"):
            assert card[g_l_id][key] == item[key]

    assert (await client.get("/api/me/gallery/stats")).status_code == 401
    assert (await client.get("/api/me/gallery/stats", headers=auth_header(b))).json()["total"]["listings"] == 1
