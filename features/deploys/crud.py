from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, delete, or_, and_, not_, func
from datetime import datetime, timezone

from shared.ownership import owner_where

from features.deploys.models import Deploy, Deploy_Log, Deploy_Issue, Deploy_Release, Deploy_Run_Period
from features.deploys.scheme import Deploy_Create


class Deploy_Crud:

    # 모든 배포 조회 (삭제된 것 제외, 최신순) - u_id 를 주면 그 사용자 것만 (백그라운드는 주지 않는다)
    @staticmethod
    async def crud_deploy_get_all(db: AsyncSession, u_id:int|None=None) -> list[Deploy]:
        query=(select(Deploy)
               .where(Deploy.status != 'deleted')
               .order_by(Deploy.d_id.desc()))
        result=await db.execute(owner_where(query, Deploy.u_id, u_id))
        return result.scalars().all()


    # 배포 d_id 찾기 - u_id 를 주면 그 사용자 것일 때만
    @staticmethod
    async def crud_deploy_get_by_d_id(db:AsyncSession, d_id:int, u_id:int|None=None) -> Deploy | None:
        result = await db.execute(owner_where(select(Deploy).filter(Deploy.d_id == d_id), Deploy.u_id, u_id))
        return result.scalars().first()


    # 여러 배포 d_id 로 한꺼번에 찾기 - 주인을 보지 않는다 (갤러리 공개 목록의 읽기 전용 조회)
    @staticmethod
    async def crud_deploy_get_by_d_ids(db:AsyncSession, d_ids:list[int]) -> list[Deploy]:
        if not d_ids:
            return []

        result=await db.execute(select(Deploy).where(Deploy.d_id.in_(d_ids)))
        return result.scalars().all()


    # 특정 상태들의 배포 찾기
    @staticmethod
    async def crud_deploy_get_by_status(db:AsyncSession, statuses:list[str]) -> list[Deploy]:
        result = await db.execute(select(Deploy).filter(Deploy.status.in_(statuses)))
        return result.scalars().all()


    # 배포 생성 - u_id 는 만든 사용자 (인증 끔이면 None)
    @staticmethod
    async def crud_deploy_create(db:AsyncSession, deploy: Deploy_Create, u_id:int|None=None, aws_binding:str|None=None) -> Deploy:
        db_deploy=Deploy(**deploy.model_dump(), status='queued', u_id=u_id, aws_binding=aws_binding)
        db.add(db_deploy)
        await db.flush()
        return db_deploy


    # 배포 업데이트 - 파이프라인이 단계마다 부른다
    @staticmethod
    async def crud_deploy_update(db:AsyncSession, d_id:int, update_data:dict)->Deploy|None:
        db_deploy=await db.get(Deploy, d_id)

        if db_deploy:
            # 가동 구간 판정용 - 바꾸기 전 값을 기억한다
            old_running=db_deploy.running_since
            old_spec=(db_deploy.cpu, db_deploy.memory)

            for key, value in update_data.items():
                setattr(db_deploy, key, value)

            await db.flush()

            # 가동 구간 기록 - running_since 가 서면 열고, 지면 닫고, 떠 있는 채 사양이 바뀌면 닫고 새로 연다
            if old_running is None and db_deploy.running_since is not None:
                await Deploy_Crud.crud_deploy_run_period_open(db, db_deploy, db_deploy.running_since)
            elif old_running is not None and db_deploy.running_since is None:
                await Deploy_Crud.crud_deploy_run_period_close(db, d_id, datetime.now(timezone.utc).replace(tzinfo=None))
            elif db_deploy.running_since is not None and old_spec != (db_deploy.cpu, db_deploy.memory):
                if await Deploy_Crud.crud_deploy_run_period_has_open(db, d_id):
                    at=datetime.now(timezone.utc).replace(tzinfo=None)
                    await Deploy_Crud.crud_deploy_run_period_close(db, d_id, at)
                    await Deploy_Crud.crud_deploy_run_period_open(db, db_deploy, at)

            return db_deploy

        return None


    # 배포 기록 삭제
    @staticmethod
    async def crud_deploy_delete(db:AsyncSession , d_id:int)->Deploy|None:
        db_deploy = await db.get(Deploy, d_id)
        if db_deploy:
            await db.delete(db_deploy)
            await db.flush()
            return db_deploy
        return None


    # 로그 여러 줄 생성
    @staticmethod
    async def crud_deploy_log_create_many(db:AsyncSession, logs:list[dict]) -> int:
        db.add_all([Deploy_Log(**log) for log in logs])
        await db.flush()
        return len(logs)


    # 로그 조회 - after 이후 것만 (폴링용)
    @staticmethod
    async def crud_deploy_log_get_after(db:AsyncSession, d_id:int, after:int=0, size:int=500) -> list[Deploy_Log]:
        query=(select(Deploy_Log)
               .where(Deploy_Log.d_id==d_id, Deploy_Log.d_l_id > after)
               .order_by(Deploy_Log.d_l_id.asc())
               .limit(size))

        result=await db.execute(query)

        return result.scalars().all()


    # 실패 지점 로그 마지막 부분 - 에러 해설 재료
    @staticmethod
    async def crud_deploy_log_get_tail(db:AsyncSession, d_id:int, size:int=80) -> list[Deploy_Log]:
        query=(select(Deploy_Log)
               .where(Deploy_Log.d_id==d_id)
               .order_by(Deploy_Log.d_l_id.desc())
               .limit(size))

        result=await db.execute(query)

        return list(reversed(result.scalars().all()))


    # 문제 이력 남기기 - 실패마다 하나씩, 다시 배포해도 지워지지 않는다
    @staticmethod
    async def crud_deploy_issue_create(db:AsyncSession, d_id:int, step:str, error_msg:str, explain:str|None) -> Deploy_Issue:
        db_issue=Deploy_Issue(d_id=d_id, step=step, error_msg=error_msg, explain=explain)
        db.add(db_issue)
        await db.flush()
        return db_issue


    # 문제 이력 조회 - 최신순
    @staticmethod
    async def crud_deploy_issue_get_by_d_id(db:AsyncSession, d_id:int) -> list[Deploy_Issue]:
        result=await db.execute(select(Deploy_Issue)
                                .where(Deploy_Issue.d_id==d_id)
                                .order_by(Deploy_Issue.d_i_id.desc()))
        return result.scalars().all()


    # AWS 계정 연결이 끊길 때 - 그 계정을 쓰던 배포는 남기고 연결만 뗀다. 묶음은 account 로 남겨 서버 계정으로 오해하지 않게 한다
    @staticmethod
    async def crud_deploy_unlink_aws_account(db:AsyncSession, a_id:int) -> int:
        result=await db.execute(update(Deploy).where(Deploy.aws_account_id==a_id).values(aws_account_id=None, aws_binding='account'))
        return result.rowcount


    # 그 AWS 계정을 쓰는 배포 중 AWS 리소스(서비스·이미지)가 남은 것의 수 - 지운(deleted) 배포는 뺀다
    @staticmethod
    async def crud_deploy_count_with_resources(db:AsyncSession, a_id:int) -> int:
        result=await db.execute(select(func.count()).select_from(Deploy)
                                .where(Deploy.aws_account_id==a_id, Deploy.status != 'deleted',
                                       or_(Deploy.service_arn.isnot(None), Deploy.repository_name.isnot(None))))
        return int(result.scalar_one())


    # GitHub 설치가 끊길 때 - 그 설치를 쓰던 배포는 남기고 연결만 뗀다
    @staticmethod
    async def crud_deploy_unlink_github_installation(db:AsyncSession, g_id:int) -> int:
        result=await db.execute(update(Deploy).where(Deploy.github_installation_id==g_id).values(github_installation_id=None))
        return result.rowcount


    # 폴링 대상 - 떠 있는 배포만 (진행 중·삭제된 것 제외)
    @staticmethod
    async def crud_deploy_get_pollable(db:AsyncSession) -> list[Deploy]:
        result=await db.execute(select(Deploy).filter(Deploy.status == 'running'))
        return result.scalars().all()


    # 예정 시간 초과를 따져 볼 배포 - running 이고 예정 시간·시작 시각이 있고 아직 알리지 않은 것
    @staticmethod
    async def crud_deploy_get_plan_candidates(db:AsyncSession) -> list[Deploy]:
        result=await db.execute(select(Deploy).filter(Deploy.status == 'running', Deploy.planned_hours.is_not(None),
                                                      Deploy.running_since.is_not(None), Deploy.plan_notified_at.is_(None)))
        return result.scalars().all()


    # 가동 중 표시(running_since)가 있는 배포 - 상태와 상관없이 (실패했어도 서비스가 살아 있을 수 있다)
    @staticmethod
    async def crud_deploy_get_running_since_set(db:AsyncSession) -> list[Deploy]:
        result=await db.execute(select(Deploy).where(Deploy.running_since.is_not(None)))
        return result.scalars().all()


    # 레포 주소로 배포 찾기 (웹훅 매칭용) - 브랜치 비교는 services 레이어에서
    @staticmethod
    async def crud_deploy_get_by_repo_url(db:AsyncSession, repo_url:str) -> list[Deploy]:
        result=await db.execute(select(Deploy).filter(Deploy.repo_url == repo_url, Deploy.status != 'deleted'))
        return result.scalars().all()


    # 현재(current) 릴리스 조회 - 배포마다 최대 하나
    @staticmethod
    async def crud_deploy_release_get_current(db:AsyncSession, d_id:int) -> Deploy_Release | None:
        result=await db.execute(select(Deploy_Release)
                                .where(Deploy_Release.d_id == d_id, Deploy_Release.state == 'current')
                                .order_by(Deploy_Release.d_r_id.desc()))
        return result.scalars().first()


    # 되돌리기 대상 조회 - 직전(previous) 중 가장 최근 것. 이미지 주소가 빈 행은 쓸 수 없으니 건너뛴다
    @staticmethod
    async def crud_deploy_release_get_previous(db:AsyncSession, d_id:int) -> Deploy_Release | None:
        result=await db.execute(select(Deploy_Release)
                                .where(Deploy_Release.d_id == d_id, Deploy_Release.state == 'previous',
                                       Deploy_Release.image_uri.is_not(None), Deploy_Release.image_uri != '')
                                .order_by(Deploy_Release.d_r_id.desc()))
        return result.scalars().first()


    # 릴리스 상태 한꺼번에 바꾸기 - 배포의 from_state 인 행을 to_state 로 (failed 같은 다른 상태는 건드리지 않는다)
    @staticmethod
    async def crud_deploy_release_move_state(db:AsyncSession, d_id:int, from_state:str, to_state:str) -> int:
        result=await db.execute(update(Deploy_Release)
                                .where(Deploy_Release.d_id == d_id, Deploy_Release.state == from_state)
                                .values(state=to_state))
        return result.rowcount


    # 릴리스 한 줄 쌓기
    @staticmethod
    async def crud_deploy_release_create(db:AsyncSession, d_id:int, commit_sha:str|None, image_uri:str, state:str='current') -> Deploy_Release:
        db_release=Deploy_Release(d_id=d_id, commit_sha=commit_sha, image_uri=image_uri, state=state)
        db.add(db_release)
        await db.flush()
        return db_release


    # 릴리스의 정상 확인 시각 기록 - 비어 있을 때만 채운다
    @staticmethod
    async def crud_deploy_release_mark_healthy(db:AsyncSession, d_r_id:int, healthy_since:datetime) -> int:
        result=await db.execute(update(Deploy_Release)
                                .where(Deploy_Release.d_r_id == d_r_id, Deploy_Release.healthy_since.is_(None))
                                .values(healthy_since=healthy_since))
        return result.rowcount


    # 배포의 state 인 릴리스들의 정상 확인 시각을 비운다 - 이미지를 지운 뒤에는 다시 확인되기 전까지 정상 버전이 아니다
    @staticmethod
    async def crud_deploy_release_clear_healthy(db:AsyncSession, d_id:int, state:str) -> int:
        result=await db.execute(update(Deploy_Release)
                                .where(Deploy_Release.d_id == d_id, Deploy_Release.state == state)
                                .values(healthy_since=None))
        return result.rowcount


    # 릴리스 한 줄의 상태 바꾸기
    @staticmethod
    async def crud_deploy_release_set_state(db:AsyncSession, d_r_id:int, state:str) -> int:
        result=await db.execute(update(Deploy_Release).where(Deploy_Release.d_r_id == d_r_id).values(state=state))
        return result.rowcount


    # 살아 있는 배포의 조건 - 상태가 live_statuses 안이거나, 실패했는데 서비스(service_arn)가 남은 것
    @staticmethod
    def crud_deploy_live_clause(live_statuses:list[str]):
        return or_(Deploy.status.in_(live_statuses),
                   and_(Deploy.status == 'failed', Deploy.service_arn.is_not(None), Deploy.service_arn != ''))


    # 사용자의 살아 있는 배포
    @staticmethod
    async def crud_deploy_get_live_by_u_id(db:AsyncSession, u_id:int, live_statuses:list[str]) -> list[Deploy]:
        result=await db.execute(select(Deploy)
                                .where(Deploy.u_id == u_id, Deploy_Crud.crud_deploy_live_clause(live_statuses))
                                .order_by(Deploy.d_id))
        return list(result.scalars().all())


    # 계정 삭제가 지울 배포의 d_id 를 고르는 하위 쿼리 - 사용자 것 중 살아 있지 않은 것. 파이썬에서 id 목록을 미리 만들지 않고 지우는 순간 이 조건으로 다시 판단한다
    @staticmethod
    def crud_deploy_forgettable_ids(u_id:int, live_statuses:list[str]):
        return select(Deploy.d_id).where(Deploy.u_id == u_id, not_(Deploy_Crud.crud_deploy_live_clause(live_statuses)))


    # 지울 배포가 남기는 ECR 저장소 후보 - (repository_name, image_uri). 삭제된(deleted) 배포는 저장소를 이미 지웠으니 뺀다
    @staticmethod
    async def crud_deploy_forgettable_images(db:AsyncSession, u_id:int, live_statuses:list[str]) -> list[tuple[str | None, str | None]]:
        result=await db.execute(select(Deploy.repository_name, Deploy.image_uri)
                                .where(Deploy.d_id.in_(Deploy_Crud.crud_deploy_forgettable_ids(u_id, live_statuses)), Deploy.status != 'deleted'))
        return [(row[0], row[1]) for row in result.all()]


    # 배포 번호 -> 레포 주소 - 사용자(u_id) 또는 AWS 계정(a_id)의 것 전부 (삭제됨 포함). 계정 삭제 응답이 남는 DB 자원을 알릴 때 쓴다
    @staticmethod
    async def crud_deploy_labels(db:AsyncSession, u_id:int|None=None, a_id:int|None=None) -> dict[int, str]:
        query=select(Deploy.d_id, Deploy.repo_url).order_by(Deploy.d_id)
        if u_id is not None:
            query=query.where(Deploy.u_id == u_id)
        if a_id is not None:
            query=query.where(Deploy.aws_account_id == a_id)
        result=await db.execute(query)
        return {row[0]: row[1] for row in result.all()}


    # 지울 배포의 로그·이슈·릴리스와 배포 기록 자체를 지운다 (SQLite 는 ON DELETE CASCADE 를 지키지 않아 자식부터 하나씩). 반환: 지운 배포 수
    @staticmethod
    async def crud_deploy_delete_forgettable(db:AsyncSession, u_id:int, live_statuses:list[str]) -> int:
        forgettable=Deploy_Crud.crud_deploy_forgettable_ids(u_id, live_statuses)

        for model in (Deploy_Log, Deploy_Issue, Deploy_Release, Deploy_Run_Period):
            await db.execute(delete(model).where(model.d_id.in_(forgettable)).execution_options(synchronize_session=False))

        result=await db.execute(delete(Deploy).where(Deploy.d_id.in_(forgettable)).execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


    # AWS 계정들(하위 쿼리 가능)을 쓰던 배포는 주인이 누구든 연결만 뗀다 - 계정 삭제용
    @staticmethod
    async def crud_deploy_unlink_aws_accounts(db:AsyncSession, a_ids) -> int:
        result=await db.execute(update(Deploy).where(Deploy.aws_account_id.in_(a_ids)).values(aws_account_id=None, aws_binding='account').execution_options(synchronize_session=False))
        return result.rowcount


    # GitHub 설치들(하위 쿼리 가능)을 쓰던 배포는 주인이 누구든 연결만 뗀다 - 계정 삭제용
    @staticmethod
    async def crud_deploy_unlink_github_installations(db:AsyncSession, g_ids) -> int:
        result=await db.execute(update(Deploy).where(Deploy.github_installation_id.in_(g_ids)).values(github_installation_id=None).execution_options(synchronize_session=False))
        return result.rowcount


    # 가동 구간 열기 - 사양·주인은 지금 배포 값을 복사한다
    @staticmethod
    async def crud_deploy_run_period_open(db:AsyncSession, deploy:Deploy, at:datetime) -> Deploy_Run_Period:
        db_period=Deploy_Run_Period(d_id=deploy.d_id, u_id=deploy.u_id, started_at=at, cpu=deploy.cpu, memory=deploy.memory)
        db.add(db_period)
        await db.flush()
        return db_period


    # 배포의 열린 가동 구간을 모두 닫는다 - 닫은 수를 돌려준다
    @staticmethod
    async def crud_deploy_run_period_close(db:AsyncSession, d_id:int, at:datetime) -> int:
        result=await db.execute(update(Deploy_Run_Period)
                                .where(Deploy_Run_Period.d_id==d_id, Deploy_Run_Period.ended_at.is_(None))
                                .values(ended_at=at)
                                .execution_options(synchronize_session=False))
        await db.flush()
        return result.rowcount


    # [start, end) 와 겹치는 가동 구간 - 열린 구간도 포함
    @staticmethod
    async def crud_deploy_run_period_overlapping(db:AsyncSession, start:datetime, end:datetime) -> list[Deploy_Run_Period]:
        result=await db.execute(select(Deploy_Run_Period)
                                .where(Deploy_Run_Period.started_at < end,
                                       or_(Deploy_Run_Period.ended_at.is_(None), Deploy_Run_Period.ended_at > start))
                                .order_by(Deploy_Run_Period.r_p_id))
        return result.scalars().all()


    # 이 배포에 열린 가동 구간이 있는지
    @staticmethod
    async def crud_deploy_run_period_has_open(db:AsyncSession, d_id:int) -> bool:
        result=await db.execute(select(Deploy_Run_Period.r_p_id).where(Deploy_Run_Period.d_id==d_id, Deploy_Run_Period.ended_at.is_(None)).limit(1))
        return result.scalars().first() is not None


    # 열린 가동 구간이 있는 배포의 d_id 들
    @staticmethod
    async def crud_deploy_run_period_open_d_ids(db:AsyncSession) -> set[int]:
        result=await db.execute(select(Deploy_Run_Period.d_id).where(Deploy_Run_Period.ended_at.is_(None)))
        return set(result.scalars().all())
