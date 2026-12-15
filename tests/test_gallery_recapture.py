import pytest
import pytest_asyncio
from datetime import datetime, timedelta
from httpx import AsyncClient, ASGITransport

from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, scene_make, listing_set, deploy_set, listing_row, clock_fix


# 화면 다시 찍기 - 주인만, 숨김·꺼짐·실행 중 아님 409, 목록당 1분에 한 번 (사용자 A 가 주인, B 가 방문자)


@pytest_asyncio.fixture
async def client(monkeypatch, tmp_path):
    from main import app
    from features.gallery import services

    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "screenshot_enabled", True)
    monkeypatch.setattr(settings, "gallery_dir", str(tmp_path), raising=False)
    services.GALLERY_RECAPTURE_LAST.clear()
    await db_reset()

    # 캡처는 시험에서 돌리지 않는다 - 백그라운드 본작업을 기록만 하는 것으로 바꾼다
    calls=[]
    real_redo=services.Gallery_Service.services_gallery_screenshot_redo

    async def fake_redo(g_l_id):
        calls.append(g_l_id)

    monkeypatch.setattr(services.Gallery_Service, "services_gallery_screenshot_redo", staticmethod(fake_redo))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.calls=calls
        c.real_redo=real_redo
        yield c


# 주인이 누르면 202 와 백그라운드 캡처 시작
@pytest.mark.asyncio
async def test_owner_starts_recapture(client):
    a, _b, _d, g_l_id=await scene_make()
    response=await client.post(f"/api/gallery/{g_l_id}/recapture", headers=auth_header(a))
    assert response.status_code == 202
    assert "다시 찍고" in response.json()["message"]
    assert client.calls == [g_l_id]


# 주인 아님 403, 로그인 없음 401, 없는 목록 404, 숨김 409
@pytest.mark.asyncio
async def test_owner_only_and_hidden(client):
    a, b, _d, g_l_id=await scene_make()
    path=f"/api/gallery/{g_l_id}/recapture"

    assert (await client.post(path)).status_code == 401
    assert (await client.post(path, headers=auth_header(b))).status_code == 403
    assert (await client.post("/api/gallery/999/recapture", headers=auth_header(a))).status_code == 404

    await listing_set(g_l_id, hidden_at=datetime(2026, 1, 1))
    assert (await client.post(path, headers=auth_header(a))).status_code == 409
    assert client.calls == []


# 캡처가 꺼진 서버는 409 안내, 실행 중이 아니어도 409
@pytest.mark.asyncio
async def test_disabled_and_not_running(client, monkeypatch):
    a, _b, d_id, g_l_id=await scene_make()
    path=f"/api/gallery/{g_l_id}/recapture"

    monkeypatch.setattr(settings, "screenshot_enabled", False)
    response=await client.post(path, headers=auth_header(a))
    assert response.status_code == 409 and "직접 올려" in response.json()["detail"]

    monkeypatch.setattr(settings, "screenshot_enabled", True)
    await deploy_set(d_id, status="stopped")
    response=await client.post(path, headers=auth_header(a))
    assert response.status_code == 409 and "실행 중" in response.json()["detail"]
    assert client.calls == []


# 분당 1회 - 1분 안 두 번째는 429 와 Retry-After, 1분 뒤엔 다시, 실패한 요청은 시간을 쓰지 않는다
@pytest.mark.asyncio
async def test_rate_limit_one_per_minute(client, monkeypatch):
    a, _b, _d, g_l_id=await scene_make()
    clock=clock_fix(monkeypatch)
    path=f"/api/gallery/{g_l_id}/recapture"

    assert (await client.post(path, headers=auth_header(a))).status_code == 202
    clock["now"]+=timedelta(seconds=20)
    response=await client.post(path, headers=auth_header(a))
    assert response.status_code == 429
    assert response.headers["retry-after"] == "40"
    assert "40초" in response.json()["detail"]

    clock["now"]+=timedelta(seconds=41)
    assert (await client.post(path, headers=auth_header(a))).status_code == 202
    assert client.calls == [g_l_id, g_l_id]


# 본작업 - 찍기에 성공하면 화면 파일이 새 이름으로 바뀌고, 실패하면 이전 화면을 그대로 둔다
@pytest.mark.asyncio
async def test_redo_replaces_only_on_success(client, monkeypatch, tmp_path):
    from features.gallery import services

    _a, _b, _d, g_l_id=await scene_make()
    old=tmp_path / f"{g_l_id}.webp"
    old.write_bytes(b"old")
    await listing_set(g_l_id, screenshot_path=old.name)

    monkeypatch.setattr(services.screenshot, "screenshot_capture", lambda url, out_path: False)
    await client.real_redo(g_l_id)
    assert (await listing_row(g_l_id)).screenshot_path == old.name and old.exists()

    def fake_capture(url, out_path):
        out_path.write_bytes(b"new")
        return True

    monkeypatch.setattr(services.screenshot, "screenshot_capture", fake_capture)
    await client.real_redo(g_l_id)
    assert (await listing_row(g_l_id)).screenshot_path == f"{g_l_id}.png"
    assert (tmp_path / f"{g_l_id}.png").exists() and not old.exists()
