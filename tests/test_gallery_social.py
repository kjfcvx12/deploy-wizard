import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, func

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, users_make, extra_users, scene_make, listing_set, rows_count


# 갤러리 별명·좋아요·접속자수·검색·정렬 (사용자 A 가 주인, B 가 방문자)


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 한 줄 목록을 더 만든다 - 반환: g_l_id
async def more_listing(u_id:int, title:str="제목", description:str="소개") -> int:
    d_id=await deploy_make(u_id)
    return await listing_make(d_id, u_id, title, description)


# 별명 - 처음엔 자동, 고치면 반영, 비우면 자동으로 돌아간다
@pytest.mark.asyncio
async def test_nick_default_set_reset(client):
    a, b=await users_make()
    first=(await client.get("/api/me/nick", headers=auth_header(a))).json()
    assert first["is_custom"] is False and first["nick"].startswith("익명-")
    assert (await client.get("/api/me/nick", headers=auth_header(a))).json()["nick"] == first["nick"]
    assert (await client.get("/api/me/nick", headers=auth_header(b))).json()["nick"] != first["nick"]

    response=await client.put("/api/me/nick", json={"nick": "  별빛  "}, headers=auth_header(a))
    assert response.status_code == 200 and response.json() == {"nick": "별빛", "is_custom": True}

    response=await client.put("/api/me/nick", json={"nick": None}, headers=auth_header(a))
    assert response.json() == first


# 별명 검사 - 길이·이메일·토큰 모양은 거절
@pytest.mark.asyncio
async def test_nick_rejects_bad_values(client):
    a, _=await users_make()

    for bad in ("a", "가" * 21, "me@example.com", "ghp_" + "a" * 30, "https://x.io", "a\nb"):
        response=await client.put("/api/me/nick", json={"nick": bad}, headers=auth_header(a))
        assert response.status_code == 400, bad

    assert (await client.get("/api/me/nick")).status_code == 401


# 카드·상세·의견에 별명이 나온다 (author_label 규칙은 그대로)
@pytest.mark.asyncio
async def test_nick_shown_in_card_and_feedback(client):
    a, b, _d, g_l_id=await scene_make()
    await client.put("/api/me/nick", json={"nick": "주인장"}, headers=auth_header(a))
    await client.post(f"/api/gallery/{g_l_id}/feedbacks", json={"kind": "comment", "body": "hi"}, headers=auth_header(b))

    card=(await client.get("/api/gallery")).json()[0]
    assert card["author_nick"] == "주인장" and card["like_count"] == 0 and card["view_count"] == 0 and card["liked_by_me"] is False
    detail=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert detail["feedbacks"][0]["author_label"] == "사용자 1"
    assert detail["feedbacks"][0]["author_nick"].startswith("익명-")
    assert "@" not in str(detail["feedbacks"])


# 좋아요 - 토글, 연타해도 1표 이하, 본인 글 409, 숨김 404, 로그인 필요
@pytest.mark.asyncio
async def test_like_toggle_and_rules(client):
    a, b, _d, g_l_id=await scene_make()
    path=f"/api/gallery/{g_l_id}/like"

    assert (await client.post(path)).status_code == 401
    assert (await client.post(path, headers=auth_header(a))).status_code == 409

    response=await client.post(path, headers=auth_header(b))
    assert response.json() == {"liked": True, "like_count": 1}
    assert (await client.get("/api/gallery", headers=auth_header(b))).json()[0]["liked_by_me"] is True
    assert (await client.get("/api/gallery")).json()[0]["liked_by_me"] is False
    assert (await client.post(path, headers=auth_header(b))).json() == {"liked": False, "like_count": 0}

    await client.post(path, headers=auth_header(b))
    assert (await client.get(f"/api/gallery/{g_l_id}")).json()["like_count"] == 1

    await listing_set(g_l_id, hidden_at=__import__("datetime").datetime(2026, 1, 1))
    assert (await client.post(path, headers=auth_header(b))).status_code == 404
    assert (await client.post("/api/gallery/999/like", headers=auth_header(b))).status_code == 404


