import io

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from PIL import Image

from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, users_make, listing_set, listing_row

from features.gallery.screenshot import screenshot_validate_upload


# M11 직접 올리기와 화면 읽기

# 시험용 이미지 바이트
def image_bytes(fmt:str="PNG", size=(40, 30), **save_kwargs) -> bytes:
    buffer=io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buffer, fmt, **save_kwargs)
    return buffer.getvalue()


@pytest_asyncio.fixture
async def client(monkeypatch, tmp_path):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "gallery_dir", str(tmp_path / "gallery"))
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 사용자 A(주인)의 목록 하나 - (a, b, g_l_id)
async def scene():
    a, b=await users_make()
    d_id=await deploy_make(a)
    return a, b, await listing_make(d_id, a)


# 올리기 - 본문은 이미지 바이트
async def upload(client, g_l_id:int, u_id:int, data:bytes):
    return await client.put(f"/api/gallery/{g_l_id}/screenshot", content=data, headers={**auth_header(u_id), "Content-Type": "application/octet-stream"})


# 확장자만 이미지인 글은 거절
def test_upload_rejects_non_image_with_image_extension():
    for data in (b"<html>not an image</html>", b"GIF89a....", b"", b"\x89PNG\r\n\x1a\n" + b"garbage"):
        with pytest.raises(ValueError):
            screenshot_validate_upload(data)


# 1MB 넘으면 거절
def test_upload_rejects_over_1mb():
    big=image_bytes("PNG") + b"\0" * (1024 * 1024)
    with pytest.raises(ValueError):
        screenshot_validate_upload(big)


# 허용 종류 셋은 WebP 로 다시 인코딩된다
@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_upload_reencodes_to_webp(fmt):
    out=screenshot_validate_upload(image_bytes(fmt))
    assert out[:4] == b"RIFF" and out[8:12] == b"WEBP"
    assert Image.open(io.BytesIO(out)).size == (40, 30)


# EXIF 메타데이터가 사라진다
def test_upload_strips_metadata():
    exif=Image.Exif()
    exif[0x010E]="SECRET-DESCRIPTION"
    exif[0x013B]="author-name"
    source=image_bytes("JPEG", exif=exif)
    assert b"SECRET-DESCRIPTION" in source

    out=screenshot_validate_upload(source)
    assert b"SECRET-DESCRIPTION" not in out and b"author-name" not in out
    assert not Image.open(io.BytesIO(out)).getexif()


# 너무 큰 화소는 거절
def test_upload_rejects_huge_dimensions():
    with pytest.raises(ValueError):
        screenshot_validate_upload(image_bytes("PNG", size=(9000, 9000)))


# 주인만 올릴 수 있다
@pytest.mark.asyncio
async def test_upload_requires_owner(client):
    a, b, g_l_id=await scene()
    data=image_bytes()

    assert (await client.put(f"/api/gallery/{g_l_id}/screenshot", content=data)).status_code == 401
    assert (await upload(client, g_l_id, b, data)).status_code == 403
    assert (await upload(client, 9999, a, data)).status_code == 404
    assert (await upload(client, g_l_id, a, b"not an image")).status_code == 400
    assert (await upload(client, g_l_id, a, image_bytes() + b"\0" * (1024 * 1024))).status_code == 413

    response=await upload(client, g_l_id, a, data)
    assert response.status_code == 200
    assert response.json()["screenshot_url"].startswith(f"/api/gallery/{g_l_id}/screenshot")
    assert (await listing_row(g_l_id)).screenshot_path == f"{g_l_id}.webp"


# 올린 화면을 누구나 읽는다 (로그인 없이)
@pytest.mark.asyncio
async def test_get_screenshot_public_after_upload(client):
    a, _, g_l_id=await scene()
    await upload(client, g_l_id, a, image_bytes("JPEG"))

    response=await client.get(f"/api/gallery/{g_l_id}/screenshot")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content[:4] == b"RIFF"


# 화면이 없으면 404
@pytest.mark.asyncio
async def test_get_without_screenshot_404(client):
    _, _, g_l_id=await scene()
    assert (await client.get(f"/api/gallery/{g_l_id}/screenshot")).status_code == 404


# 숨김 목록과 올리지 않은 목록은 404
@pytest.mark.asyncio
async def test_get_hidden_listing_404(client):
    from datetime import datetime

    a, _, g_l_id=await scene()
    await upload(client, g_l_id, a, image_bytes())
    await listing_set(g_l_id, hidden_at=datetime(2026, 1, 1))

    assert (await client.get(f"/api/gallery/{g_l_id}/screenshot")).status_code == 404
    assert (await upload(client, g_l_id, a, image_bytes())).status_code == 409


# 카드·상세·내 상태에는 화면이 있을 때만 screenshot_url 이 있다
@pytest.mark.asyncio
async def test_card_has_screenshot_url_only_when_present(client):
    a, _, g_l_id=await scene()
    d_id=(await listing_row(g_l_id)).d_id

    assert (await client.get("/api/gallery")).json()[0]["screenshot_url"] is None
    assert (await client.get(f"/api/gallery/{g_l_id}")).json()["screenshot_url"] is None
    assert (await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()["screenshot_url"] is None

    await upload(client, g_l_id, a, image_bytes())

    url=(await client.get("/api/gallery")).json()[0]["screenshot_url"]
    assert url.startswith(f"/api/gallery/{g_l_id}/screenshot")
    assert (await client.get(f"/api/gallery/{g_l_id}")).json()["screenshot_url"] == url
    assert (await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()["screenshot_url"] == url
    assert (await client.get(url)).status_code == 200


# 파일이 사라지면 url 도 없다 (깨진 이미지를 보이지 않게)
@pytest.mark.asyncio
async def test_missing_file_gives_no_url(client, tmp_path):
    a, _, g_l_id=await scene()
    await upload(client, g_l_id, a, image_bytes())
    (tmp_path / "gallery" / f"{g_l_id}.webp").unlink()

    assert (await client.get("/api/gallery")).json()[0]["screenshot_url"] is None


# 공개를 끄면 파일도 지운다
@pytest.mark.asyncio
async def test_unpublish_removes_file(client, tmp_path):
    a, _, g_l_id=await scene()
    d_id=(await listing_row(g_l_id)).d_id
    await upload(client, g_l_id, a, image_bytes())
    assert (tmp_path / "gallery" / f"{g_l_id}.webp").exists()

    assert (await client.delete(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).status_code == 200
    assert not (tmp_path / "gallery" / f"{g_l_id}.webp").exists()
