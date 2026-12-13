from sqlalchemy import select, func

from shared.database import Base, async_engine, AsyncSessionLocal

from auth_helpers import make_user, auth_header


# 갤러리 시험 공용 도우미 - 표 새로 만들기, 배포·목록·의견 줄 바로 만들기, 사용자·장면·요청 도우미 (시험 파일끼리 서로 가져오지 않게 여기에 모은다)

EMAIL_A="a@example.com"
EMAIL_B="b@example.com"
BODY={"title": "내 서비스", "description": "한 줄 소개입니다"}


# 모든 표를 지우고 다시 만든다 - 시험마다 깨끗한 DB 로 시작
async def db_reset() -> None:
    # 갤러리 표의 FK 가 가리키는 deploys 와 그 FK 사슬(accounts 등)을 Base.metadata 에 올린다 - 단독 실행에서도 create_all 이 되게
    from features.accounts import models as account_models  # noqa: F401
    from features.deploys import models as deploy_models  # noqa: F401
    from features.envvars import models as envvar_models  # noqa: F401
    from features.health import models as health_models  # noqa: F401
    from features.incidents import models as incident_models  # noqa: F401
    from features.notifications import models as notification_models  # noqa: F401
    from features.databases import models as database_models  # noqa: F401
    from features.gallery import models as gallery_models  # noqa: F401 - 갤러리 표를 Base.metadata 에 올린다

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)


# 배포 행을 바로 만든다 - 반환: d_id
async def deploy_make(u_id:int|None, status:str="running", endpoint:str|None="https://svc.example.com") -> int:
    from features.deploys.models import Deploy

    async with AsyncSessionLocal() as db:
        db_deploy=Deploy(repo_url="https://github.com/o/r", status=status, u_id=u_id, service_name="svc", endpoint=endpoint)
        db.add(db_deploy)
        await db.commit()
        return db_deploy.d_id


# 갤러리 목록 줄을 바로 만든다 - 반환: g_l_id
async def listing_make(d_id:int, u_id:int, title:str="제목", description:str="소개") -> int:
    from features.gallery.models import Gallery_Listing

    async with AsyncSessionLocal() as db:
        db_listing=Gallery_Listing(d_id=d_id, u_id=u_id, title=title, description=description)
        db.add(db_listing)
        await db.commit()
        return db_listing.g_l_id


# 의견 줄을 바로 만든다 - 반환: f_id
async def feedback_make(g_l_id:int, u_id:int, body:str="의견", kind:str="comment", status:str="visible", parent_id:int|None=None) -> int:
    from features.gallery.models import Feedback

    async with AsyncSessionLocal() as db:
        db_feedback=Feedback(g_l_id=g_l_id, u_id=u_id, body=body, kind=kind, status=status, parent_id=parent_id)
        db.add(db_feedback)
        await db.commit()
        return db_feedback.f_id


# 사용자 A·B 를 만든다 - 반환: (A, B)
async def users_make() -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        a=await make_user(db, EMAIL_A)
        b=await make_user(db, EMAIL_B)

    return a, b


# 사용자를 더 만든다 - 반환: [u_id, ...]
async def extra_users(*emails:str) -> list[int]:
    async with AsyncSessionLocal() as db:
        return [await make_user(db, email) for email in emails]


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
