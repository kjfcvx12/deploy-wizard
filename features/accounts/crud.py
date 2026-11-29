from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, delete, type_coerce, Text

from shared.ownership import owner_where

from features.accounts.models import Aws_Account, Github_Installation, Connection


class Aws_Account_Crud:

    # 전 AWS 계정 조회 (최신순) - u_id 를 주면 그 사용자 것만
    @staticmethod
    async def crud_aws_account_get_all(db:AsyncSession, u_id:int|None=None) -> list[Aws_Account]:
        result=await db.execute(owner_where(select(Aws_Account), Aws_Account.u_id, u_id).order_by(Aws_Account.a_id.desc()))
        return result.scalars().all()


    # 한 사용자의 AWS 계정 번호 후보 (최신순) - owner_where 와 달리 u_id 가 None 이어도 거르지 않고 주인 없는 행만 (끔 모드의 행). 번호 조회가 남의 행을 읽지 않게 한다
    # 암호 열(role_arn, aws_account_id)은 풀지 않은 원문(type_coerce)으로 읽는다 - 한 행이 해독되지 않아도 나머지 행을 읽을 수 있게, 풀기는 서비스가 행마다 한다
    @staticmethod
    async def crud_aws_account_get_lookup_rows(db:AsyncSession, u_id:int|None) -> list:
        owner=Aws_Account.u_id.is_(None) if u_id is None else Aws_Account.u_id == u_id
        result=await db.execute(select(Aws_Account.a_id, Aws_Account.label, Aws_Account.status,
                                       type_coerce(Aws_Account.role_arn, Text).label("role_arn_raw"),
                                       type_coerce(Aws_Account.aws_account_id, Text).label("aws_account_id_raw"))
                                .where(owner).order_by(Aws_Account.a_id.desc()))
        return result.all()


    # AWS 계정 a_id 찾기 - u_id 를 주면 그 사용자 것일 때만
    @staticmethod
    async def crud_aws_account_get_by_id(db:AsyncSession, a_id:int, u_id:int|None=None) -> Aws_Account | None:
        result=await db.execute(owner_where(select(Aws_Account).filter(Aws_Account.a_id == a_id), Aws_Account.u_id, u_id))
        return result.scalars().first()


    # AWS 계정 생성 - role_arn 은 아직 없는 pending 상태로. u_id 는 만든 사용자 (인증 끔이면 None)
    @staticmethod
    async def crud_aws_account_create(db:AsyncSession, label:str, region:str|None, external_id_encrypted:str, u_id:int|None=None) -> Aws_Account:
        db_account=Aws_Account(label=label, region=region, external_id_encrypted=external_id_encrypted, status='pending', u_id=u_id)
        db.add(db_account)
        await db.flush()
        return db_account


    # AWS 계정 업데이트 - role_arn 등록, 검증 결과 저장에 쓴다
    @staticmethod
    async def crud_aws_account_update(db:AsyncSession, a_id:int, update_data:dict) -> Aws_Account | None:
        db_account=await db.get(Aws_Account, a_id)

        if db_account:
            for key, value in update_data.items():
                setattr(db_account, key, value)

            await db.flush()
            return db_account

        return None


    # AWS 계정 삭제
    @staticmethod
    async def crud_aws_account_delete(db:AsyncSession, a_id:int) -> Aws_Account | None:
        db_account=await db.get(Aws_Account, a_id)
        if db_account:
            await db.delete(db_account)
            await db.flush()
            return db_account
        return None


    # 사용자의 AWS 계정 a_id 를 고르는 하위 쿼리 - 계정 삭제가 참조를 뗄 때 쓴다
    @staticmethod
    def crud_aws_account_ids_by_u_id(u_id:int):
        return select(Aws_Account.a_id).where(Aws_Account.u_id == u_id)


    # 사용자의 AWS 계정 기록 전부 삭제 - 계정 삭제용 (AWS 쪽 스택은 건드리지 않는다). 반환: 지운 수
    @staticmethod
    async def crud_aws_account_delete_by_u_id(db:AsyncSession, u_id:int) -> int:
        result=await db.execute(delete(Aws_Account).where(Aws_Account.u_id == u_id).execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


class Github_Installation_Crud:

    # 전 GitHub 설치 조회 (최신순) - u_id 를 주면 그 사용자 것만
    @staticmethod
    async def crud_github_installation_get_all(db:AsyncSession, u_id:int|None=None) -> list[Github_Installation]:
        result=await db.execute(owner_where(select(Github_Installation), Github_Installation.u_id, u_id).order_by(Github_Installation.g_id.desc()))
        return result.scalars().all()


    # GitHub 설치 g_id 찾기 - u_id 를 주면 그 사용자 것일 때만
    @staticmethod
    async def crud_github_installation_get_by_id(db:AsyncSession, g_id:int, u_id:int|None=None) -> Github_Installation | None:
        result=await db.execute(owner_where(select(Github_Installation).filter(Github_Installation.g_id == g_id), Github_Installation.u_id, u_id))
        return result.scalars().first()


    # GitHub installation_id 로 찾기 (콜백·웹훅에서 쓴다)
    @staticmethod
    async def crud_github_installation_get_by_installation_id(db:AsyncSession, installation_id:int) -> Github_Installation | None:
        result=await db.execute(select(Github_Installation).filter(Github_Installation.installation_id == installation_id))
        return result.scalars().first()


    # 설치 정보 upsert - 이미 있으면 계정 정보만 갱신(주인은 그대로), 새로 만들 때만 u_id 를 주인으로. claim_verified_at 을 주면 확인 시각으로 적는다
    # u_id 를 줬는데 이미 있는 행의 주인이 다르면(경쟁에서 진 쪽, 주인 없는 옛 행 포함) 아무것도 바꾸지 않고 그 행을 그대로 돌려준다 - 호출한 쪽이 주인을 비교해 github_taken 으로 닫는다
    @staticmethod
    async def crud_github_installation_upsert(db:AsyncSession, installation_id:int, account_login:str,
                                              account_type:str|None, repository_selection:str|None, u_id:int|None=None,
                                              claim_verified_at:datetime|None=None) -> Github_Installation:
        db_installation=await Github_Installation_Crud.crud_github_installation_get_by_installation_id(db, installation_id)

        if db_installation and u_id is not None and db_installation.u_id != u_id:
            return db_installation

        if db_installation:
            db_installation.account_login=account_login
            db_installation.account_type=account_type
            db_installation.repository_selection=repository_selection
            db_installation.status='active'
            db_installation.suspended_at=None
            if claim_verified_at is not None:
                db_installation.claim_verified_at=claim_verified_at
        else:
            db_installation=Github_Installation(installation_id=installation_id, account_login=account_login,
                                                account_type=account_type, repository_selection=repository_selection, u_id=u_id,
                                                claim_verified_at=claim_verified_at)
            db.add(db_installation)

        await db.flush()
        return db_installation


    # 설치 상태 갱신 - 토큰 발급 실패로 suspended/revoked 를 알게 됐을 때
    @staticmethod
    async def crud_github_installation_update_status(db:AsyncSession, g_id:int, status:str, suspended_at=None) -> Github_Installation | None:
        db_installation=await db.get(Github_Installation, g_id)
        if db_installation:
            db_installation.status=status
            db_installation.suspended_at=suspended_at
            await db.flush()
            return db_installation
        return None


    # 설치 삭제
    @staticmethod
    async def crud_github_installation_delete(db:AsyncSession, g_id:int) -> Github_Installation | None:
        db_installation=await db.get(Github_Installation, g_id)
        if db_installation:
            await db.delete(db_installation)
            await db.flush()
            return db_installation
        return None


    # 사용자의 GitHub 설치 g_id 를 고르는 하위 쿼리 - 계정 삭제가 참조를 뗄 때 쓴다
    @staticmethod
    def crud_github_installation_ids_by_u_id(u_id:int):
        return select(Github_Installation.g_id).where(Github_Installation.u_id == u_id)


    # 사용자의 GitHub 설치 기록 전부 삭제 - 계정 삭제용 (GitHub 앱 설치 자체는 건드리지 않는다). 반환: 지운 수
    @staticmethod
    async def crud_github_installation_delete_by_u_id(db:AsyncSession, u_id:int) -> int:
        result=await db.execute(delete(Github_Installation).where(Github_Installation.u_id == u_id).execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


class Connection_Crud:

    # 전 연결 블록 조회 (만든 순) - u_id 를 주면 그 사용자 것만
    @staticmethod
    async def crud_connection_get_all(db:AsyncSession, u_id:int|None=None) -> list[Connection]:
        result=await db.execute(owner_where(select(Connection), Connection.u_id, u_id).order_by(Connection.c_id))
        return result.scalars().all()


    # 연결 블록 c_id 찾기 - u_id 를 주면 그 사용자 것일 때만
    @staticmethod
    async def crud_connection_get_by_id(db:AsyncSession, c_id:int, u_id:int|None=None) -> Connection | None:
        result=await db.execute(owner_where(select(Connection).filter(Connection.c_id == c_id), Connection.u_id, u_id))
        return result.scalars().first()


    # 연결 블록 생성 - 보통 빈 블록으로 만들고, 블록 도입 전 AWS 계정을 옮길 때만 aws_account_id 를 준다. u_id 는 주인
    @staticmethod
    async def crud_connection_create(db:AsyncSession, label:str, aws_account_id:int|None=None, u_id:int|None=None) -> Connection:
        db_connection=Connection(label=label, aws_account_id=aws_account_id, u_id=u_id)
        db.add(db_connection)
        await db.flush()
        return db_connection


    # 연결 블록 업데이트 - AWS 계정·GitHub 설치를 잇거나 뗀다
    @staticmethod
    async def crud_connection_update(db:AsyncSession, c_id:int, update_data:dict) -> Connection | None:
        db_connection=await db.get(Connection, c_id)

        if db_connection:
            for key, value in update_data.items():
                setattr(db_connection, key, value)

            await db.flush()
            return db_connection

        return None


    # 연결 블록 삭제
    @staticmethod
    async def crud_connection_delete(db:AsyncSession, c_id:int) -> Connection | None:
        db_connection=await db.get(Connection, c_id)
        if db_connection:
            await db.delete(db_connection)
            await db.flush()
            return db_connection
        return None


    # AWS 계정들(하위 쿼리 가능)을 가리키던 블록은 주인이 누구든 거기서 뗀다 - 계정 삭제용
    @staticmethod
    async def crud_connection_unlink_aws_accounts(db:AsyncSession, a_ids) -> int:
        result=await db.execute(update(Connection).where(Connection.aws_account_id.in_(a_ids)).values(aws_account_id=None).execution_options(synchronize_session=False))
        return result.rowcount


    # GitHub 설치들(하위 쿼리 가능)을 가리키던 블록은 주인이 누구든 거기서 뗀다 - 계정 삭제용
    @staticmethod
    async def crud_connection_unlink_github_installations(db:AsyncSession, g_ids) -> int:
        result=await db.execute(update(Connection).where(Connection.github_installation_id.in_(g_ids)).values(github_installation_id=None).execution_options(synchronize_session=False))
        return result.rowcount


    # 사용자의 연결 블록 전부 삭제 - 계정 삭제용. 반환: 지운 수
    @staticmethod
    async def crud_connection_delete_by_u_id(db:AsyncSession, u_id:int) -> int:
        result=await db.execute(delete(Connection).where(Connection.u_id == u_id).execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


    # AWS 계정이 지워질 때 - 그 계정을 가리키던 블록에서 뗀다
    @staticmethod
    async def crud_connection_unlink_aws_account(db:AsyncSession, a_id:int) -> None:
        await db.execute(update(Connection).where(Connection.aws_account_id == a_id).values(aws_account_id=None))
        await db.flush()


    # GitHub 설치가 지워질 때 - 그 설치를 가리키던 블록에서 뗀다
    @staticmethod
    async def crud_connection_unlink_github_installation(db:AsyncSession, g_id:int) -> None:
        await db.execute(update(Connection).where(Connection.github_installation_id == g_id).values(github_installation_id=None))
        await db.flush()
