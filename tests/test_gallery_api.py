import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, func

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import make_user, auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, feedback_make


# M11 Task 2 - 공개 목록·상세, 주인의 공개 켜기·끄기 (로그인을 켠 모드, 사용자 A 가 주인, B 가 방문자)

EMAIL_A="a@example.com"
EMAIL_B="b@example.com"
BODY={"title": "내 서비스", "description": "한 줄 소개입니다"}
CARD_KEYS={"g_l_id", "title", "description", "language", "url", "state", "published_at", "feedback_count"}


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 사용자 A·B 를 만든다 - 반환: (A, B)
async def users_make() -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        a=await make_user(db, EMAIL_A)
        b=await make_user(db, EMAIL_B)

    return a, b


# 배포 행 하나의 열을 바꾼다
async def deploy_set(d_id:int, **values) -> None:
    from features.deploys.models import Deploy

    async with AsyncSessionLocal() as db:
        db_deploy=(await db.execute(select(Deploy).where(Deploy.d_id == d_id))).scalars().first()
        for key, value in values.items():
            setattr(db_deploy, key, value)
        await db.commit()


# 표의 줄 수
async def rows_count(model) -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


# 공개 켜기 - 주인이 PUT
async def publish(client, d_id:int, u_id:int, body:dict=BODY):
    return await client.put(f"/api/deploys/{d_id}/gallery", json=body, headers=auth_header(u_id))


# 토큰 없이도 목록이 열린다 (켬 모드)
@pytest.mark.asyncio
async def test_list_public_without_token_when_auth_on(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    await listing_make(d_id, a)

    response=await client.get("/api/gallery")
    assert response.status_code == 200
    assert len(response.json()) == 1

    # 켬 모드에서도 상세는 토큰 없이 열린다
    g_l_id=response.json()[0]["g_l_id"]
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 200
    # 같은 켬 모드에서 다른 보호 라우트는 그대로 401
    assert (await client.get("/api/deploys")).status_code == 401


# 카드는 허용된 필드만 담는다 - 레포 주소·d_id·이메일이 새지 않는다
@pytest.mark.asyncio
async def test_card_has_only_allowed_fields(client):
    a, b=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)
    await deploy_set(d_id, language="node", error_msg="비밀 오류", service_arn="arn:aws:ecs:x:123456789012:service/s")
    await feedback_make(g_l_id, b)

    for path in ("/api/gallery", f"/api/gallery/{g_l_id}"):
        response=await client.get(path)
        card=response.json()[0] if path == "/api/gallery" else response.json()
        assert set(card) - {"feedbacks", "is_owner"} == CARD_KEYS
        assert card["language"] == "node"
        assert card["url"] == "https://svc.example.com"
        assert card["state"] == "running"
        assert card["feedback_count"] == 1

        for leak in ("github.com/o/r", "repo_url", "d_id", "u_id", EMAIL_A, EMAIL_B, "123456789012", "비밀 오류", "sub-"):
            assert leak not in response.text, leak


# 켜려면 running 이고 endpoint 가 있어야 한다
@pytest.mark.asyncio
async def test_publish_requires_running_and_endpoint(client):
    a, _=await users_make()
    stopped=await deploy_make(a, status="stopped", endpoint=None)
    no_endpoint=await deploy_make(a, status="running", endpoint=None)

    for d_id in (stopped, no_endpoint):
        response=await publish(client, d_id, a)
        assert response.status_code in (400, 409)
        assert "실행 중" in response.json()["detail"]

    from features.gallery.models import Gallery_Listing

    assert await rows_count(Gallery_Listing) == 0


# 남의 배포는 없는 것과 같이 404
@pytest.mark.asyncio
async def test_publish_other_users_deploy_404(client):
    a, b=await users_make()
    d_id=await deploy_make(a)

    for method in ("put", "get", "delete"):
        kwargs={"json": BODY} if method == "put" else {}
        response=await getattr(client, method)(f"/api/deploys/{d_id}/gallery", headers=auth_header(b), **kwargs)
        assert response.status_code == 404, method

    assert (await client.get("/api/gallery")).json() == []


# 두 번 켜면 새로 만들지 않고 제목·소개를 고친다 (멈춘 뒤에도 고칠 수 있다)
@pytest.mark.asyncio
async def test_publish_twice_updates_title(client):
    a, _=await users_make()
    d_id=await deploy_make(a)

    first=await publish(client, d_id, a)
    assert first.status_code == 200
    assert first.json()["is_public"] is True
    g_l_id=first.json()["g_l_id"]

    await deploy_set(d_id, status="stopped", endpoint=None)
    second=await publish(client, d_id, a, {"title": "바뀐 제목", "description": "바뀐 소개"})
    assert second.status_code == 200
    assert second.json()["g_l_id"] == g_l_id
    assert second.json()["title"] == "바뀐 제목"
    assert second.json()["state"] == "stopped"

    cards=(await client.get("/api/gallery")).json()
    assert [(card["g_l_id"], card["title"]) for card in cards] == [(g_l_id, "바뀐 제목")]


