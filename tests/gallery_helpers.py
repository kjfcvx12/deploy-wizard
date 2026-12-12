from shared.database import Base, async_engine, AsyncSessionLocal


# 갤러리 시험 공용 도우미 - 표 새로 만들기, 배포·목록·의견 줄 바로 만들기 (사용자는 auth_helpers.make_user)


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
