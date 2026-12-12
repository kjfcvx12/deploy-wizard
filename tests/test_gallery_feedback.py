import pytest
import pytest_asyncio
from datetime import timedelta
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import make_user, auth_header
from gallery_helpers import db_reset, deploy_make, listing_make, feedback_make
from test_gallery_api import users_make, deploy_set, rows_count, publish


# M11 Task 3 - 의견 쓰기·신고·숨김과 자동 숨김 (로그인을 켠 모드, 사용자 A 가 주인, B 가 방문자)

@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 사용자를 더 만든다 - 반환: [u_id, ...]
async def extra_users(*emails:str) -> list[int]:
    async with AsyncSessionLocal() as db:
        return [await make_user(db, email) for email in emails]


# 시계를 고정한다 - 반환: 시계 상자(["now"] 를 바꾸면 시간이 간다)
def clock_fix(monkeypatch):
    from features.gallery.services import Gallery_Service

    clock={"now": Gallery_Service.services_gallery_now()}
    monkeypatch.setattr(Gallery_Service, "services_gallery_now", staticmethod(lambda: clock["now"]))
    return clock


# 주인 A 의 공개 목록 하나 - 반환: (a, b, d_id, g_l_id)
async def scene_make() -> tuple[int, int, int, int]:
    a, b=await users_make()
    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)
    return a, b, d_id, g_l_id


# 의견 쓰기
async def post_feedback(client, g_l_id:int, u_id:int, body:str="좋은 서비스네요", kind:str="comment", parent_id:int|None=None):
    payload={"kind": kind, "body": body}
    if parent_id is not None:
        payload["parent_id"]=parent_id

    return await client.post(f"/api/gallery/{g_l_id}/feedbacks", json=payload, headers=auth_header(u_id))


# 의견 신고
async def report_feedback(client, f_id:int, u_id:int, payload:dict|None=None):
    return await client.post(f"/api/feedbacks/{f_id}/report", json=payload if payload is not None else {}, headers=auth_header(u_id))


# 목록 신고
async def report_listing(client, g_l_id:int, u_id:int, payload:dict|None=None):
    return await client.post(f"/api/gallery/{g_l_id}/report", json=payload if payload is not None else {}, headers=auth_header(u_id))


# 의견 한 줄을 DB 에서 읽는다
async def feedback_row(f_id:int):
    from features.gallery.models import Feedback

    async with AsyncSessionLocal() as db:
        return (await db.execute(select(Feedback).where(Feedback.f_id == f_id))).scalars().first()


# 목록 한 줄을 DB 에서 읽는다
async def listing_row(g_l_id:int):
    from features.gallery.models import Gallery_Listing

    async with AsyncSessionLocal() as db:
        return (await db.execute(select(Gallery_Listing).where(Gallery_Listing.g_l_id == g_l_id))).scalars().first()


# 목록 한 줄의 열을 바꾼다
async def listing_set(g_l_id:int, **values) -> None:
    from features.gallery.models import Gallery_Listing

    async with AsyncSessionLocal() as db:
        db_listing=(await db.execute(select(Gallery_Listing).where(Gallery_Listing.g_l_id == g_l_id))).scalars().first()
        for key, value in values.items():
            setattr(db_listing, key, value)
        await db.commit()


# 의견 쓰기 - 저장 전에 마스킹하고 읽기 모양으로 돌려준다
@pytest.mark.asyncio
async def test_comment_create_ok_masks_body(client):
    a, b, _d_id, g_l_id=await scene_make()
    secret="ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"

    response=await post_feedback(client, g_l_id, b, f"  토큰 {secret} 쓰지 마세요  ", kind="suggestion")
    assert response.status_code == 201
    item=response.json()
    assert item["kind"] == "suggestion" and item["author_label"] == "사용자 1"
    assert item["mine"] is True and item["hidden"] is False and item["replies"] == []
    assert secret not in response.text and "****" in item["body"]
    assert not item["body"].startswith(" ")

    row=await feedback_row(item["f_id"])
    assert secret not in row.body and row.u_id == b and row.status == "visible" and row.parent_id is None

    # 목록과 상세에 바로 보인다
    detail=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert detail["feedback_count"] == 1 and [feedback["f_id"] for feedback in detail["feedbacks"]] == [item["f_id"]]
    assert (await client.get("/api/gallery")).json()[0]["feedback_count"] == 1