# 끄면 목록 줄과 의견이 함께 사라진다
@pytest.mark.asyncio
async def test_unpublish_removes_listing_and_feedbacks(client):
    from features.gallery.models import Gallery_Listing, Feedback

    a, b=await users_make()
    d_id=await deploy_make(a)
    g_l_id=(await publish(client, d_id, a)).json()["g_l_id"]
    parent=await feedback_make(g_l_id, b)
    await feedback_make(g_l_id, a, parent_id=parent)

    response=await client.delete(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))
    assert response.status_code == 200
    assert "message" in response.json()
    assert await rows_count(Gallery_Listing) == 0
    assert await rows_count(Feedback) == 0
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 404
    assert (await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()["is_public"] is False

    # 이미 꺼진 것을 또 끄면 404
    assert (await client.delete(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).status_code == 404


# 멈추면 카드는 남되 state=stopped, 열기 주소는 숨긴다
@pytest.mark.asyncio
async def test_state_stopped_hides_url(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    await listing_make(d_id, a)
    await deploy_set(d_id, status="stopped", endpoint=None)

    card=(await client.get("/api/gallery")).json()[0]
    assert card["state"] == "stopped"
    assert card["url"] is None

    # endpoint 가 남아 있어도 running 이 아니면 주소를 주지 않는다
    await deploy_set(d_id, endpoint="https://old.example.com")
    assert (await client.get("/api/gallery")).json()[0]["url"] is None


# 응답 없음 - running 이고 health_state 가 unhealthy
@pytest.mark.asyncio
async def test_state_unresponsive(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    await listing_make(d_id, a)
    await deploy_set(d_id, health_state="unhealthy")
    assert (await client.get("/api/gallery")).json()[0]["state"] == "unresponsive"

    # unknown 은 표시 없음(running)
    await deploy_set(d_id, health_state="unknown")
    assert (await client.get("/api/gallery")).json()[0]["state"] == "running"


# 상태 판정은 순수 함수
def test_state_function():
    from features.gallery.services import Gallery_Service

    state=Gallery_Service.services_gallery_state
    assert state(None) is None
    assert state({"status": "deleting", "health_state": "unknown"}) is None
    assert state({"status": "deleted", "health_state": "unknown"}) is None
    assert state({"status": "running", "health_state": "unhealthy"}) == "unresponsive"
    assert state({"status": "running", "health_state": "healthy"}) == "running"
    assert state({"status": "running", "health_state": "unknown"}) == "running"
    assert state({"status": "failed", "health_state": "unhealthy"}) == "stopped"
    assert state({"status": "stopped", "health_state": "unknown"}) == "stopped"
    assert state({"status": "needs_input", "health_state": "unknown"}) == "stopped"


# 배포가 삭제되면 목록에서 빠지고 상세는 404 (배포 상태로 판정)
@pytest.mark.asyncio
async def test_deleted_deploy_not_listed_and_detail_404(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)

    for status in ("deleting", "deleted"):
        await deploy_set(d_id, status=status)
        assert (await client.get("/api/gallery")).json() == []
        assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 404

    await deploy_set(d_id, status="running")
    assert len((await client.get("/api/gallery")).json()) == 1


# 숨겨진 목록은 공개 상세 404, 주인의 내 상태에는 hidden=true
@pytest.mark.asyncio
async def test_hidden_listing_detail_404_but_owner_mine_hidden_true(client):
    from features.gallery.models import Gallery_Listing
    from features.gallery.services import Gallery_Service

    a, b=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)

    async with AsyncSessionLocal() as db:
        db_listing=(await db.execute(select(Gallery_Listing))).scalars().first()
        db_listing.hidden_at=Gallery_Service.services_gallery_now()
        await db.commit()

    assert (await client.get("/api/gallery")).json() == []
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 404
    assert (await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(a))).status_code == 404

    mine=(await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()
    assert mine["is_public"] is True
    assert mine["hidden"] is True
    assert mine["g_l_id"] == g_l_id


# 커서 - after 보다 작은 번호만, 최신순, 한 페이지 20, 끝이면 빈 목록
@pytest.mark.asyncio
async def test_list_after_cursor_and_empty(client):
    a, _=await users_make()
    ids=[]

    for _i in range(25):
        d_id=await deploy_make(a)
        ids.append(await listing_make(d_id, a, title=f"제목{_i}"))

    page=(await client.get("/api/gallery")).json()
    assert [card["g_l_id"] for card in page] == ids[::-1][:20]

    rest=(await client.get("/api/gallery", params={"after": page[-1]["g_l_id"]})).json()
    assert [card["g_l_id"] for card in rest] == ids[::-1][20:]

    assert (await client.get("/api/gallery", params={"after": ids[0]})).json() == []
    assert (await client.get("/api/gallery", params={"after": 0})).status_code == 422


# 죽은 배포가 많아도 한 페이지를 채운다 (걸러져 모자라면 다음 묶음을 더 읽는다)
@pytest.mark.asyncio
async def test_list_fills_page_after_filtering(client):
    a, _=await users_make()
    alive=[]

    for index in range(30):
        d_id=await deploy_make(a, status="deleted" if index % 3 else "running")
        g_l_id=await listing_make(d_id, a)
        if index % 3 == 0:
            alive.append(g_l_id)

    page=(await client.get("/api/gallery")).json()
    assert [card["g_l_id"] for card in page] == alive[::-1]

    # 25 개가 살아 있으면 20 개만, 다음 쪽에 나머지
    for _i in range(25):
        await listing_make(await deploy_make(a), a)

    page=(await client.get("/api/gallery")).json()
    assert len(page) == 20
    rest=(await client.get("/api/gallery", params={"after": page[-1]["g_l_id"]})).json()
    assert len(rest) == 5 + 10


# 상세 - 표시 이름은 주인/사용자 N, 의견은 오래된 순, 답글은 부모 밑에
@pytest.mark.asyncio
async def test_detail_labels_owner_and_numbers(client):
    a, b=await users_make()
    async with AsyncSessionLocal() as db:
        c=await make_user(db, "c@example.com")

    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)
    f_b=await feedback_make(g_l_id, b, body="B 의견", kind="suggestion")
    f_c=await feedback_make(g_l_id, c, body="C 의견")
    await feedback_make(g_l_id, a, body="주인 답글", parent_id=f_b)
    await feedback_make(g_l_id, b, body="B 두 번째")

    detail=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert detail["is_owner"] is False
    assert detail["feedback_count"] == 4
    top=detail["feedbacks"]
    assert [item["f_id"] for item in top][:2] == [f_b, f_c]
    assert [(item["author_label"], item["body"]) for item in top] == [("사용자 1", "B 의견"), ("사용자 2", "C 의견"), ("사용자 1", "B 두 번째")]
    assert top[0]["kind"] == "suggestion"
    assert [(reply["author_label"], reply["body"]) for reply in top[0]["replies"]] == [("주인", "주인 답글")]
    assert all(item["mine"] is False for item in top)

    # 주인이 보면 is_owner, B 가 보면 자기 의견만 mine
    owner_view=(await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(a))).json()
    assert owner_view["is_owner"] is True
    b_view=(await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(b))).json()
    assert [item["mine"] for item in b_view["feedbacks"]] == [True, False, True]

    # 사용자 번호가 이메일·u_id 를 싣지 않는다
    assert "c@example.com" not in str(detail) and '"u_id"' not in str(detail)


