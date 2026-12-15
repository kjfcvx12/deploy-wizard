import json
from datetime import timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, deploy_set, listing_make, users_make, feedback_make


# 내 데이터 내려받기(분당 1회, 남의 정보 없음)·로그인 기기 목록과 끊기 (사용자 A, B)


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app
    from features.auth import services as auth_services

    monkeypatch.setattr(settings, "auth_enabled", True)
    auth_services.EXPORT_LAST.clear()
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 로그인 한 번 = 리프레시 계열 하나를 바로 만든다 - 반환: (family_id, 원문)
async def session_make(u_id:int, family_id:str, user_agent:str|None=None, platform:str="web") -> tuple[str, str]:
    from features.auth.services import Auth_Service

    async with AsyncSessionLocal() as db:
        _, raw=await Auth_Service.services_auth_refresh_issue(db, u_id, family_id, platform, Auth_Service.services_auth_now(), Auth_Service.services_auth_device_label(user_agent))
        await db.commit()

    return family_id, raw


# 기기 이름 - UA 를 짧게, 모르면 None
def test_device_label_summary():
    from features.auth.services import Auth_Service

    label=Auth_Service.services_auth_device_label
    assert label("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36") == "Chrome · Windows"
    assert label("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120.0 Safari/537.36 Edg/120.0") == "Edge · Windows"
    assert label("okhttp/4.9.2") == "앱"
    assert label("Mozilla/5.0 (Linux; Android 14) AppleWebKit Chrome/120 Mobile Safari/537.36") == "Chrome · Android"
    assert label("") is None and label(None) is None and label("curl/8") is None
    assert len(label("Chrome " + "x" * 500 + " Windows")) <= 60


# 기기 목록 - 내 살아 있는 계열만, 기기 이름·마지막 사용 시각, IP·토큰·해시는 없다. 폐기된 것은 빠진다
@pytest.mark.asyncio
async def test_sessions_list_own_only_without_secrets(client):
    a, b=await users_make()
    f1, raw1=await session_make(a, "f" * 32, "Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537")
    await session_make(a, "e" * 32, None, "android")
    await session_make(b, "d" * 32, "Mozilla/5.0 (Macintosh) Safari/605")

    response=await client.get("/api/me/sessions", headers=auth_header(a))
    assert response.status_code == 200
    rows=response.json()
    assert {r["id"] for r in rows} == {"f" * 32, "e" * 32}
    assert {r["id"]: r["device"] for r in rows} == {"f" * 32: "Chrome · Windows", "e" * 32: "알 수 없는 기기"}
    assert all(set(r) == {"id", "device", "platform", "last_used_at"} for r in rows)
    assert raw1 not in response.text and "token" not in response.text.lower()

    assert (await client.get("/api/me/sessions")).status_code == 401


# 기기 끊기 - 내 것은 폐기되어 목록에서 빠지고 그 토큰으로 갱신이 안 된다, 남의 것·없는 것은 404
@pytest.mark.asyncio
async def test_sessions_revoke_own_only(client):
    a, b=await users_make()
    fa, raw_a=await session_make(a, "a" * 32)
    fb, raw_b=await session_make(b, "b" * 32)

    assert (await client.delete(f"/api/me/sessions/{fb}", headers=auth_header(a))).status_code == 404
    assert (await client.delete("/api/me/sessions/nope", headers=auth_header(a))).status_code == 404
    assert len((await client.get("/api/me/sessions", headers=auth_header(b))).json()) == 1

    assert (await client.delete(f"/api/me/sessions/{fa}", headers=auth_header(a))).status_code == 200
    assert (await client.get("/api/me/sessions", headers=auth_header(a))).json() == []
    assert (await client.post("/api/auth/refresh", json={"refresh_token": raw_a})).status_code == 401
    assert (await client.delete(f"/api/me/sessions/{fa}", headers=auth_header(a))).status_code == 404