# 공백뿐이거나 501자는 422, 500자는 통과
@pytest.mark.asyncio
async def test_blank_or_too_long_body_422(client):
    _a, b, _d_id, g_l_id=await scene_make()

    for body in ("   ", "", "가" * 501):
        assert (await post_feedback(client, g_l_id, b, body)).status_code == 422, body

    bad_kind=await client.post(f"/api/gallery/{g_l_id}/feedbacks", json={"kind": "spam", "body": "내용"}, headers=auth_header(b))
    assert bad_kind.status_code == 422

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 0
    assert (await post_feedback(client, g_l_id, b, "가" * 500)).status_code == 201


# HTML 은 글자 그대로 저장된다 - 걸러 바꾸거나 해석하지 않는다
@pytest.mark.asyncio
async def test_html_body_stored_as_text(client):
    _a, b, _d_id, g_l_id=await scene_make()
    html='<script>alert(1)</script><b>굵게</b>'

    response=await post_feedback(client, g_l_id, b, html)
    assert response.status_code == 201
    assert response.json()["body"] == html
    assert (await feedback_row(response.json()["f_id"])).body == html
    assert (await client.get(f"/api/gallery/{g_l_id}")).json()["feedbacks"][0]["body"] == html


# 답글은 목록 주인만, 부모는 같은 목록의 최상위 의견만 (한 단계)
@pytest.mark.asyncio
async def test_reply_only_owner_and_one_level(client):
    a, b, _d_id, g_l_id=await scene_make()
    parent=(await post_feedback(client, g_l_id, b, "의견")).json()["f_id"]

    # 주인이 아니면 403
    other=await post_feedback(client, g_l_id, b, "내가 답글", parent_id=parent)
    assert other.status_code == 403
    assert "주인" in other.json()["detail"]

    # 주인은 답글을 달 수 있고 표시 이름은 주인
    reply=await post_feedback(client, g_l_id, a, "고마워요", parent_id=parent)
    assert reply.status_code == 201
    assert reply.json()["author_label"] == "주인"
    assert (await feedback_row(reply.json()["f_id"])).parent_id == parent

    detail=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert [(item["f_id"], [r["f_id"] for r in item["replies"]]) for item in detail["feedbacks"]] == [(parent, [reply.json()["f_id"]])]

    # 답글에 답글은 400 (트리는 한 단계)
    deeper=await post_feedback(client, g_l_id, a, "또 답글", parent_id=reply.json()["f_id"])
    assert deeper.status_code == 400

    # 없는 부모 404, 다른 목록의 의견을 부모로 쓰면 400
    assert (await post_feedback(client, g_l_id, a, "답글", parent_id=99999)).status_code == 404
    other_listing=await listing_make(await deploy_make(a), a)
    foreign=await feedback_make(other_listing, b)
    assert (await post_feedback(client, g_l_id, a, "답글", parent_id=foreign)).status_code == 400

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 3


# 답글에 답글은 막혀서 트리에 고아 답글이 생기지 않는다 (판정 규칙)
@pytest.mark.asyncio
async def test_reply_to_reply_400(client):
    a, b, _d_id, g_l_id=await scene_make()
    top=await feedback_make(g_l_id, b)
    reply=await feedback_make(g_l_id, a, parent_id=top)

    response=await post_feedback(client, g_l_id, a, "답글에 답글", parent_id=reply)
    assert response.status_code == 400
    assert "답글" in response.json()["detail"]

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 2


# 차단된 사용자는 쓸 수 없다 - 한국어 403
@pytest.mark.asyncio
async def test_blocked_user_403(client):
    from features.gallery.crud import Gallery_Crud

    _a, b, _d_id, g_l_id=await scene_make()

    async with AsyncSessionLocal() as db:
        await Gallery_Crud.crud_block_create(db, b, "도배")
        await db.commit()

    response=await post_feedback(client, g_l_id, b)
    assert response.status_code == 403
    assert "차단" in response.json()["detail"]

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 0