# 숨긴 의견은 작성자와 주인에게만 hidden=true 로 보이고, 부모가 숨겨지면 답글도 같이
@pytest.mark.asyncio
async def test_hidden_feedback_visible_only_to_author_and_owner(client):
    a, b=await users_make()
    async with AsyncSessionLocal() as db:
        c=await make_user(db, "c@example.com")

    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)
    f_b=await feedback_make(g_l_id, b, body="숨긴 의견", status="hidden")
    await feedback_make(g_l_id, a, body="그 답글", parent_id=f_b)
    f_c=await feedback_make(g_l_id, c, body="보이는 의견")

    # 방문자(토큰 없음)·다른 사용자 - 보이는 것만, 의견 수도 보이는 것만 (숨긴 부모의 답글도 빠진다)
    for headers in ({}, auth_header(c)):
        detail=(await client.get(f"/api/gallery/{g_l_id}", headers=headers)).json()
        assert [item["f_id"] for item in detail["feedbacks"]] == [f_c]
        assert "숨긴 의견" not in str(detail) and "그 답글" not in str(detail)
        assert detail["feedback_count"] == 1

    # 작성자 - 자기 숨긴 의견은 hidden=true 로 보이고, 부모가 숨겨졌으니 주인 답글은 안 보인다
    b_view=(await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(b))).json()
    assert [(item["f_id"], item["hidden"], item["mine"]) for item in b_view["feedbacks"]] == [(f_b, True, True), (f_c, False, False)]
    assert b_view["feedbacks"][0]["replies"] == []

    # 주인 - 숨긴 의견과 그 답글 모두 hidden=true
    owner_view=(await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(a))).json()
    assert [(item["f_id"], item["hidden"]) for item in owner_view["feedbacks"]] == [(f_b, True), (f_c, False)]
    assert [(reply["body"], reply["hidden"]) for reply in owner_view["feedbacks"][0]["replies"]] == [("그 답글", True)]