# 로그인(UA)이 기기 이름으로 저장되고 갱신해도 이어진다
@pytest.mark.asyncio
async def test_refresh_keeps_device_label(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_allowed_emails", "a@example.com,b@example.com")
    a, _=await users_make()
    _, raw=await session_make(a, "c" * 32, "Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537")

    response=await client.post("/api/auth/refresh", json={"refresh_token": raw})
    assert response.status_code == 200
    rows=(await client.get("/api/me/sessions", headers=auth_header(a))).json()
    assert len(rows) == 1 and rows[0]["device"] == "Chrome · Windows"


# 내려받기 - 파일 이름·내 데이터만, 남의 이메일·별명·토큰·AWS 값 없음, 의견 작성자 포함 남의 개인정보 없음
@pytest.mark.asyncio
async def test_export_only_my_data(client):
    from features.gallery.models import Gallery_Like

    a, b=await users_make()
    d_a=await deploy_make(a)
    await deploy_set(d_a, image_uri="123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/x:1", service_arn="arn:aws:ecs:x", language="python")
    g_a=await listing_make(d_a, a, "내 서비스", "내 소개")
    d_b=await deploy_make(b)
    await deploy_set(d_b, repo_url="https://github.com/other/secret-repo")
    g_b=await listing_make(d_b, b, "남의 서비스", "남의 소개")
    await feedback_make(g_a, b, "남이 내 글에 쓴 의견 BBB")
    await feedback_make(g_b, a, "내가 남의 글에 쓴 의견")
    await session_make(a, "a" * 32)
    async with AsyncSessionLocal() as db:
        db.add(Gallery_Like(g_l_id=g_b, u_id=a))
        db.add(Gallery_Like(g_l_id=g_a, u_id=b))
        await db.commit()
    await client.put("/api/me/nick", json={"nick": "내별명"}, headers=auth_header(a))
    await client.put("/api/me/nick", json={"nick": "남별명"}, headers=auth_header(b))

    response=await client.get("/api/me/export", headers=auth_header(a))
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith('attachment; filename="deploy-wizard-export-') and response.headers["content-disposition"].endswith('.json"')
    data=json.loads(response.text)

    assert data["user"]["nick"] == "내별명"
    assert [d["d_id"] for d in data["deploys"]] == [d_a]
    assert [x["g_l_id"] for x in data["gallery"]["listings"]] == [g_a]
    assert [x["body"] for x in data["gallery"]["feedbacks"]] == ["내가 남의 글에 쓴 의견"]
    assert [x["g_l_id"] for x in data["gallery"]["likes"]] == [g_b]
    assert data["gallery"]["listings"][0]["like_count"] == 1

    text=response.text
    for forbidden in ("b@example.com", "a@example.com", "남별명", "BBB", "secret-repo", "남의 서비스", "dkr.ecr", "arn:aws", "token_hash", "dwr_", "refresh", "SECRET", "password"):
        assert forbidden not in text, forbidden

    assert (await client.get("/api/me/export")).status_code == 401


# 내려받기는 사용자당 1분에 한 번 - 429 와 Retry-After, 다른 사용자는 영향 없고 1분 뒤에는 다시 된다
@pytest.mark.asyncio
async def test_export_rate_limited_per_user(client, monkeypatch):
    from features.auth.services import Auth_Service

    a, b=await users_make()
    clock={"now": Auth_Service.services_auth_now()}
    monkeypatch.setattr(Auth_Service, "services_auth_now", staticmethod(lambda: clock["now"]))

    assert (await client.get("/api/me/export", headers=auth_header(a))).status_code == 200
    again=await client.get("/api/me/export", headers=auth_header(a))
    assert again.status_code == 429 and int(again.headers["retry-after"]) >= 1
    assert (await client.get("/api/me/export", headers=auth_header(b))).status_code == 200

    clock["now"]+=timedelta(seconds=61)
    assert (await client.get("/api/me/export", headers=auth_header(a))).status_code == 200