# 하루 상한 - 설정을 낮춰 시험, 넘으면 429 와 다시 시도까지 초, 하루가 지나면 다시 쓴다
@pytest.mark.asyncio
async def test_daily_limit_429(client, monkeypatch):
    clock=clock_fix(monkeypatch)
    monkeypatch.setattr(settings, "gallery_feedback_daily_max", 2)
    a, b, _d_id, first=await scene_make()
    second=await listing_make(await deploy_make(a), a)

    assert (await post_feedback(client, first, b, "하나")).status_code == 201
    clock["now"]+=timedelta(seconds=100)
    assert (await post_feedback(client, second, b, "둘")).status_code == 201

    clock["now"]+=timedelta(seconds=100)
    blocked=await post_feedback(client, first, b, "셋")
    assert blocked.status_code == 429
    # 가장 오래된 의견이 하루(86400초)를 채우기까지 86400 - 200 초
    assert blocked.headers["Retry-After"] == "86200"
    assert "86200초" in blocked.json()["detail"]

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 2

    # 다른 사용자는 영향이 없고, 하루가 지나면 다시 쓴다
    c, =await extra_users("c@example.com")
    assert (await post_feedback(client, first, c, "다른 사람")).status_code == 201
    clock["now"]+=timedelta(seconds=86400 - 200 + 1)
    assert (await post_feedback(client, first, b, "다음 날")).status_code == 201


# 1분 3개 - 같은 목록에서 넘으면 429, 다른 목록·다른 사용자는 그대로, 1분이 지나면 다시 쓴다
@pytest.mark.asyncio
async def test_burst_limit_429(client, monkeypatch):
    clock=clock_fix(monkeypatch)
    a, b, _d_id, g_l_id=await scene_make()
    c, =await extra_users("c@example.com")

    for index in range(3):
        assert (await post_feedback(client, g_l_id, b, f"의견 {index}")).status_code == 201
        clock["now"]+=timedelta(seconds=10)

    blocked=await post_feedback(client, g_l_id, b, "네 번째")
    assert blocked.status_code == 429
    # 가장 오래된 의견이 1분을 채우기까지 60 - 30 초
    assert blocked.headers["Retry-After"] == "30"
    assert "30초" in blocked.json()["detail"]

    # 다른 사용자와 다른 목록은 막히지 않는다
    assert (await post_feedback(client, g_l_id, c, "다른 사람")).status_code == 201
    other_listing=await listing_make(await deploy_make(a), a)
    assert (await post_feedback(client, other_listing, b, "다른 목록")).status_code == 201

    # 첫 의견이 1분 밖으로 나가면 다시 쓴다
    clock["now"]+=timedelta(seconds=31)
    assert (await post_feedback(client, g_l_id, b, "다시")).status_code == 201


# 숨김·삭제된 배포·없는 목록에는 의견도 신고도 못 한다 - 404
@pytest.mark.asyncio
async def test_feedback_on_hidden_or_deleted_listing_404(client):
    a, b, d_id, g_l_id=await scene_make()
    existing=await feedback_make(g_l_id, a)

    assert (await post_feedback(client, 99999, b)).status_code == 404

    # 숨겨진 목록
    from features.gallery.services import Gallery_Service

    await listing_set(g_l_id, hidden_at=Gallery_Service.services_gallery_now())

    assert (await post_feedback(client, g_l_id, b)).status_code == 404
    assert (await report_listing(client, g_l_id, b)).status_code == 404
    assert (await report_feedback(client, existing, b)).status_code == 404

    # 삭제된 배포의 목록
    await listing_set(g_l_id, hidden_at=None)

    assert (await post_feedback(client, g_l_id, b)).status_code == 201
    await deploy_set(d_id, status="deleted")
    assert (await post_feedback(client, g_l_id, b, "또")).status_code == 404
    assert (await report_listing(client, g_l_id, b)).status_code == 404

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 2