# 접속자 - 같은 사람 하루 1회, 다른 브라우저는 따로, 주인 제외, 숨김 404, 다음 날 다시
@pytest.mark.asyncio
async def test_view_once_per_day_per_viewer(client, monkeypatch):
    from features.gallery.services import Gallery_Service
    from features.gallery.models import Gallery_View
    from datetime import datetime

    a, b, _d, g_l_id=await scene_make()
    day={"now": datetime(2026, 12, 16, 9, 0)}
    monkeypatch.setattr(Gallery_Service, "services_gallery_now", staticmethod(lambda: day["now"]))
    path=f"/api/gallery/{g_l_id}"

    for _ in range(3):
        assert (await client.get(path, headers={"user-agent": "ua1"})).json()["view_count"] == 1
    assert (await client.get(path, headers={"user-agent": "ua2"})).json()["view_count"] == 2
    assert (await client.get(path, headers=auth_header(b))).json()["view_count"] == 3
    assert (await client.get(path, headers=auth_header(b))).json()["view_count"] == 3
    assert (await client.get(path, headers=auth_header(a))).json()["view_count"] == 3

    day["now"]=datetime(2026, 12, 17, 9, 0)
    assert (await client.get(path, headers={"user-agent": "ua1"})).json()["view_count"] == 4

    async with AsyncSessionLocal() as db:
        hashes=(await db.execute(select(Gallery_View.viewer_hash))).scalars().all()
    assert all(len(h) == 64 and "127.0.0.1" not in h for h in hashes)

    await listing_set(g_l_id, hidden_at=day["now"])
    assert (await client.get(path)).status_code == 404
    assert await rows_count(Gallery_View) == 4


# 정렬 3종 - 동점은 최신순, 목록 밖 값은 400
@pytest.mark.asyncio
async def test_sort_likes_views_latest(client):
    a, b=await users_make()
    c, d=await extra_users("c@example.com", "d@example.com")
    first=await more_listing(a, "첫째")
    second=await more_listing(a, "둘째")
    third=await more_listing(a, "셋째")

    for u_id in (b, c, d):
        await client.post(f"/api/gallery/{first}/like", headers=auth_header(u_id))
    await client.post(f"/api/gallery/{second}/like", headers=auth_header(b))
    for ua in ("1", "2"):
        await client.get(f"/api/gallery/{second}", headers={"user-agent": ua})
    await client.get(f"/api/gallery/{third}", headers={"user-agent": "1"})

    async def ids(query):
        return [card["g_l_id"] for card in (await client.get("/api/gallery" + query)).json()]

    assert await ids("") == [third, second, first]
    assert await ids("?sort=latest") == [third, second, first]
    assert await ids("?sort=likes") == [first, second, third]
    assert await ids("?sort=views") == [second, third, first]
    assert await ids("?sort=likes&offset=1") == [second, third]
    assert (await client.get("/api/gallery?sort=popular")).status_code == 400
    assert (await client.get("/api/gallery?sort=likes;drop")).status_code == 400


# 검색 - 제목·소개, 대소문자 무시, %·_ 는 글자 그대로, 빈 값은 전체, 너무 길면 422
@pytest.mark.asyncio
async def test_search(client):
    a, _=await users_make()
    plain=await more_listing(a, "Hello Shop", "쇼핑몰")
    pct=await more_listing(a, "100% 할인", "행사")
    under=await more_listing(a, "a_b", "밑줄")
    desc=await more_listing(a, "블로그", "여행 기록")

    async def ids(query):
        response=await client.get("/api/gallery", params={"q": query})
        assert response.status_code == 200
        return sorted(card["g_l_id"] for card in response.json())

    assert await ids("hello") == [plain]
    assert await ids("여행") == [desc]
    assert await ids("%") == [pct]
    assert await ids("_") == [under]
    assert await ids("\\") == []
    assert await ids("x' OR '1'='1") == []
    assert await ids("") == sorted([plain, pct, under, desc])
    assert await ids("   ") == sorted([plain, pct, under, desc])
    assert (await client.get("/api/gallery", params={"q": "가" * 61})).status_code == 422
