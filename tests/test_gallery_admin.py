import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from fastapi import HTTPException

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, feedback_make
from test_gallery_api import users_make
from test_gallery_feedback import extra_users, scene_make, post_feedback, report_feedback, report_listing, feedback_row, listing_row


# M11 Task 4 - 운영자 함수와 scripts/gallery_admin.py (A 가 주인, B 가 방문자, 시험 DB 만 쓴다)

@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 서비스 함수 하나를 새 세션으로 부른다
async def admin_call(name:str, *args):
    from features.gallery.services import Gallery_Service

    async with AsyncSessionLocal() as db:
        return await getattr(Gallery_Service, name)(db, *args)


# 스크립트 한 번 실행 - 반환: 종료 코드
async def script_call(*argv:str) -> int:
    from scripts.gallery_admin import script_args, script_main

    return await script_main(script_args(list(argv)))


# 차단하면 의견 쓰기가 403, 풀면 다시 쓸 수 있다
@pytest.mark.asyncio
async def test_block_then_feedback_403_then_unblock(client):
    _a, b, _d_id, g_l_id=await scene_make()

    result=await admin_call("services_gallery_admin_block", b, "도배")
    assert result["changed"] is True

    blocked=await post_feedback(client, g_l_id, b)
    assert blocked.status_code == 403 and "차단" in blocked.json()["detail"]

    # 같은 사용자를 또 차단해도 오류가 아니다 (바뀐 것 없음)
    assert (await admin_call("services_gallery_admin_block", b, "도배"))["changed"] is False

    assert (await admin_call("services_gallery_admin_unblock", b))["changed"] is True
    assert (await post_feedback(client, g_l_id, b)).status_code == 201
    assert (await admin_call("services_gallery_admin_unblock", b))["changed"] is False


# 없는 사용자는 차단할 수 없다 (404)
@pytest.mark.asyncio
async def test_block_unknown_user_404(client):
    await users_make()

    with pytest.raises(HTTPException) as e:
        await admin_call("services_gallery_admin_block", 9999, None)

    assert e.value.status_code == 404


# 차단된 사용자는 두 신고 경로에서도 403 (Task 3 리뷰 보완)
@pytest.mark.asyncio
async def test_blocked_user_report_routes_403(client):
    _a, b, _d_id, g_l_id=await scene_make()
    c, =await extra_users("c@example.com")
    f_id=await feedback_make(g_l_id, c)

    await admin_call("services_gallery_admin_block", b, None)

    feedback_report=await report_feedback(client, f_id, b)
    assert feedback_report.status_code == 403 and "차단" in feedback_report.json()["detail"]

    listing_report=await report_listing(client, g_l_id, b)
    assert listing_report.status_code == 403 and "차단" in listing_report.json()["detail"]

    from features.gallery.models import Feedback_Report, Listing_Report
    from test_gallery_api import rows_count

    assert await rows_count(Feedback_Report) == 0 and await rows_count(Listing_Report) == 0


# 숨겨진 의견을 풀면 다시 보인다
@pytest.mark.asyncio
async def test_unhide_feedback_shows_again(client):
    _a, b, _d_id, g_l_id=await scene_make()
    f_id=await feedback_make(g_l_id, b, status="hidden")
    assert (await client.get(f"/api/gallery/{g_l_id}")).json()["feedbacks"] == []

    assert (await admin_call("services_gallery_admin_unhide_feedback", f_id))["changed"] is True
    assert (await feedback_row(f_id)).status == "visible"
    assert [item["f_id"] for item in (await client.get(f"/api/gallery/{g_l_id}")).json()["feedbacks"]] == [f_id]

    # 이미 보이면 바뀐 것 없음, 없는 의견은 404
    assert (await admin_call("services_gallery_admin_unhide_feedback", f_id))["changed"] is False
    with pytest.raises(HTTPException) as e:
        await admin_call("services_gallery_admin_unhide_feedback", 9999)
    assert e.value.status_code == 404


# 숨긴 목록을 풀면 공개 목록에 다시 나온다 - hidden_at 만 비우고 신고는 남긴다
@pytest.mark.asyncio
async def test_unhide_and_hide_listing(client):
    a, b, _d_id, g_l_id=await scene_make()
    await report_listing(client, g_l_id, b)

    assert (await admin_call("services_gallery_admin_hide_listing", g_l_id))["changed"] is True
    assert (await listing_row(g_l_id)).hidden_at is not None
    assert (await client.get("/api/gallery")).json() == []
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 404
    # 이미 숨겼으면 바뀐 것 없음
    assert (await admin_call("services_gallery_admin_hide_listing", g_l_id))["changed"] is False

    assert (await admin_call("services_gallery_admin_unhide_listing", g_l_id))["changed"] is True
    assert (await listing_row(g_l_id)).hidden_at is None
    assert [card["g_l_id"] for card in (await client.get("/api/gallery")).json()] == [g_l_id]

    # 신고는 지우지 않는다
    from features.gallery.models import Listing_Report
    from test_gallery_api import rows_count

    assert await rows_count(Listing_Report) == 1
    assert (await admin_call("services_gallery_admin_unhide_listing", g_l_id))["changed"] is False

    for name in ("services_gallery_admin_hide_listing", "services_gallery_admin_unhide_listing"):
        with pytest.raises(HTTPException) as e:
            await admin_call(name, 9999)
        assert e.value.status_code == 404