# 서로 다른 신고자 3명이 되면 의견이 숨겨진다 - 2명까지는 그대로
@pytest.mark.asyncio
async def test_report_third_distinct_reporter_hides_feedback(client):
    from features.gallery.models import Feedback_Report

    a, b, _d_id, g_l_id=await scene_make()
    c, d, e=await extra_users("c@example.com", "d@example.com", "e@example.com")
    f_id=await feedback_make(g_l_id, b, body="거슬리는 글")

    for reporter in (c, d):
        response=await report_feedback(client, f_id, reporter, {"reason": "광고"})
        assert response.status_code == 200
        assert response.json() == {"counted": True}
        assert (await feedback_row(f_id)).status == "visible"

    assert (await report_feedback(client, f_id, e)).json() == {"counted": True}
    assert (await feedback_row(f_id)).status == "hidden"
    assert await rows_count(Feedback_Report) == 3

    # 방문자에게는 사라지고 작성자·주인에게는 hidden 으로 보이며, 의견 수에서 빠진다
    visitor=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert visitor["feedbacks"] == [] and visitor["feedback_count"] == 0
    author=(await client.get(f"/api/gallery/{g_l_id}", headers=auth_header(b))).json()
    assert [(item["f_id"], item["hidden"]) for item in author["feedbacks"]] == [(f_id, True)]

    # 숨겨진 의견은 더 신고할 수 없다
    assert (await report_feedback(client, f_id, a)).status_code == 404


# 같은 사용자의 두 번째 신고는 200 이지만 세지 않는다
@pytest.mark.asyncio
async def test_report_same_user_twice_counts_once(client):
    from features.gallery.models import Feedback_Report

    _a, b, _d_id, g_l_id=await scene_make()
    c, d=await extra_users("c@example.com", "d@example.com")
    f_id=await feedback_make(g_l_id, b)

    assert (await report_feedback(client, f_id, c)).json() == {"counted": True}
    again=await report_feedback(client, f_id, c)
    assert again.status_code == 200
    assert again.json() == {"counted": False}
    assert (await report_feedback(client, f_id, c)).json() == {"counted": False}
    assert (await report_feedback(client, f_id, d)).json() == {"counted": True}

    assert await rows_count(Feedback_Report) == 2
    assert (await feedback_row(f_id)).status == "visible"

    # 목록 신고도 같다
    assert (await report_listing(client, g_l_id, c)).json() == {"counted": True}
    assert (await report_listing(client, g_l_id, c)).json() == {"counted": False}

    # 없는 의견은 404
    assert (await report_feedback(client, 99999, c)).status_code == 404


# 신고 이유 - 없어도(null·본문 없음) 되고, 공백뿐이거나 201자는 422, 비밀 모양은 마스킹
@pytest.mark.asyncio
async def test_report_reason_rules(client):
    from features.gallery.models import Feedback_Report

    _a, b, _d_id, g_l_id=await scene_make()
    c, d, e=await extra_users("c@example.com", "d@example.com", "e@example.com")
    f_id=await feedback_make(g_l_id, b)
    secret="ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"

    assert (await report_feedback(client, f_id, c, {"reason": None})).status_code == 200
    assert (await report_feedback(client, f_id, d, {"reason": "   "})).status_code == 422
    assert (await report_feedback(client, f_id, d, {"reason": ""})).status_code == 422
    assert (await report_feedback(client, f_id, d, {"reason": "가" * 201})).status_code == 422
    assert (await report_feedback(client, f_id, d, {"reason": f"  {secret} 노출  "})).status_code == 200

    # 본문 없이도 된다
    response=await client.post(f"/api/feedbacks/{f_id}/report", headers=auth_header(e))
    assert response.status_code == 200

    async with AsyncSessionLocal() as db:
        reasons={row.u_id: row.reason for row in (await db.execute(select(Feedback_Report))).scalars().all()}

    assert reasons[c] is None
    assert secret not in reasons[d] and "****" in reasons[d]


# 주인은 자기 목록을 신고할 수 없다 - 400
@pytest.mark.asyncio
async def test_owner_cannot_report_own_listing_400(client):
    from features.gallery.models import Listing_Report

    a, _b, _d_id, g_l_id=await scene_make()

    response=await report_listing(client, g_l_id, a)
    assert response.status_code == 400
    assert "내" in response.json()["detail"] or "자기" in response.json()["detail"]
    assert await rows_count(Listing_Report) == 0


