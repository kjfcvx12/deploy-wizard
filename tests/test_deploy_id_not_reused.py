import pytest

from sqlalchemy import delete

from shared.database import Base, async_engine, AsyncSessionLocal

from features.deploys.models import Deploy


# 새 배포 한 건을 만들어 번호를 돌려준다
async def add_deploy(db):
    deploy=Deploy(repo_url="https://github.com/o/r")
    db.add(deploy)
    await db.commit()
    await db.refresh(deploy)
    return deploy.d_id


# 마지막 행을 지운 뒤 새로 만든 배포는 지운 번호를 다시 쓰지 않는다
@pytest.mark.asyncio
async def test_deploy_id_not_reused_after_delete():
    import main  # noqa: F401  (모든 표가 등록되게 한다)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        first=await add_deploy(db)
        second=await add_deploy(db)
        assert (first, second)==(1, 2)

        await db.execute(delete(Deploy).where(Deploy.d_id==second))
        await db.commit()

        third=await add_deploy(db)
        assert third != second
        assert third == 3