# 제목·소개의 토큰 모양 문자열은 마스킹돼 저장된다
@pytest.mark.asyncio
async def test_publish_masks_secret_like_text(client):
    from features.gallery.models import Gallery_Listing

    a, _=await users_make()
    d_id=await deploy_make(a)
    secret="ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"

    response=await publish(client, d_id, a, {"title": f"앱 {secret}", "description": f"API_TOKEN=abc123 {secret}"})
    assert response.status_code == 200
    assert secret not in response.text and "abc123" not in response.text

    async with AsyncSessionLocal() as db:
        db_listing=(await db.execute(select(Gallery_Listing))).scalars().first()

    assert secret not in db_listing.title and secret not in db_listing.description
    assert "abc123" not in db_listing.description
    assert "****" in db_listing.title and "****" in db_listing.description

    assert secret not in (await client.get("/api/gallery")).text


# 끔 모드 - 쓰기는 한국어 401, 읽기는 200
@pytest.mark.asyncio
async def test_write_without_token_off_mode_401(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", False)
    a, _=await users_make()
    d_id=await deploy_make(a)

    for method in ("put", "get", "delete"):
        kwargs={"json": BODY} if method == "put" else {}
        response=await getattr(client, method)(f"/api/deploys/{d_id}/gallery", **kwargs)
        assert response.status_code == 401, method
        assert response.json()["detail"] == "로그인이 필요합니다"

    assert (await client.get("/api/gallery")).status_code == 200

    # 끔 모드에서도 로그인 토큰이 있으면 켤 수 있다
    assert (await publish(client, d_id, a)).status_code == 200
    g_l_id=(await client.get("/api/gallery")).json()[0]["g_l_id"]
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 200


# 개인 토큰(MCP)으로는 공개를 바꿀 수 없다 - 403
@pytest.mark.asyncio
async def test_publish_with_pat_forbidden(client, monkeypatch):
    from features.auth.services import Auth_Service
    from features.auth.scheme import Current_User

    a, _=await users_make()
    d_id=await deploy_make(a)

    async def fake_bearer(request, db):
        return Current_User(u_id=a, via="pat")

    monkeypatch.setattr(Auth_Service, "services_auth_bearer_user", staticmethod(fake_bearer))
    response=await client.put(f"/api/deploys/{d_id}/gallery", json=BODY, headers={"Authorization": "Bearer dwp_x"})
    assert response.status_code == 403
    assert (await client.get("/api/gallery")).json() == []


# 입력 검증 - 빈 제목·너무 긴 소개는 422
@pytest.mark.asyncio
async def test_publish_validates_body(client):
    a, _=await users_make()
    d_id=await deploy_make(a)

    assert (await publish(client, d_id, a, {"title": "  ", "description": "소개"})).status_code == 422
    assert (await publish(client, d_id, a, {"title": "제목", "description": "가" * 201})).status_code == 422
    assert (await client.get("/api/gallery")).json() == []


# 잘못된 토큰으로 공개 라우트를 불러도 방문자로 본다 (예외 없음)
@pytest.mark.asyncio
async def test_public_routes_ignore_bad_token(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)

    for headers in ({"Authorization": "Bearer garbage"}, {"Authorization": "Basic abc"}):
        assert (await client.get("/api/gallery", headers=headers)).status_code == 200
        assert (await client.get(f"/api/gallery/{g_l_id}", headers=headers)).json()["is_owner"] is False


# 내 공개 상태 - 켜기 전엔 is_public=false, 켜면 의견 수까지
@pytest.mark.asyncio
async def test_mine_status(client):
    a, b=await users_make()
    d_id=await deploy_make(a)

    mine=(await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()
    assert mine["is_public"] is False and mine["g_l_id"] is None

    g_l_id=(await publish(client, d_id, a)).json()["g_l_id"]
    await feedback_make(g_l_id, b)
    await feedback_make(g_l_id, b, status="hidden")

    mine=(await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()
    assert mine == {"is_public": True, "g_l_id": g_l_id, "title": "내 서비스", "description": "한 줄 소개입니다",
                    "state": "running", "feedback_count": 1, "hidden": False}