# 목록 신고도 서로 다른 신고자 3명이면 숨겨진다 - 공개 목록·상세에서 빠지고 주인에게는 hidden 으로 보인다
@pytest.mark.asyncio
async def test_listing_report_threshold_hides_listing(client):
    a, b, d_id, g_l_id=await scene_make()
    c, d=await extra_users("c@example.com", "d@example.com")

    for reporter in (b, c):
        assert (await report_listing(client, g_l_id, reporter, {"reason": "피싱 의심"})).json() == {"counted": True}

    assert (await listing_row(g_l_id)).hidden_at is None
    assert len((await client.get("/api/gallery")).json()) == 1

    assert (await report_listing(client, g_l_id, d)).json() == {"counted": True}
    assert (await listing_row(g_l_id)).hidden_at is not None
    assert (await client.get("/api/gallery")).json() == []
    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 404

    mine=(await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()
    assert mine["hidden"] is True

    # 이미 숨겨진 목록은 더 신고할 수 없다
    assert (await report_listing(client, g_l_id, (await extra_users("e@example.com"))[0])).status_code == 404


# 설정을 바꾸면 자동 숨김 기준도 바뀐다
@pytest.mark.asyncio
async def test_auto_hide_threshold_follows_setting(client, monkeypatch):
    monkeypatch.setattr(settings, "gallery_auto_hide_reports", 1)
    _a, b, _d_id, g_l_id=await scene_make()
    c, =await extra_users("c@example.com")
    f_id=await feedback_make(g_l_id, b)

    assert (await report_feedback(client, f_id, c)).json() == {"counted": True}
    assert (await feedback_row(f_id)).status == "hidden"


# 주인은 자기 목록의 의견·답글을 숨길 수 있고, 다른 사람은 못 한다
@pytest.mark.asyncio
async def test_owner_hide_feedback_and_other_user_cannot(client):
    a, b, _d_id, g_l_id=await scene_make()
    c, =await extra_users("c@example.com")
    f_b=await feedback_make(g_l_id, b, body="나쁜 글")
    f_reply=await feedback_make(g_l_id, a, body="답글", parent_id=f_b)
    f_c=await feedback_make(g_l_id, c, body="다른 글")

    # 작성자 본인·다른 사용자는 403
    for user in (b, c):
        response=await client.post(f"/api/feedbacks/{f_b}/hide", headers=auth_header(user))
        assert response.status_code == 403
        assert "주인" in response.json()["detail"]

    assert (await feedback_row(f_b)).status == "visible"

    # 다른 목록의 주인도 403
    other_owner=(await extra_users("o@example.com"))[0]
    other_deploy=await deploy_make(other_owner)
    await listing_make(other_deploy, other_owner)
    assert (await client.post(f"/api/feedbacks/{f_b}/hide", headers=auth_header(other_owner))).status_code == 403

    # 없는 의견은 404
    assert (await client.post("/api/feedbacks/99999/hide", headers=auth_header(a))).status_code == 404

    # 주인은 숨긴다 - 두 번 해도 200
    first=await client.post(f"/api/feedbacks/{f_b}/hide", headers=auth_header(a))
    assert first.status_code == 200 and "message" in first.json()
    assert (await client.post(f"/api/feedbacks/{f_b}/hide", headers=auth_header(a))).status_code == 200
    assert (await feedback_row(f_b)).status == "hidden"

    # 부모를 숨기면 답글도 방문자에게 안 보인다 (읽을 때 적용) - 의견 수에는 다른 글만
    visitor=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert [item["f_id"] for item in visitor["feedbacks"]] == [f_c]
    assert visitor["feedback_count"] == 1
    assert (await feedback_row(f_reply)).status == "visible"

    # 주인 답글도 숨길 수 있다
    assert (await client.post(f"/api/feedbacks/{f_reply}/hide", headers=auth_header(a))).status_code == 200
    assert (await feedback_row(f_reply)).status == "hidden"


# 숨겨진 목록은 주인이 공개를 끄거나 고쳐서 되살릴 수 없다 - 409 (끄고 다시 켜면 숨김이 풀리는 우회 차단)
@pytest.mark.asyncio
async def test_hidden_listing_cannot_unpublish_or_edit_409(client):
    from features.gallery.services import Gallery_Service

    a, _b, d_id, _g=await scene_make()
    g_l_id=(await publish(client, d_id, a, {"title": "원래 제목", "description": "원래 소개"})).json()["g_l_id"]

    await listing_set(g_l_id, hidden_at=Gallery_Service.services_gallery_now())

    deleted=await client.delete(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))
    assert deleted.status_code == 409
    assert "숨" in deleted.json()["detail"]

    edited=await publish(client, d_id, a, {"title": "바꾼 제목", "description": "바꾼 소개"})
    assert edited.status_code == 409
    assert "숨" in edited.json()["detail"]

    row=await listing_row(g_l_id)
    assert row is not None and row.hidden_at is not None and row.title == "원래 제목"


