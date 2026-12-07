from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete

from features.databases.models import Deploy_Database


class Database_Crud:

    # 배포의 DB 한 건 조회
    @staticmethod
    async def crud_database_get_by_d_id(db:AsyncSession, d_id:int) -> Deploy_Database | None:
        result=await db.execute(select(Deploy_Database).where(Deploy_Database.d_id == d_id))
        return result.scalars().first()


    # 여러 배포의 DB 줄을 한 번에 조회 - 목록 화면이 배포마다 쿼리하지 않게
    @staticmethod
    async def crud_database_get_by_d_ids(db:AsyncSession, d_ids:list[int]) -> list[Deploy_Database]:
        if not d_ids:
            return []
        result=await db.execute(select(Deploy_Database).where(Deploy_Database.d_id.in_(d_ids)))
        return result.scalars().all()


    # 모든 DB 줄 - 작업 종료가 AWS 에 남은 DB 자원이 기록에 있는지 맞춰 볼 때 쓴다
    @staticmethod
    async def crud_database_get_all(db:AsyncSession) -> list[Deploy_Database]:
        result=await db.execute(select(Deploy_Database))
        return result.scalars().all()


    # 배포들(번호 목록 또는 하위 쿼리)의 DB 줄 지우기 - 배포 기록을 지울 때 같이 부른다 (SQLite 는 ON DELETE CASCADE 를 지키지 않고 배포 번호는 다시 쓰인다). flush 까지
    @staticmethod
    async def crud_database_delete_by_d_ids(db:AsyncSession, d_ids) -> int:
        result=await db.execute(delete(Deploy_Database).where(Deploy_Database.d_id.in_(d_ids)).execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


    # DB 줄 만들기
    @staticmethod
    async def crud_database_create(db:AsyncSession, data:dict) -> Deploy_Database:
        db_database=Deploy_Database(**data)
        db.add(db_database)
        await db.flush()
        return db_database


    # DB 줄 갱신 - 없으면 None
    @staticmethod
    async def crud_database_update(db:AsyncSession, d_id:int, data:dict) -> Deploy_Database | None:
        db_database=await Database_Crud.crud_database_get_by_d_id(db, d_id)

        if db_database:

            for key, value in data.items():
                setattr(db_database, key, value)

            await db.flush()

        return db_database