# 개요 - 차단 목록, 숨김 목록·의견, 신고 많은 순
@pytest.mark.asyncio
async def test_overview_lists_blocks_hidden_and_top_reported(client):
    a, b, d_id, g_l_id=await scene_make()
    c, e=await extra_users("c@example.com", "e@example.com")
    d2=await deploy_make(a)
    g2=await listing_make(d2, a, title="둘째")
    f_hidden=await feedback_make(g_l_id, b, body="숨긴 의견", status="hidden")
    f_busy=await feedback_make(g_l_id, c, body="신고 많은 의견")

    await report_listing(client, g2, b)
    await report_listing(client, g2, c)
    await report_listing(client, g_l_id, b)
    await report_feedback(client, f_busy, b)
    await report_feedback(client, f_busy, e)
    await admin_call("services_gallery_admin_block", e, "도배")
    await admin_call("services_gallery_admin_hide_listing", g2)

    overview=await admin_call("services_gallery_admin_overview")

    assert [item["u_id"] for item in overview["blocks"]] == [e] and overview["blocks"][0]["reason"] == "도배"
    assert [item["g_l_id"] for item in overview["hidden_listings"]] == [g2]
    assert [item["f_id"] for item in overview["hidden_feedbacks"]] == [f_hidden]
    assert [(item["g_l_id"], item["reports"]) for item in overview["top_listings"]] == [(g2, 2), (g_l_id, 1)]
    assert [(item["f_id"], item["reports"]) for item in overview["top_feedbacks"]] == [(f_busy, 2)]


# 개요는 비어 있어도 같은 모양
@pytest.mark.asyncio
async def test_overview_empty_shape(client):
    overview=await admin_call("services_gallery_admin_overview")
    assert overview == {"blocks": [], "hidden_listings": [], "hidden_feedbacks": [], "top_listings": [], "top_feedbacks": []}


# 스크립트 - --yes 가 없으면 바꾸지 않는다
@pytest.mark.asyncio
async def test_script_without_yes_changes_nothing(client, capsys):
    _a, b, _d_id, g_l_id=await scene_make()
    f_id=await feedback_make(g_l_id, b, status="hidden")

    assert await script_call("block", "--u-id", str(b), "--reason", "도배") == 0
    assert await script_call("unhide-feedback", "--f-id", str(f_id)) == 0
    assert await script_call("hide-listing", "--g-l-id", str(g_l_id)) == 0

    out=capsys.readouterr().out
    assert "--yes" in out

    from features.gallery.models import Gallery_Block
    from test_gallery_api import rows_count

    assert await rows_count(Gallery_Block) == 0
    assert (await feedback_row(f_id)).status == "hidden"
    assert (await listing_row(g_l_id)).hidden_at is None


# 스크립트 - --yes 면 바꾼다 (차단 → 풀기, 의견 보이기, 목록 숨기기 → 풀기)
@pytest.mark.asyncio
async def test_script_with_yes_changes(client):
    _a, b, _d_id, g_l_id=await scene_make()
    f_id=await feedback_make(g_l_id, b, status="hidden")

    assert await script_call("block", "--u-id", str(b), "--reason", "도배", "--yes") == 0
    assert (await post_feedback(client, g_l_id, b)).status_code == 403

    assert await script_call("unblock", "--u-id", str(b), "--yes") == 0
    assert (await post_feedback(client, g_l_id, b)).status_code == 201

    assert await script_call("unhide-feedback", "--f-id", str(f_id), "--yes") == 0
    assert (await feedback_row(f_id)).status == "visible"

    assert await script_call("hide-listing", "--g-l-id", str(g_l_id), "--yes") == 0
    assert (await listing_row(g_l_id)).hidden_at is not None
    assert await script_call("unhide-listing", "--g-l-id", str(g_l_id), "--yes") == 0
    assert (await listing_row(g_l_id)).hidden_at is None


# 스크립트 - status 는 읽기만, 없는 대상은 한국어로 알리고 1
@pytest.mark.asyncio
async def test_script_status_and_missing_target(client, capsys):
    _a, b, _d_id, g_l_id=await scene_make()
    await admin_call("services_gallery_admin_block", b, "도배")
    capsys.readouterr()

    assert await script_call("status") == 0
    out=capsys.readouterr().out
    assert "도배" in out and str(b) in out

    assert await script_call("hide-listing", "--g-l-id", "9999", "--yes") == 1
    assert "없습니다" in capsys.readouterr().err
    # 보기만 할 때도 없는 대상은 알린다
    assert await script_call("hide-listing", "--g-l-id", "9999") == 1
    assert await script_call("block", "--u-id", "9999", "--yes") == 1