# 의견 수는 공개 화면이 보여 주는 수와 같다 - 숨긴 글·숨긴 부모의 답글은 빠진다 (카드·상세·내 상태 모두)
@pytest.mark.asyncio
async def test_feedback_count_matches_public_view(client):
    a, b, d_id, g_l_id=await scene_make()
    c, =await extra_users("c@example.com")

    top_ok=await feedback_make(g_l_id, b)
    await feedback_make(g_l_id, a, parent_id=top_ok)
    await feedback_make(g_l_id, a, parent_id=top_ok, status="hidden")
    top_hidden=await feedback_make(g_l_id, c, status="hidden")
    await feedback_make(g_l_id, a, parent_id=top_hidden)
    await feedback_make(g_l_id, c)

    def shown(items):
        return sum(1 + shown(item["replies"]) for item in items)

    detail=(await client.get(f"/api/gallery/{g_l_id}")).json()
    assert shown(detail["feedbacks"]) == 3
    assert detail["feedback_count"] == 3
    assert (await client.get("/api/gallery")).json()[0]["feedback_count"] == 3
    assert (await client.get(f"/api/deploys/{d_id}/gallery", headers=auth_header(a))).json()["feedback_count"] == 3


# 끔 모드 - 토큰이 없으면 쓰기 네 길 모두 한국어 401, 토큰이 있으면 쓸 수 있다
@pytest.mark.asyncio
async def test_off_mode_write_401(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", False)
    _a, b, _d_id, g_l_id=await scene_make()
    f_id=await feedback_make(g_l_id, b)

    calls=[("post", f"/api/gallery/{g_l_id}/feedbacks", {"kind": "comment", "body": "내용"}),
           ("post", f"/api/feedbacks/{f_id}/report", {}),
           ("post", f"/api/gallery/{g_l_id}/report", {}),
           ("post", f"/api/feedbacks/{f_id}/hide", None)]

    for method, path, payload in calls:
        kwargs={"json": payload} if payload is not None else {}
        response=await getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, path
        assert response.json()["detail"] == "로그인이 필요합니다"

    from features.gallery.models import Feedback, Feedback_Report, Listing_Report

    assert await rows_count(Feedback) == 1
    assert await rows_count(Feedback_Report) == 0 and await rows_count(Listing_Report) == 0

    # 끔 모드에서도 로그인 토큰이 있으면 쓸 수 있다
    assert (await post_feedback(client, g_l_id, b)).status_code == 201


# 개인 토큰(MCP)으로는 쓸 수 없다 - 403
@pytest.mark.asyncio
async def test_feedback_with_pat_forbidden(client, monkeypatch):
    from features.auth.services import Auth_Service
    from features.auth.scheme import Current_User

    _a, b, _d_id, g_l_id=await scene_make()

    async def fake_bearer(request, db):
        return Current_User(u_id=b, via="pat")

    monkeypatch.setattr(Auth_Service, "services_auth_bearer_user", staticmethod(fake_bearer))
    response=await client.post(f"/api/gallery/{g_l_id}/feedbacks", json={"kind": "comment", "body": "내용"}, headers={"Authorization": "Bearer dwp_x"})
    assert response.status_code == 403

    from features.gallery.models import Feedback

    assert await rows_count(Feedback) == 0
