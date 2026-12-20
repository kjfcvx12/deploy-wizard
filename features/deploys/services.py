import asyncio
import json
import logging
import math
import httpx
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from shared.masking import mask_text
from shared.settings import settings
from shared.database import AsyncSessionLocal

from features.deploys.crud import Deploy_Crud
from features.deploys.models import Deploy
from features.deploys.scheme import Deploy_Create, Deploy_Health, Deploy_Settings_Update, Deploy_Run_Usage, Deploy_Database_Answer
from features.deploys.pipeline import Deploy_Pipeline, Deploy_Log_Buffer, PROGRESS_STATUSES, LIVE_SNAPSHOT_FIELDS

from features.repos.services import Repo_Service
from features.repos.scheme import Repo_Remote
from features.express.services import Express_Service
from features.accounts.services import Aws_Account_Service, Github_Service, Aws_Binding_Error, AWS_BINDING_SERVER, AWS_BINDING_ACCOUNT
from features.envvars.services import Env_Service
from features.databases.scheme import Database_Choice
from features.databases.services import Database_Service, DB_RESTORABLE_STATES, DB_STOPPABLE_STATES, DB_DELETE_POLICIES
from features.incidents.services import Incident_Service
from features.pricing.services import Pricing_Service, MAX_PLANNED_HOURS

logger=logging.getLogger(__name__)


# 자동 복구 중에 배포가 바뀌어 되돌린 결과를 기록하지 않을 때 (409 의 detail)
DEPLOY_CHANGED_DETAIL="복구 중에 배포가 변경되어 기록을 반영하지 않았습니다"

# 요금이 나가거나 곧 나갈 수 있는 상태 - 파이프라인 진행 상태(deleting 포함) + running + needs_input. features/mcp/services.py 의 LIVE_STATUSES 와 같아야 한다 (tests/test_auth_delete.py 가 지킨다)
# 여기에 서비스(service_arn)가 남은 failed 가 더해진다 (멈춤은 ARN 을 지우고 생성 전 실패는 ARN 이 없다)
LIVE_STATUSES=frozenset(PROGRESS_STATUSES) | {'running', 'needs_input'}


# 백그라운드로 도는 DB 작업(멈춤·삭제) - 배포 번호 -> 작업. 참조를 잡고 있어야 중간에 사라지지 않고, 같은 배포의 작업이 겹치지 않는다 (작업이 끝나면 스스로 빠진다)
# DB 스냅샷·삭제·복원은 몇 분~몇십 분 걸려 요청 하나 안에서 기다릴 수 없다 (앱 15초·MCP 30초·ALB 60초)
DB_JOBS:dict[int, asyncio.Task]={}
DB_JOB_KINDS:dict[int, str]={}


# AWS 연결·서버 계정 허락 때문에 막힌 409 - 진행 중이라 막힌 같은 409 와 구분하려고 따로 둔다 (HTTPException 이라 라우터 동작은 그대로)
class Deploy_Aws_Blocked(HTTPException):
    pass


class Deploy_Service:

    # 전 배포 조회 - u_id 를 주면 그 사용자 것만 (라우터가 현재 사용자를 넘긴다)
    @staticmethod
    async def services_deploy_get_all(db:AsyncSession, u_id:int|None=None):
        deploys=await Deploy_Crud.crud_deploy_get_all(db, u_id)
        pending=await Env_Service.services_env_pending_many(db, [d.d_id for d in deploys])

        open_states=await Incident_Service.services_incident_open_states(db, [d.d_id for d in deploys])
        databases=await Database_Service.services_database_read_many(db, [d.d_id for d in deploys])

        for deploy in deploys:
            deploy.env_pending=pending[deploy.d_id]
            if deploy.app_mode == 'fullstack' and deploy.env_pending:
                deploy.env_pending=len(await Deploy_Service.services_deploy_env_pending_names(db, deploy))
            deploy.open_incident_id, deploy.open_incident_status=open_states[deploy.d_id]
            deploy.database=databases.get(deploy.d_id)

        return deploys


    # 배포 소유 확인 - 없거나 지웠거나 남의 것이면 404 (존재를 숨긴다). u_id 가 None(인증 끔·백그라운드)이면 주인을 보지 않는다
    # d_id 를 받는 배포·환경변수·인시던트 라우트는 모두 이것으로 먼저 확인한다
    @staticmethod
    async def services_deploy_get_owned(db: AsyncSession, d_id: int, u_id: int | None):
        deploy = await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id, u_id)

        if not deploy or deploy.status == 'deleted':
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail='해당 id의 배포가 없습니다')

        return deploy


    # 갤러리용 배포 읽기 전용 정보 - d_id 마다 {status, endpoint, language, health_state, u_id}. 없는 d_id 는 키가 없다 (공개 응답에 쓸 값만 골라 낸다)
    @staticmethod
    async def services_deploy_gallery_info(db:AsyncSession, d_ids:list[int]) -> dict[int, dict]:
        deploys=await Deploy_Crud.crud_deploy_get_by_d_ids(db, d_ids)
        return {deploy.d_id: {"status": deploy.status, "endpoint": deploy.endpoint, "language": deploy.language,
                              "health_state": deploy.health_state, "u_id": deploy.u_id} for deploy in deploys}


    # 내 데이터 내려받기용 배포 목록 - 비밀·환경변수·AWS 식별자(계정·이미지·서비스 주소) 없이 보여 줄 값만 (삭제된 배포 제외, u_id 필수)
    @staticmethod
    async def services_deploy_export(db:AsyncSession, u_id:int) -> list[dict]:
        deploys=await Deploy_Crud.crud_deploy_get_all(db, u_id)
        return [{"d_id": d.d_id, "repo_url": d.repo_url, "branch": d.branch, "commit_sha": d.commit_sha, "language": d.language, "status": d.status,
                 "service_name": d.service_name, "endpoint": d.endpoint, "port": d.port, "app_mode": d.app_mode,
                 "cpu": d.cpu, "memory": d.memory, "min_tasks": d.min_tasks, "max_tasks": d.max_tasks,
                 "created_at": d.created_at.isoformat() if d.created_at else None} for d in deploys if d.u_id == u_id]


    # 값을 더 넣어야 하는 환경변수 이름 - 함께 배포의 PORT 는 컨테이너에 넣지 않으니 채울 값이 아니다 (M8)
    @staticmethod
    async def services_deploy_env_pending_names(db:AsyncSession, deploy:Deploy) -> list[str]:
        names=await Env_Service.services_env_pending_names(db, deploy.d_id)
        if deploy.app_mode == 'fullstack':
            names=[name for name in names if name != "PORT"]
        return names


    # 배포 d_id 조회 - u_id 를 주면 그 사용자 것만 (백그라운드는 주지 않는다)
    @staticmethod
    async def services_deploy_get_d_id(db: AsyncSession, d_id: int, u_id: int | None = None):
        deploy = await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)

        deploy.env_pending=await Env_Service.services_env_pending_count(db, d_id)
        if deploy.app_mode == 'fullstack' and deploy.env_pending:
            deploy.env_pending=len(await Deploy_Service.services_deploy_env_pending_names(db, deploy))
        deploy.open_incident_id, deploy.open_incident_status=(await Incident_Service.services_incident_open_states(db, [d_id]))[d_id]
        deploy.database=(await Database_Service.services_database_read_many(db, [d_id])).get(d_id)
        return deploy


    # 배포 로그 조회
    @staticmethod
    async def services_deploy_get_logs(db: AsyncSession, d_id: int, after: int, u_id: int | None = None):
        await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
        return await Deploy_Crud.crud_deploy_log_get_after(db, d_id, after)


    # AWS 계정 연결 해제 - accounts 기능이 계정을 지울 때 부른다 (기능 간 호출은 services만)
    @staticmethod
    async def services_deploy_unlink_aws_account(db: AsyncSession, a_id: int) -> int:
        return await Deploy_Crud.crud_deploy_unlink_aws_account(db, a_id)


    # GitHub 설치 연결 해제 - accounts 기능이 설치를 지울 때 부른다
    @staticmethod
    async def services_deploy_unlink_github_installation(db: AsyncSession, g_id: int) -> int:
        return await Deploy_Crud.crud_deploy_unlink_github_installation(db, g_id)


    # 사용자의 살아 있는 배포 - 계정 삭제가 막아야 할 것 (LIVE_STATUSES + 서비스가 남은 failed)
    @staticmethod
    async def services_deploy_live_for_user(db:AsyncSession, u_id:int) -> list[Deploy]:
        return await Deploy_Crud.crud_deploy_get_live_by_u_id(db, u_id, sorted(LIVE_STATUSES))


    # 계정을 지우면 남을 ECR 저장소 이름 - 지울 배포(살아 있지 않은 것)의 repository_name, 없으면 image_uri 의 저장소 부분. 중복 없이 정렬. AWS 는 부르지 않는다
    # 삭제된(deleted) 배포는 저장소를 이미 지워서 뺀다. 지우기 전에, 같은 트랜잭션 안에서 부른다
    @staticmethod
    async def services_deploy_leftover_repositories(db:AsyncSession, u_id:int) -> list[str]:
        names=set()
        for repository_name, image_uri in await Deploy_Crud.crud_deploy_forgettable_images(db, u_id, sorted(LIVE_STATUSES)):
            name=(repository_name or "").strip()
            if not name and image_uri:
                # <계정>.dkr.ecr.<리전>.amazonaws.com/<저장소>:<태그> 에서 저장소만
                path=image_uri.partition("/")[2].split("@")[0]
                name=path.rpartition(":")[0] or path
            if name:
                names.add(name)

        return sorted(names)


    # 남을 DB 자원 목록 - 사용자(u_id) 또는 AWS 계정(a_id)의 배포가 남긴 DB·스냅샷·비밀. 기록이 사라지기 전에, 같은 트랜잭션 안에서 부른다. AWS 는 부르지 않는다
    @staticmethod
    async def services_deploy_leftover_databases(db:AsyncSession, u_id:int|None=None, a_id:int|None=None) -> list[str]:
        return await Database_Service.services_database_leftover_summary(db, await Deploy_Crud.crud_deploy_labels(db, u_id, a_id))


    # 사용자의 배포 기록 삭제 - 살아 있지 않은 것(멈춤·삭제됨·서비스 없는 실패)과 딸린 로그·이슈·릴리스·환경변수·헬스체크·인시던트·복구 기록만. AWS 는 부르지 않는다
    # 지울 배포는 id 목록이 아니라 지우는 순간의 조건(u_id 이고 살아 있지 않음)으로 고른다 - 그 사이에 살아난 배포는 지우지 않는다
    # flush 까지, 커밋은 계정 삭제(Auth_Service)가 한 번에. 반환: 지운 배포 수
    @staticmethod
    async def services_deploy_forget_user(db:AsyncSession, u_id:int) -> int:
        # health 는 이 파일을 import 하므로 순환을 피하려고 여기서만 불러온다
        from features.health.services import Health_Service
        from features.notifications.services import Notification_Service

        forgettable=Deploy_Crud.crud_deploy_forgettable_ids(u_id, sorted(LIVE_STATUSES))

        # 이 배포·인시던트를 가리키는 알림은 주인이 누구든 먼저 지운다 (인시던트가 사라지면 i_id 를 못 찾는다)
        await Notification_Service.services_notification_forget_deploys(db, forgettable, Incident_Service.services_incident_ids_by_d_ids(forgettable))
        await Env_Service.services_env_forget_deploys(db, forgettable)
        await Incident_Service.services_incident_forget_deploys(db, forgettable)
        await Health_Service.services_health_forget_deploys(db, forgettable)
        await Database_Service.services_database_forget_deploys(db, forgettable)

        return await Deploy_Crud.crud_deploy_delete_forgettable(db, u_id, sorted(LIVE_STATUSES))


    # AWS 계정들을 쓰던 배포의 연결 떼기 (주인 무관) - 계정 삭제를 맡은 accounts 기능이 지우기 전에 부른다. a_ids 는 하위 쿼리 가능
    @staticmethod
    async def services_deploy_unlink_aws_accounts(db: AsyncSession, a_ids) -> int:
        return await Deploy_Crud.crud_deploy_unlink_aws_accounts(db, a_ids)


    # GitHub 설치들을 쓰던 배포의 연결 떼기 (주인 무관) - 같은 때 부른다
    @staticmethod
    async def services_deploy_unlink_github_installations(db: AsyncSession, g_ids) -> int:
        return await Deploy_Crud.crud_deploy_unlink_github_installations(db, g_ids)


    # 배포가 AWS 를 부를 때 쓸 세션 - 판정을 거친다 (막히면 Aws_Binding_Error, cleanup 은 멈춤·삭제·작업 종료만). 구조 시험이 이 길만 쓰는지 지킨다
    @staticmethod
    async def services_deploy_session(db:AsyncSession, deploy:Deploy, cleanup:bool=False):
        return await Aws_Account_Service.services_aws_account_session_for_deploy(db, deploy.aws_account_id, deploy.aws_binding, deploy.u_id, cleanup)


    # AWS 를 부르지 않는 판정만 - 파이프라인이 시작 전에 확인할 때 쓴다 (막으면 Aws_Binding_Error)
    @staticmethod
    async def services_deploy_binding_check(db:AsyncSession, deploy:Deploy, cleanup:bool=False) -> None:
        await Aws_Account_Service.services_aws_account_binding_check(db, deploy.aws_account_id, deploy.aws_binding, deploy.u_id, cleanup)


    # 요청 시점 검사 - 다시 배포·다시 켜기·이어서 배포가 상태를 바꾸기 전에 부른다. 막히면 409 (상태 그대로)
    @staticmethod
    async def services_deploy_check_aws_ready(db:AsyncSession, deploy:Deploy) -> None:
        try:
            await Deploy_Service.services_deploy_binding_check(db, deploy)
        except Aws_Binding_Error as e:
            raise Deploy_Aws_Blocked(status_code=status.HTTP_409_CONFLICT, detail=str(e))


    # 자동 재배포가 AWS 연결 때문에 막힌 것을 배포 로그에 warn 한 줄로 남긴다 - 직전 줄이 같은 문구면 다시 쓰지 않는다 (폴링이 계속 재시도해도 로그가 불어나지 않게)
    @staticmethod
    async def services_deploy_log_auto_redeploy_blocked(db:AsyncSession, d_id:int, reason:str) -> bool:
        message=mask_text(f"자동 재배포를 하지 못했습니다 - {reason}")[:2000]

        try:
            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
            if deploy is None:
                return False

            tail=await Deploy_Crud.crud_deploy_log_get_tail(db, d_id, 1)
            if tail and tail[0].level == 'warn' and tail[0].message == message:
                return False

            await Deploy_Crud.crud_deploy_log_create_many(db, [{"d_id": d_id, "step": deploy.status, "level": "warn", "message": message}])
            await db.commit()
            return True

        except Exception:
            await db.rollback()
            logger.warning("자동 재배포 막힘 기록 실패 d_id=%s", d_id)
            return False


    # 그 AWS 계정을 쓰는 배포 중 AWS 리소스가 남은 것의 수 - accounts 기능이 계정 연결을 뗄 때 확인한다
    @staticmethod
    async def services_deploy_count_with_resources(db:AsyncSession, a_id:int) -> int:
        return await Deploy_Crud.crud_deploy_count_with_resources(db, a_id)


    # 폴링 대상 조회 - watches 기능이 감시할 배포 목록을 가져갈 때 부른다
    @staticmethod
    async def services_deploy_get_pollable(db: AsyncSession):
        return await Deploy_Crud.crud_deploy_get_pollable(db)


    # 새 커밋 발견 표시만 - auto_redeploy 꺼져 있을 때 (watches 기능이 부른다)
    @staticmethod
    async def services_deploy_mark_new_commit(db: AsyncSession, d_id: int, commit_sha: str) -> None:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"watch_commit_sha": commit_sha, "watch_checked_at": datetime.now(timezone.utc)})
        await db.commit()


    # 레포+브랜치로 배포 찾기 (웹훅 매칭) - branch가 None인 배포는 "기본 브랜치 추적"이라 default_branch와 비교
    @staticmethod
    async def services_deploy_get_by_repo_branch(db: AsyncSession, repo_url: str, branch: str, default_branch: str | None = None):
        deploys=await Deploy_Crud.crud_deploy_get_by_repo_url(db, repo_url)
        return [d for d in deploys if d.branch == branch or (d.branch is None and branch == default_branch)]


    # 문제 이력 조회 - 다시 배포해도 지워지지 않는 지난 실패들
    @staticmethod
    async def services_deploy_get_issues(db: AsyncSession, d_id: int, u_id: int | None = None):
        await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
        return await Deploy_Crud.crud_deploy_issue_get_by_d_id(db, d_id)


    # 레포 브랜치 목록 조회 - GitHub 설치가 있으면 그 토큰으로 (private 레포도 가능). 남의 설치는 404
    @staticmethod
    async def services_deploy_get_remote(db:AsyncSession, repo_url:str, github_installation_id:int|None=None, u_id:int|None=None) -> Repo_Remote:
        if github_installation_id is not None:
            await Github_Service.services_github_assert_owned(db, github_installation_id, u_id)

        try:
            token=await Github_Service.services_github_token_by_g_id(db, github_installation_id) if github_installation_id is not None else None
            return await asyncio.to_thread(Repo_Service.services_repo_remote, repo_url, token)

        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"레포를 조회할 수 없습니다 :{mask_text(str(e))}")


    # 예정 사용 시간 검사 - 비어 있으면 통과, 유한한 수이고 0 보다 크고 1년(8760시간) 이하여야 한다. 아니면 400
    @staticmethod
    def services_deploy_check_planned_hours(planned_hours:float|None) -> None:
        if planned_hours is None:
            return

        if isinstance(planned_hours, float) and not math.isfinite(planned_hours):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail='예정 사용 시간이 올바른 숫자가 아닙니다')

        if not 0 < planned_hours <= MAX_PLANNED_HOURS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"예정 사용 시간은 0보다 크고 {MAX_PLANNED_HOURS}시간(1년) 이하여야 합니다")


    # 만들 때 받은 사양·증설·예정 시간 검사 - 가격 기능의 규칙을 그대로 쓴다. 문제가 있으면 한국어 400
    @staticmethod
    def services_deploy_check_options(deploy:Deploy_Create) -> None:
        if not Pricing_Service.services_pricing_spec_valid(deploy.cpu, deploy.memory):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail='사양이 올바르지 않습니다. CPU와 메모리를 정해진 사양 중에서 함께 골라 주세요')

        Deploy_Service.services_deploy_check_planned_hours(deploy.planned_hours)

        message=Pricing_Service.services_pricing_scaling_valid(deploy.min_tasks, deploy.max_tasks, deploy.scale_metric,
                                                               deploy.scale_target, settings.max_tasks_cap)
        if message:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


    # 배포 생성 - 기록을 만들고 파이프라인을 띄운다. 주인은 u_id, 본문의 계정·설치는 그 사용자 것이어야 한다 (남의 것 404)
    @staticmethod
    async def services_deploy_create(db:AsyncSession, deploy:Deploy_Create, u_id:int|None=None):
        try:
            repo_url=Repo_Service.services_repo_check_url(deploy.repo_url)
            branch=Repo_Service.services_repo_check_branch(deploy.branch)
            Deploy_Service.services_deploy_check_options(deploy)

            if deploy.aws_account_id is not None:
                await Aws_Account_Service.services_aws_account_assert_owned(db, deploy.aws_account_id, u_id)
            if deploy.github_installation_id is not None:
                await Github_Service.services_github_assert_owned(db, deploy.github_installation_id, u_id)

            # 켬 모드에서 연결 없이 서버 계정으로 만들려면 서버 계정 허락이 있어야 한다 (Aws_Binding_Error 는 ValueError 라 아래에서 400)
            aws_binding=AWS_BINDING_SERVER if deploy.aws_account_id is None else AWS_BINDING_ACCOUNT
            await Aws_Account_Service.services_aws_account_binding_check(db, deploy.aws_account_id, aws_binding, u_id)

            new_deploy=await Deploy_Crud.crud_deploy_create(db, Deploy_Create(
                repo_url=repo_url, branch=branch,
                aws_account_id=deploy.aws_account_id, github_installation_id=deploy.github_installation_id,
                cpu=deploy.cpu, memory=deploy.memory, min_tasks=deploy.min_tasks, max_tasks=deploy.max_tasks,
                scale_metric=deploy.scale_metric, scale_target=deploy.scale_target,
                planned_hours=None if deploy.planned_hours is None else float(deploy.planned_hours),
                db_mode=deploy.db_mode, db_delete_policy=deploy.db_delete_policy, app_mode=deploy.app_mode), u_id,
                aws_binding=aws_binding)

            await db.commit()
            await db.refresh(new_deploy)

            Deploy_Pipeline.pipeline_start(new_deploy.d_id)

            return new_deploy

        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"배포 등록 실패 :{mask_text(str(e))[:200]}")


    # DB 를 멈추거나 지우는 중이거나 지우다 끊긴 배포는 서비스를 다시 띄울 수 없다 - 곧 사라질 DB 에 붙지 않게 409
    @staticmethod
    async def services_deploy_db_unsettled_check(db:AsyncSession, d_id:int) -> None:
        Deploy_Service.services_deploy_db_job_check(d_id)
        if await Database_Service.services_database_state(db, d_id) == 'deleting':
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail='DB 삭제가 끝나지 않았어요. [삭제]를 다시 눌러 마저 지운 뒤에 쓰세요')


    # 다시 배포 - 사용자가 버튼을 눌렀을 때만
    @staticmethod
    async def services_deploy_redeploy(db:AsyncSession, d_id:int, u_id:int|None=None):
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

            if deploy.status in PROGRESS_STATUSES:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='이미 진행 중인 배포입니다')

            await Deploy_Service.services_deploy_db_unsettled_check(db, d_id)

            await Deploy_Service.services_deploy_check_aws_ready(db, deploy)

            prev_status=deploy.status
            update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued"})

            await db.commit()
            await db.refresh(update_deploy)

            # 이전 작업이 아직 정리 중이면 시작되지 않는다 - queued 로 굳지 않게 원래 상태로 되돌린다 (2026-12-06 실제로 queued 에 멈춤)
            if not Deploy_Pipeline.pipeline_start(d_id):
                await Deploy_Crud.crud_deploy_update(db, d_id, {"status": prev_status})
                await db.commit()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)')

            return update_deploy

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"다시 배포 실패 :{mask_text(str(e))[:200]}")


    # 이어서 배포 - 환경변수 입력을 마친 배포를 배포 단계부터 다시 돌린다. 사용자가 버튼을 눌렀을 때만
    @staticmethod
    async def services_deploy_env_continue(db:AsyncSession, d_id:int, u_id:int|None=None):
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

            if deploy.status != 'needs_input':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='입력이 필요한 상태의 배포만 이어서 배포할 수 있습니다')

            missing=await Deploy_Service.services_deploy_env_pending_names(db, deploy)

            if missing:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail=f"필수 환경변수에 값이 없습니다 :{', '.join(missing)}")

            await Deploy_Service.services_deploy_check_aws_ready(db, deploy)

            update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued"})

            await db.commit()
            await db.refresh(update_deploy)
            update_deploy.env_pending=0

            # 이전 작업이 아직 정리 중이면 시작되지 않는다 - queued 로 굳지 않게 입력 대기로 되돌린다
            if not Deploy_Pipeline.pipeline_start(d_id, 'deploying'):
                await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "needs_input"})
                await db.commit()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)')

            return update_deploy

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"이어서 배포 실패 :{mask_text(str(e))}")


    # 이 배포의 DB 작업(멈춤·삭제)이 지금 돌고 있나
    @staticmethod
    def services_deploy_db_job_busy(d_id:int) -> bool:
        running=DB_JOBS.get(d_id)
        return bool(running) and not running.done()


    # DB 작업이 돌고 있으면 409 - 같은 DB 를 두 번 멈추거나, 멈추는 DB 에 서비스를 붙이지 않게 한다
    @staticmethod
    def services_deploy_db_job_check(d_id:int) -> None:
        if Deploy_Service.services_deploy_db_job_busy(d_id):
            what="삭제" if DB_JOB_KINDS.get(d_id) == 'delete' else "멈춤"
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"DB {what}이 진행 중이에요. 몇 분 걸리며 진행 상황은 배포 로그에서 볼 수 있어요. 끝난 뒤 다시 눌러 주세요")


    # DB 작업 하나를 백그라운드로 띄운다 - 같은 배포의 작업이 이미 돌면 False (만들지 않는다). 작업은 끝나면 스스로 목록에서 빠지고, 실패는 작업 안에서 로그로 남긴다
    @staticmethod
    def services_deploy_db_job_start(d_id:int, kind:str, make_job) -> bool:
        if Deploy_Service.services_deploy_db_job_busy(d_id):
            return False

        task=asyncio.create_task(make_job())
        DB_JOBS[d_id]=task
        DB_JOB_KINDS[d_id]=kind

        def forget(done_task) -> None:
            if DB_JOBS.get(d_id) is done_task:
                DB_JOBS.pop(d_id, None)
                DB_JOB_KINDS.pop(d_id, None)

        task.add_done_callback(forget)
        return True


    # 작업이 모아 둔 로그를 1초마다(끝나면 곧바로) 배포 로그에 쓴다 - 화면이 진행 상황을 읽는다
    @staticmethod
    async def services_deploy_db_job_flush(buffer:Deploy_Log_Buffer, finished:asyncio.Event) -> None:
        while not finished.is_set():
            await buffer.buffer_flush()
            try:
                await asyncio.wait_for(finished.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass
        await buffer.buffer_flush()


    # DB 멈춤 작업 - 자기 DB 세션·자기 AWS 세션으로 스냅샷 -> DB 삭제를 한다. 실패해도 올리지 않고 배포 로그에 warn 으로 남긴다 (기록은 이어서 멈출 수 있는 상태로 남는다)
    @staticmethod
    async def services_deploy_db_stop_job(d_id:int, allow_failed:bool=False) -> None:
        buffer=Deploy_Log_Buffer(d_id)
        buffer.step='stopped'
        finished=asyncio.Event()
        flusher=asyncio.create_task(Deploy_Service.services_deploy_db_job_flush(buffer, finished))

        try:
            async with AsyncSessionLocal() as db:
                try:
                    deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
                    if deploy is None:
                        return
                    session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                    # 만들다 실패한 기록은 허락했을 때만 (그때만 인자를 더한다)
                    snapshot_id=await Database_Service.services_database_stop_for_deploy(db, session, deploy, buffer.buffer_add, **({"allow_failed": True} if allow_failed else {}))
                    if snapshot_id:
                        buffer.buffer_add(f"DB를 멈췄어요 (스냅샷 {snapshot_id})")
                except Exception as e:
                    await db.rollback()
                    if getattr(e, "delete_requested", False):
                        # 스냅샷은 만들었고 DB 삭제도 요청했지만 사라지는 것을 끝까지 확인하지 못했다
                        buffer.buffer_add("DB 삭제를 요청했지만 사라진 것을 확인하지 못했어요 - 스냅샷은 안전해요. RDS 콘솔에서 DB가 사라졌는지 확인하세요 "
                                          f":{mask_text(str(e))[:300]}", 'warn')
                    else:
                        buffer.buffer_add("DB를 멈추지 못했어요 - DB는 그대로 켜져 있어 요금이 계속 나옵니다. "
                                          f"잠시 뒤 [DB 멈춤 다시 시도]를 누르거나 작업 종료를 실행하세요 :{mask_text(str(e))[:300]}", 'warn')
        except Exception as e:
            logger.warning("DB 멈춤 작업 오류 d_id=%s: %s", d_id, mask_text(str(e)))
        finally:
            finished.set()
            await flusher


    # DB 삭제 작업 - 서비스·이미지는 이미 지웠고 배포는 deleting. DB 를 처리한 뒤 deleted 로 끝낸다. 실패하면 배포를 원래 상태(restore_status)로 돌려 같은 [삭제]를 다시 누르게 한다
    @staticmethod
    async def services_deploy_db_delete_job(d_id:int, policy:str|None, restore_status:str) -> None:
        buffer=Deploy_Log_Buffer(d_id)
        buffer.step='deleting'
        finished=asyncio.Event()
        flusher=asyncio.create_task(Deploy_Service.services_deploy_db_job_flush(buffer, finished))

        try:
            async with AsyncSessionLocal() as db:
                try:
                    deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
                    if deploy is None:
                        return
                    session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                    result=await Database_Service.services_database_delete_for_deploy(db, session, deploy, policy, buffer.buffer_add)
                    await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "deleted", "endpoint": None, "running_since": None})
                    await db.commit()
                    snapshot_id=(result or {}).get("snapshot_id")
                    if (result or {}).get("policy") == "keep":
                        buffer.buffer_add("DB는 그대로 두었어요 - DB 요금이 계속 나와요 (AWS 콘솔의 RDS 에서 직접 지워야 멈춰요). 배포 삭제가 끝났어요")
                    else:
                        buffer.buffer_add("DB 삭제를 마쳤어요" + (f" (스냅샷 {snapshot_id})" if snapshot_id else "") + ". 배포 삭제가 끝났어요")
                except Exception as e:
                    await db.rollback()
                    # 서비스·이미지는 이미 지웠다 - 배포는 삭제로 표시하지 않고 원래 상태로 두어 같은 요청을 다시 하면 이어서 지운다
                    await Deploy_Crud.crud_deploy_update(db, d_id, {"status": restore_status})
                    await db.commit()
                    buffer.buffer_add("DB를 지우지 못했어요 - 서비스·이미지는 이미 지웠어요. 삭제를 다시 누르면 이어서 지워요. DB가 남아 있으면 요금이 나갈 수 있어요 "
                                      f":{mask_text(str(e))[:300]}", 'warn')
        except Exception as e:
            logger.warning("DB 삭제 작업 오류 d_id=%s: %s", d_id, mask_text(str(e)))
        finally:
            finished.set()
            await flusher


    # 서비스 삭제 - 지운 뒤 DB 접속 허용 규칙까지 거둔다. 거두지 못하면 배포 로그에 경고를 남긴다 (커밋은 부른 쪽)
    @staticmethod
    async def services_deploy_service_delete(db:AsyncSession, session, deploy, service_arn:str, step:str) -> None:
        groups=await Database_Service.services_database_task_groups(db, session, deploy, service_arn)
        await asyncio.to_thread(Express_Service.services_express_delete, session, service_arn)
        warning=await Database_Service.services_database_revoke_task_groups(db, session, deploy, groups)
        if warning:
            await Deploy_Crud.crud_deploy_log_create_many(db, [{"d_id": deploy.d_id, "step": step, "level": "warn", "message": mask_text(warning)}])


    # 멈춤 - 요금이 나가는 ECS 서비스만 내린다. 이미지와 기록은 남겨 [다시 켜기]가 빌드 없이 끝나게 한다. 사용자가 확인한 뒤에만 부른다
    # 서비스를 내리면 곧바로 stopped 로 기록하고 응답한다. DB 가 있으면 스냅샷 -> DB 삭제는 백그라운드로 이어 한다 (몇 분 걸린다) - 진행·실패는 배포 로그, DB 상태는 응답의 database
    @staticmethod
    async def services_deploy_stop(db:AsyncSession, d_id:int, u_id:int|None=None):
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)
            Deploy_Service.services_deploy_db_job_check(d_id)

            if deploy.status != 'running' or not deploy.service_arn:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='떠 있는 배포만 멈출 수 있습니다')

            session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
            await Deploy_Service.services_deploy_service_delete(db, session, deploy, deploy.service_arn, "stopped")

            # 서비스는 이미 내렸다 - 바로 stopped 로 기록한다 (서비스 없는 배포가 running 으로 남아 헬스체크·자동 복구가 도는 것을 막는다)
            update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "stopped", "service_arn": None, "endpoint": None, "running_since": None, "live_snapshot": None})

            # DB 가 켜져 있으면 백그라운드로 멈춘다 - 못 멈춰도 멈춤은 끝난 것이고, DB 가 켜져 있다는 경고는 작업이 배포 로그에 남긴다 (DB 요금은 [DB 멈춤 다시 시도]나 작업 종료로 멈춘다)
            db_state=await Database_Service.services_database_state(db, d_id)
            stop_db=db_state in DB_STOPPABLE_STATES
            if stop_db:
                await Deploy_Crud.crud_deploy_log_create_many(db, [{"d_id": d_id, "step": "stopped", "level": "info",
                                                                   "message": "서비스를 내렸어요. DB는 스냅샷을 남기고 내리는 중이에요 (몇 분 걸려요)"}])

            await db.commit()
            await db.refresh(update_deploy)
            if stop_db:
                Deploy_Service.services_deploy_db_job_start(d_id, 'stop', lambda: Deploy_Service.services_deploy_db_stop_job(d_id))
            # DB 의 상태를 응답에 싣는다 (조회 때 읽어 둔 값은 낡았다). 멈추기 시작한 DB 는 곧 snapshotting 이 된다
            database=(await Database_Service.services_database_read_many(db, [d_id])).get(d_id)
            if database is not None and stop_db and database.state == 'available':
                database=database.model_copy(update={"state": 'snapshotting'})
            update_deploy.database=database
            return update_deploy

        except HTTPException:
            raise

        except Aws_Binding_Error as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"배포 멈춤 실패 :{mask_text(str(e))}")


    # 파이프라인이 남긴 서비스 현재 값 읽기 - 지금 서비스(service_arn)에 대한 것일 때만, 아니면 None
    @staticmethod
    def services_deploy_live_snapshot(deploy:Deploy) -> dict | None:
        try:
            snapshot=json.loads(deploy.live_snapshot) if deploy.live_snapshot else None
        except ValueError:
            return None
        if not isinstance(snapshot, dict) or snapshot.get("service_arn") != deploy.service_arn or snapshot.get("status_before") not in ('running', 'failed'):
            return None
        # 믿을 수 없다고 표시된 값(이어서 돈 실행·ECS 에 새 이미지를 보낸 뒤)은 쓰지 않는다
        if snapshot.get("reliable") is False:
            return None
        return snapshot


    # DB 선택 - needs_input 이고 감지만 된(detected) DB 가 있을 때만. create·none 은 DB 단계부터 이어 돌리고, cancel 은 failed 가 아니라 멈춘다
    # cancel: 떠 있는 서비스(service_arn)가 있으면(다시 배포하다 물은 경우) 멈추지 않는다 - 서비스 없이 stopped 로 두면 요금이 나가는데 [멈춤]도 못 누른다. 없으면 stopped
    # 다시 배포하다 물으면 파이프라인이 이미 기록(commit_sha·image_uri·port·dockerfile 등)을 새 빌드 값으로 덮었는데 서비스는 옛 이미지 그대로다 - 파이프라인이 시작 때 남긴 live_snapshot 으로 서비스가 쓰는 값을 되돌리고
    # 다시 배포 전 상태(running, 서비스를 남긴 실패였으면 failed)로 둔다. 그래야 자동 복구·되돌리기·화면이 서비스가 실제로 쓰는 이미지를 본다. 값이 없으면(이 기능 전에 시작한 실행) 그대로 두되 failed(deploying)·warn 으로 남긴다
    # delete_policy 를 같이 보내면 기록한다 (안 보내면 만들 때 고른 값·기록된 값 그대로). 사용자가 버튼을 눌렀을 때만
    @staticmethod
    async def services_deploy_database_answer(db:AsyncSession, d_id:int, choice:Database_Choice, u_id:int|None=None) -> Deploy_Database_Answer:
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

            if deploy.status != 'needs_input':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='입력이 필요한 상태의 배포만 DB를 고를 수 있습니다')

            if await Database_Service.services_database_state(db, d_id) != 'detected':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='고를 DB가 없습니다 (이 배포에서 DB가 필요하다고 찾지 못했거나 이미 만들었습니다)')

            if choice.mode == 'cancel':
                has_service=bool(deploy.service_arn)
                log_rows=[]
                if has_service:
                    snapshot=Deploy_Service.services_deploy_live_snapshot(deploy)
                    update_data={name: snapshot[name] for name in LIVE_SNAPSHOT_FIELDS if name in snapshot} if snapshot else {}
                    # 값을 믿을 수 없으면 기록은 서비스가 쓴 적 없는 새 이미지를 가리킨다 - running 으로 두면 자동 복구(재시작 = 같은 이미지)·폴링이 그 이미지를 올릴 수 있어 failed(deploying) 로 막는다. 서비스는 바꾸지 않는다
                    if snapshot:
                        update_data.update({"status": snapshot["status_before"], "live_snapshot": None})
                    else:
                        update_data.update({"status": "failed", "error_step": "deploying", "live_snapshot": None,
                                            "error_msg": "DB 선택을 취소했지만 실행 중인 서비스의 이미지를 기록과 맞추지 못했어요. [다시 배포]로 다시 맞추세요"})
                    log_rows.append(("info", "DB 선택을 취소해 기존 서비스를 그대로 두었어요"))
                    # 되돌린 기록의 커밋(서비스가 쓰는 것)과 취소한 커밋이 다르면, 감시가 새 커밋으로 보고 다시 배포하며 DB 를 또 묻지 않게 한다 - 더 새 커밋이 오면 풀린다
                    if snapshot and deploy.commit_sha and deploy.commit_sha != snapshot.get("commit_sha"):
                        update_data["bad_commit_sha"]=deploy.commit_sha
                        log_rows.append(("info", f"취소한 커밋({deploy.commit_sha[:7]})은 새 커밋이 올라오기 전까지 자동 재배포하지 않아요"))
                    if not snapshot:
                        log_rows.append(("warn", "기존 서비스가 쓰는 이미지·설정을 믿을 수 있게 남겨 두지 못해 기록을 되돌리지 못했어요. 서비스는 옛 이미지 그대로이니 [다시 배포]로 기록을 맞춰 주세요"))
                else:
                    update_data={"status": "stopped"}
                    log_rows.append(("info", "DB 선택을 취소해 배포를 멈췄어요"))
                update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, update_data)
                await Deploy_Crud.crud_deploy_log_create_many(db, [{"d_id": d_id, "step": "provisioning_db", "level": level, "message": message} for level, message in log_rows])
                await db.commit()
                await db.refresh(update_deploy)
                update_deploy.database=(await Database_Service.services_database_read_many(db, [d_id])).get(d_id)
                message=("DB 선택을 취소했어요. 기존 서비스는 그대로 계속 실행되고 요금도 계속 나가요. 새 버전에 DB가 필요하면 [다시 배포]로 DB를 다시 고르세요" if has_service
                         else "DB 선택을 취소해 배포를 멈췄어요. DB와 서비스 요금은 나가지 않아요 (이미지 저장 비용만 남아요). 마음이 바뀌면 [다시 켜기]를 눌러 DB를 다시 고르세요")
                return Deploy_Database_Answer(deploy=update_deploy, message=message)

            await Deploy_Service.services_deploy_check_aws_ready(db, deploy)

            previous_policy, previous_mode=deploy.db_delete_policy, deploy.db_mode
            previous_row_policy=deploy.database.delete_policy if deploy.database else None
            update_data={"db_mode": choice.mode, "status": "queued"}
            if choice.delete_policy is not None:
                update_data["db_delete_policy"]=choice.delete_policy
                await Database_Service.services_database_choose_policy(db, d_id, choice.delete_policy)

            update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, update_data)

            await db.commit()
            await db.refresh(update_deploy)

            # 이전 작업이 아직 정리 중이면 시작되지 않는다 - queued 로 굳지 않게 입력 대기로 되돌린다 (이전에 고른 값(db_mode·정책)으로 되돌린다)
            if not Deploy_Pipeline.pipeline_start(d_id, 'provisioning_db'):
                await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "needs_input", "db_mode": previous_mode, "db_delete_policy": previous_policy})
                if previous_row_policy:
                    await Database_Service.services_database_choose_policy(db, d_id, previous_row_policy)
                await db.commit()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)')

            update_deploy.database=(await Database_Service.services_database_read_many(db, [d_id])).get(d_id)
            message="DB를 만들어 연결하고 배포를 이어서 합니다. DB는 떠 있는 동안 시간당 요금이 나가요" if choice.mode == 'create' else "DB 없이 배포를 이어서 합니다"
            return Deploy_Database_Answer(deploy=update_deploy, message=message)

        except HTTPException:
            raise

        except ValueError as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"DB 선택 실패 :{mask_text(str(e))}")


    # DB 만 멈추기 - 멈춤 때 DB 를 못 멈췄거나 멈추다 끊긴 배포(서비스는 stopped, DB 는 available·snapshotting)를 이어서 멈춘다. 멈춘 배포이고 DB 가 그 상태일 때만 (아니면 409)
    # 만들다 실패한 기록(failed)도 인스턴스가 살아 있고 available 이면 멈춘다. 스냅샷 -> DB 삭제는 백그라운드로 하고 바로 응답한다 - 진행·결과(성공 info·실패 warn)는 배포 로그에 남는다
    @staticmethod
    async def services_deploy_stop_database(db:AsyncSession, d_id:int, u_id:int|None=None) -> dict:
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)
            Deploy_Service.services_deploy_db_job_check(d_id)

            if deploy.status != 'stopped':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='멈춘 배포의 DB만 따로 멈출 수 있습니다')

            db_state=await Database_Service.services_database_state(db, d_id)
            allow_failed=db_state == 'failed'
            if db_state not in DB_STOPPABLE_STATES and not allow_failed:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='멈출 DB가 없습니다 (이미 멈췄거나 DB가 없는 배포입니다)')

            # 실패한 기록은 AWS 에 인스턴스가 살아 있고 쓸 수 있을 때만 멈춘다
            if allow_failed:
                session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                if await Database_Service.services_database_live_instance(session, deploy) != 'available':
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail='멈출 DB가 없습니다 (이미 멈췄거나 DB가 없는 배포입니다)')

            Deploy_Service.services_deploy_db_job_start(d_id, 'stop', lambda: Deploy_Service.services_deploy_db_stop_job(d_id, allow_failed))
            return {'message': 'DB 멈춤을 시작했어요. 스냅샷을 남기고 DB를 내리는 데 몇 분 걸려요 - 진행 상황은 배포 로그에서 볼 수 있어요', 'snapshot_id': None}

        except HTTPException:
            raise

        except Aws_Binding_Error as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"DB 멈춤 실패 :{mask_text(str(e))}")


    # 다시 켜기 - 멈춘 배포를 남겨 둔 이미지로 다시 띄운다 (클론·빌드·푸시 없이 배포 단계만). 사용자가 버튼을 눌렀을 때만
    @staticmethod
    async def services_deploy_start(db:AsyncSession, d_id:int, u_id:int|None=None):
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

            if deploy.status != 'stopped':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='멈춘 배포만 다시 켤 수 있습니다')

            await Deploy_Service.services_deploy_db_unsettled_check(db, d_id)

            await Deploy_Service.services_deploy_check_aws_ready(db, deploy)

            # DB 를 멈추다 끊겼으면 먼저 그 멈춤을 끝내야 한다 - 스냅샷이 끝나지 않은 DB 를 복원할 수 없다
            if deploy.db_mode == 'create' and await Database_Service.services_database_state(db, d_id) == 'snapshotting':
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='DB 멈춤이 끝나지 않았어요. 작업 종료를 실행하면 이어서 멈춥니다')

            # 이미지가 남아 있으면 배포 단계부터(멈춘 DB 가 있으면 DB 복원부터), 없으면(저장소를 따로 지운 경우) 평소처럼 이어하기 규칙을 따른다
            db_state=await Database_Service.services_database_state(db, d_id)
            db_stopped=deploy.db_mode == 'create' and db_state in DB_RESTORABLE_STATES
            # 감지만 되고 아직 고르지 않은 DB(고르기를 취소하고 멈춘 배포)는 DB 단계에서 다시 묻는다 - 배포 단계로 건너뛰면 DB 없이 뜬다
            db_unanswered=deploy.db_mode is None and db_state == 'detected'
            start_step=('provisioning_db' if db_stopped or db_unanswered else 'deploying') if deploy.image_uri else None

            update_deploy=await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued"})

            await db.commit()
            await db.refresh(update_deploy)

            # 이전 작업이 아직 정리 중이면 시작되지 않는다 - queued 로 굳지 않게 멈춤으로 되돌린다
            if not Deploy_Pipeline.pipeline_start(d_id, start_step):
                await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "stopped"})
                await db.commit()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)')

            return update_deploy

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"다시 켜기 실패 :{mask_text(str(e))}")


    # 작업 종료 - 요금이 나가는 것을 모두 멈추고, 다음에 그대로 이어서 할 수 있게 기록은 남긴다 (scripts/session_end.py)
    # 떠 있는 서비스는 내리고(running -> stopped), keep_images 가 아니면 올려 둔 이미지도 지운다. 실패한 배포가 남긴 서비스·이미지도 같이 정리한다
    # dry_run 이면 무엇을 할지만 돌려준다. 사용자가 "작업 종료"를 지시했을 때만 실제로 돌린다 (CLAUDE.md "End of session")
    @staticmethod
    async def services_deploy_session_end(db:AsyncSession, keep_images:bool=False, dry_run:bool=False) -> dict:
        report={"stopped": [], "purged": [], "databases": [], "in_progress": [], "failed": []}

        # 롤백은 읽어 둔 모든 배포 행을 만료시킨다 - 만료된 행을 비동기에서 읽으면 작업 종료 전체가 멈춘다. 번호·이름만 먼저 챙기고, 배포는 돌 때마다 새로 읽는다
        targets=[(d.d_id, f"#{d.d_id} {d.repo_url}") for d in await Deploy_Crud.crud_deploy_get_all(db)]

        for d_id, name in targets:
            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
            if deploy is None or deploy.status == 'deleted':
                continue

            if deploy.status in PROGRESS_STATUSES:
                report["in_progress"].append(name)
                continue

            purge=bool(deploy.repository_name) and not keep_images
            # 떠 있는 DB(또는 멈추다 끊긴 DB)가 있으면 서비스·이미지가 없어도 건너뛰지 않는다 - DB 요금이 계속 난다
            # 만들거나 복원하다 끊긴 DB(creating·restoring)는 자동으로 지우지 않고, 인스턴스가 살아 있는지만 읽어 알린다
            # 만들다 실패한(failed) 기록도 인스턴스가 살아 있을 수 있다 (create_db_instance 가 받아들여진 뒤 기다리다 끊긴 경우) - 확인해서 쓸 수 있으면 멈추고, 아니면 알린다
            db_state=await Database_Service.services_database_state(db, d_id)
            db_live=db_state in DB_STOPPABLE_STATES
            db_orphan=db_state in ('creating', 'restoring')
            db_failed=db_state == 'failed'

            # 서버가 이 배포의 DB 를 이미 멈추고 있으면 겹쳐 멈추지 않는다 (같은 스냅샷에 두 번 손대지 않게)
            if Deploy_Service.services_deploy_db_job_busy(d_id) and (db_live or db_orphan or db_failed):
                report["in_progress"].append(f"{name} (DB가 이미 멈추는 중이에요)")
                db_live=db_orphan=db_failed=False

            if not deploy.service_arn and not purge and not db_live and not db_orphan and not db_failed:
                continue

            session=None
            session_ok=False
            service_ok=not deploy.service_arn

            try:
                update_data={}

                # 작업 종료는 요금을 줄이는 동작이라 서버 계정 배포는 허락이 없어도 내린다. 끊긴 연결은 어느 쪽이든 실패로 보고한다 (dry_run 도 판정은 한다)
                if dry_run:
                    await Deploy_Service.services_deploy_binding_check(db, deploy, cleanup=True)
                else:
                    session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                session_ok=True

                if deploy.service_arn:
                    if not dry_run:
                        await Deploy_Service.services_deploy_service_delete(db, session, deploy, deploy.service_arn, "stopped")

                    service_ok=True
                    update_data.update({"service_arn": None, "endpoint": None, "running_since": None, "live_snapshot": None})
                    if deploy.status == 'running':
                        update_data["status"]='stopped'
                    report["stopped"].append(name)
                    # 서비스를 내린 기록은 이미지 정리보다 먼저 커밋한다 - 이미지 정리가 실패해도 되돌려지지 않게
                    if not dry_run:
                        await Deploy_Crud.crud_deploy_update(db, d_id, update_data)
                        await db.commit()
                        update_data={}

                if purge:
                    if not dry_run:
                        await asyncio.to_thread(Express_Service.services_express_delete_repository, session, deploy.repository_name)

                    update_data.update({"image_uri": None, "repository_name": None})
                    report["purged"].append(name)

                if not dry_run:
                    await Deploy_Crud.crud_deploy_update(db, d_id, update_data)
                    # 이미지를 지웠으니 직전 버전(previous)은 되돌릴 곳이 아니다 - current 는 같은 태그로 다시 빌드되니 두되,
                    # 정상 확인 시각은 비운다 (다시 켠 뒤 첫 정상 점검에서 채워진다. 안 비우면 새 버전이 나온 뒤 이 죽은 이미지가 되돌리기 대상이 된다)
                    if purge:
                        await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'previous', 'old')
                        await Deploy_Crud.crud_deploy_release_clear_healthy(db, d_id, 'current')
                    await db.commit()

            except Exception as e:
                await db.rollback()
                report["failed"].append(f"{name} :{mask_text(str(e))}")
                # 세션을 못 얻었거나 서비스 삭제 자체가 실패했으면 DB 는 건드리지 않는다. 이미지 정리만 실패했으면 DB 는 계속 멈춘다
                if not session_ok or not service_ok:
                    continue
                deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)

            # DB 는 서비스·이미지를 정리한 뒤에 멈춘다 (스냅샷 -> 삭제). 못 멈춰도 위의 정리는 그대로 두고 실패로만 보고한다
            if db_live:
                try:
                    if not dry_run:
                        await Database_Service.services_database_stop_for_deploy(db, session, deploy)
                    report["databases"].append(name)
                except Exception as e:
                    await db.rollback()
                    report["failed"].append(f"{name} DB 멈춤 :{mask_text(str(e))}")
            elif db_orphan:
                try:
                    if session is None:
                        session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                    if await Database_Service.services_database_live_instance(session, deploy) is not None:
                        how="[다시 배포]로 마저 만들거나" if db_state == 'creating' else "[다시 켜기]로 마저 복원하거나"
                        report["failed"].append(f"{name} : DB({db_state})가 살아 있어 요금이 나가요 - {how} RDS 콘솔에서 확인하세요")
                except Exception as e:
                    await db.rollback()
                    report["failed"].append(f"{name} DB 확인 못 함 :{mask_text(str(e))}")
            elif db_failed:
                try:
                    if session is None:
                        session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)
                    live=await Database_Service.services_database_live_instance(session, deploy)
                    if live == 'available':
                        # 쓸 수 있는 상태면 스냅샷을 남기고 지운다 (작업 종료의 DB 멈춤과 같다). 스냅샷 없이 지우지 않는다
                        if not dry_run:
                            await Database_Service.services_database_stop_for_deploy(db, session, deploy, allow_failed=True)
                        report["databases"].append(name)
                    elif live is not None:
                        report["failed"].append(f"{name} : DB({live})가 살아 있어 요금이 나가요 - 지금은 스냅샷을 남기고 지울 수 없는 상태예요. 상태가 바뀐 뒤 작업 종료를 다시 실행하거나 RDS 콘솔에서 확인하세요")
                except Exception as e:
                    await db.rollback()
                    report["failed"].append(f"{name} DB 멈춤 :{mask_text(str(e))}")

        return report


    # 배포 삭제 - AWS 리소스 정리. 사용자가 확인한 뒤에만 부른다. db_policy 는 DB 를 어떻게 할지 (snapshot·keep·drop, 없으면 기록된 값)
    # 지울 DB 가 있는데 drop(스냅샷 없이 영구 삭제)이면 confirm_drop 으로 두 번째 확인을 받았음을 밝혀야 한다 - 기본은 False(닫힘) - 안쪽 호출도 drop 을 지우려면 True 를 직접 준다
    # 서비스·이미지를 지운 뒤 DB 를 처리하고, DB 처리가 실패하면 지운 것만 기록하고 배포는 삭제로 표시하지 않는다 - 같은 요청을 다시 하면 이어서 지운다
    # 지울 DB 가 있으면(스냅샷·삭제·대기가 몇 분 걸린다) 서비스·이미지를 지운 뒤 배포를 deleting 으로 두고 바로 응답한다 - DB 처리는 백그라운드로 하고 끝나면 deleted, 실패하면 원래 상태로 돌아가 다시 누를 수 있다
    @staticmethod
    async def services_deploy_delete(db: AsyncSession, d_id: int, u_id: int | None = None, db_policy: str | None = None, confirm_drop: bool = False) -> dict:
        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

            if deploy.status in PROGRESS_STATUSES:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='진행 중인 배포는 삭제할 수 없습니다')

            Deploy_Service.services_deploy_db_job_check(d_id)

            if db_policy is not None and db_policy not in DB_DELETE_POLICIES:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail='DB 삭제 방식이 올바르지 않습니다 (snapshot·keep·drop 중 하나)')

            chosen_policy=db_policy or (deploy.database.delete_policy if deploy.database else None)
            if chosen_policy == 'drop' and not confirm_drop and deploy.database and deploy.database.state not in ('detected', 'deleted'):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail='DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요. 정말 지우려면 한 번 더 확인하고 confirm_drop=true 를 함께 보내 주세요')

            service_arn, repository_name, previous_status=deploy.service_arn, deploy.repository_name, deploy.status
            db_state=await Database_Service.services_database_state(db, d_id)
            # 만든 적 없는(detected) 기록이나 이미 지운 기록은 AWS 를 부를 일이 없다
            db_live=db_state is not None and db_state not in ('detected', 'deleted')
            deleted=[]
            session=None

            if service_arn or repository_name or db_live:
                session=await Deploy_Service.services_deploy_session(db, deploy, cleanup=True)

                if service_arn:
                    await Deploy_Service.services_deploy_service_delete(db, session, deploy, service_arn, "deleting")
                    deleted.append(service_arn)

                if repository_name:
                    await asyncio.to_thread(Express_Service.services_express_delete_repository, session, repository_name)
                    deleted.append(repository_name)

            gone={"endpoint": None, "running_since": None}
            if service_arn:
                gone.update({"service_arn": None, "service_name": None, "live_snapshot": None})
            if repository_name:
                gone.update({"repository_name": None, "image_uri": None})

            # 지울 DB 가 있다 - 서비스·이미지를 지운 기록을 남기고 배포를 deleting 으로 둔 채 DB 처리는 백그라운드로 넘긴다
            if db_live:
                restore_status='stopped' if previous_status == 'running' else previous_status
                await Deploy_Crud.crud_deploy_update(db, d_id, {**gone, "status": 'deleting'})
                if repository_name:
                    await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'previous', 'old')
                await Deploy_Crud.crud_deploy_log_create_many(db, [{"d_id": d_id, "step": "deleting", "level": "info",
                                                                   "message": "서비스·이미지를 지웠어요. DB를 처리하는 중이에요 (몇 분 걸려요)"}])
                await db.commit()

                if not Deploy_Service.services_deploy_db_job_start(d_id, 'delete', lambda: Deploy_Service.services_deploy_db_delete_job(d_id, db_policy, restore_status)):
                    await Deploy_Crud.crud_deploy_update(db, d_id, {"status": restore_status})
                    await db.commit()
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail='잠시 후 다시 눌러 주세요 (이전 작업을 정리하는 중입니다)')
                return {'message': '삭제를 시작했어요. 서비스·이미지는 지웠고 DB를 처리하는 데 몇 분 걸려요 - 진행 상황은 배포 로그에서 볼 수 있어요',
                        'deleted': deleted, 'status': 'deleting',
                        'database': {'state': 'deleting', 'policy': chosen_policy or 'snapshot'}}

            database=None
            try:
                database=await Database_Service.services_database_delete_for_deploy(db, session, deploy, db_policy)
            except Exception:
                # 서비스·이미지는 이미 지웠다 - 지운 것을 기록하고(떠 있다고 남기지 않는다) 배포는 그대로 둔 채 오류를 올린다
                await db.rollback()
                await Deploy_Crud.crud_deploy_update(db, d_id, {**gone, **({"status": 'stopped'} if previous_status == 'running' else {})})
                if repository_name:
                    await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'previous', 'old')
                await db.commit()
                raise

            await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "deleted", "endpoint": None, "running_since": None})

            # 저장소를 지웠으면 직전 버전(previous)의 이미지도 없다 - 되돌리기 대상에서 뺀다
            if repository_name:
                await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'previous', 'old')

            await db.commit()
            result={'message':'배포 삭제', 'deleted': deleted}
            if database is not None:
                result['database']=database
            return result

        except HTTPException:
            raise

        except Aws_Binding_Error as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"배포 삭제 실패 :{mask_text(str(e))}")


    # 헬스체크 - 이미 공개된 주소를 부르는 것이라 AWS 권한이 필요 없다 (기획서 03장)
    @staticmethod
    async def services_deploy_health(db: AsyncSession, d_id: int, u_id: int | None = None) -> Deploy_Health:
        deploy=await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)

        if not deploy.endpoint:
            return Deploy_Health(d_id=d_id, health='unknown', detail='아직 주소가 없습니다')

        url=deploy.endpoint.rstrip("/") + (deploy.health_check_path or "/")

        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                response=await client.get(url)

            health='healthy' if response.status_code < 400 else 'unhealthy'
            return Deploy_Health(d_id=d_id, health=health, status_code=response.status_code)

        except Exception as e:
            return Deploy_Health(d_id=d_id, health='unhealthy', detail=str(e)[:200])


    # 릴리스 기록 - 배포가 running 에 닿을 때 파이프라인이 부른다. 직전 previous 는 old, 지금 current 는 previous, 새 줄이 current (되돌리기 대상은 previous 하나뿐)
    # 같은 커밋·이미지가 다시 running 이 된 것(멈춤 후 다시 켜기 등)은 새 버전이 아니라 쌓지 않는다
    @staticmethod
    async def services_deploy_release_record(db: AsyncSession, d_id: int):
        try:
            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)

            if not deploy or deploy.status == 'deleted':
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail='해당 id의 배포가 없습니다')

            if not deploy.image_uri:
                return None

            current=await Deploy_Crud.crud_deploy_release_get_current(db, d_id)

            if current and current.image_uri == deploy.image_uri and current.commit_sha == deploy.commit_sha:
                return current

            await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'previous', 'old')
            await Deploy_Crud.crud_deploy_release_move_state(db, d_id, 'current', 'previous')
            new_release=await Deploy_Crud.crud_deploy_release_create(db, d_id, deploy.commit_sha, deploy.image_uri, 'current')

            await db.commit()
            await db.refresh(new_release)

            # 새 버전이 나왔으니 확인을 기다리던 지난 문제는 닫는다 (실패해도 릴리스 기록은 이미 끝났다)
            try:
                await Incident_Service.services_incident_close_needs_action(db, d_id)
            except Exception as e:
                logger.warning("지난 인시던트 종료 실패 d_id=%s : %s", d_id, mask_text(str(e))[:200])

            return new_release

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"릴리스 기록 실패 :{mask_text(str(e))}")


    # 현재 릴리스 조회 - 인시던트가 "새 버전 배포 직후인가"를 볼 때 쓴다. 없으면 None
    @staticmethod
    async def services_deploy_release_current(db: AsyncSession, d_id: int):
        return await Deploy_Crud.crud_deploy_release_get_current(db, d_id)


    # 되돌리기 대상 조회 - 직전 정상 버전(previous) 중 이미지 주소가 있는 가장 최근 것. 없으면 None
    @staticmethod
    async def services_deploy_release_previous(db: AsyncSession, d_id: int):
        return await Deploy_Crud.crud_deploy_release_get_previous(db, d_id)


    # 자동 되돌리기 대상 - 직전 버전(previous) 중 정상 확인된 적이 있고 이미지 주소가 있는 것만. 정상이었던 적 없는 버전은 되돌릴 곳이 아니다
    @staticmethod
    async def services_deploy_release_rollback_target(db: AsyncSession, d_id: int):
        previous=await Deploy_Service.services_deploy_release_previous(db, d_id)

        if previous is None or previous.healthy_since is None or not previous.image_uri:
            return None

        # 지금 떠 있는 이미지와 같은 버전으로는 되돌릴 이유가 없다
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        if deploy is not None:
            await db.refresh(deploy)
            if deploy.image_uri == previous.image_uri:
                return None

        return previous


    # 되돌린 결과 반영 - 배포의 이미지·커밋을 이전 버전으로, 나쁜 릴리스는 failed, 이전 버전은 current. 나쁜 커밋은 bad_commit_sha 에 남겨 자동 재배포를 막는다
    @staticmethod
    async def services_deploy_apply_rollback(db: AsyncSession, d_id: int, release, expected_image_uri: str | None = None):
        try:
            if release is None or release.d_id != d_id or release.state != 'previous' or not release.image_uri:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail='되돌릴 수 있는 이전 버전이 아닙니다')

            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)

            if not deploy or deploy.status == 'deleted':
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail='해당 id의 배포가 없습니다')

            # expected_image_uri 가 있으면 복구하는 사이 배포가 바뀌지 않았을 때만 반영한다 (새 배포의 상태를 덮어쓰지 않게)
            await db.refresh(deploy)
            if expected_image_uri is not None and (deploy.status != 'running' or deploy.image_uri != expected_image_uri):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DEPLOY_CHANGED_DETAIL)

            current=await Deploy_Crud.crud_deploy_release_get_current(db, d_id)
            bad_commit_sha=(current.commit_sha if current and current.commit_sha else None) or deploy.commit_sha

            if current is not None:
                await Deploy_Crud.crud_deploy_release_set_state(db, current.d_r_id, 'failed')
            await Deploy_Crud.crud_deploy_release_set_state(db, release.d_r_id, 'current')

            await Deploy_Crud.crud_deploy_update(db, d_id, {"image_uri": release.image_uri, "commit_sha": release.commit_sha,
                                                            "bad_commit_sha": bad_commit_sha})
            await db.commit()
            await db.refresh(deploy)
            return deploy

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"되돌리기 반영 실패 :{mask_text(str(e))}")


    # 감시가 이 커밋을 자동으로 다시 배포해도 되는가 - 되돌리며 기억한 나쁜 커밋이면 막고(True), 그보다 새 커밋이 오면 막힘을 풀고 통과(False)
    # deploy 는 방금 읽은 배포 행 (bad_commit_sha 가 없으면 DB 를 건드리지 않는다)
    @staticmethod
    async def services_deploy_watch_blocked(db: AsyncSession, deploy, commit_sha: str) -> bool:
        bad_commit_sha=getattr(deploy, "bad_commit_sha", None)

        if not bad_commit_sha:
            return False

        if commit_sha == bad_commit_sha:
            return True

        await Deploy_Crud.crud_deploy_update(db, deploy.d_id, {"bad_commit_sha": None})
        await db.commit()
        return False


    # 배포별 설정 변경 - 보낸 항목만 바꾼다 (자동 재배포, 자동 복구, 예정 사용 시간)
    # 예정 사용 시간은 null 을 보내면 계획을 지운다. 보낼 때마다 시간 초과 알림 기록(plan_notified_at)을 비워 알림을 다시 켠다
    @staticmethod
    async def services_deploy_settings_update(db: AsyncSession, d_id: int, body: Deploy_Settings_Update, u_id: int | None = None):
        try:
            await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)

            changes=body.model_dump(exclude_none=True, exclude={"planned_hours"})

            if "planned_hours" in body.model_fields_set:
                Deploy_Service.services_deploy_check_planned_hours(body.planned_hours)
                changes["planned_hours"]=None if body.planned_hours is None else float(body.planned_hours)
                changes["plan_notified_at"]=None

            if not changes:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail='변경할 설정을 하나 이상 보내 주세요')

            await Deploy_Crud.crud_deploy_update(db, d_id, changes)
            await db.commit()

            return await Deploy_Service.services_deploy_get_d_id(db, d_id, u_id)

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"설정 변경 실패 :{mask_text(str(e))}")


    # 예정 사용 시간 초과 점검 - 알림만 한다 (멈추거나 지우지 않는다). 시간이 지난 배포에 알림 기록(plan_notified_at)을 남기고 d_id 를 돌려준다
    # 정확히 경계(지난 시간 == 예정 시간)에서도 포함한다. 알림 기록이 있으면 다시 돌려주지 않는다 (멈췄다 켜거나 예정 시간을 바꾸면 비워진다)
    @staticmethod
    async def services_deploy_plan_check(db: AsyncSession, now: datetime | None = None) -> list[int]:
        try:
            now=now or datetime.now(timezone.utc).replace(tzinfo=None)

            due=[d for d in await Deploy_Crud.crud_deploy_get_plan_candidates(db)
                 if now - d.running_since >= timedelta(hours=d.planned_hours)]

            for deploy in due:
                await Deploy_Crud.crud_deploy_update(db, deploy.d_id, {"plan_notified_at": now})

            await db.commit()
            return [d.d_id for d in due]

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"예정 시간 점검 실패 :{mask_text(str(e))}")


    # 헬스체크 결과 반영 - running 인 배포만. health_state·last_health_at 을 갱신하고, 정상이면 current 릴리스의 healthy_since 를 처음 한 번 채운다
    # 이미 running 이 아니면 아무것도 쓰지 않고 False (커밋하지 않는다)
    @staticmethod
    async def services_deploy_health_apply(db: AsyncSession, d_id: int, ok: bool, checked_at: datetime) -> bool:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)

        if not deploy:
            return False

        # 세션이 이미 들고 있는 객체는 점검하는 사이 바뀐 상태를 모른다 - DB 의 지금 값으로 새로 읽는다
        await db.refresh(deploy)

        if deploy.status != 'running':
            return False

        await Deploy_Crud.crud_deploy_update(db, d_id, {"health_state": 'healthy' if ok else 'unhealthy', "last_health_at": checked_at})

        if ok:
            current=await Deploy_Crud.crud_deploy_release_get_current(db, d_id)
            if current and current.healthy_since is None:
                await Deploy_Crud.crud_deploy_release_mark_healthy(db, current.d_r_id, checked_at)

        await db.commit()
        return True


    # 월 사용량 - [start, end) 로 자른 가동 구간을 (배포, cpu, memory) 별로 합친다. 열린 구간은 end 까지 센다
    @staticmethod
    async def services_deploy_run_periods_usage(db: AsyncSession, start: datetime, end: datetime) -> list[Deploy_Run_Usage]:
        periods=await Deploy_Crud.crud_deploy_run_period_overlapping(db, start, end)

        totals: dict[tuple, float]={}
        names: dict[int, str]={}

        for period in periods:
            clipped_start=max(period.started_at, start)
            clipped_end=min(period.ended_at, end) if period.ended_at is not None else end
            seconds=(clipped_end - clipped_start).total_seconds()

            if seconds <= 0:
                continue

            if period.d_id not in names:
                names[period.d_id]=Deploy_Service._services_deploy_usage_name(await Deploy_Crud.crud_deploy_get_by_d_id(db, period.d_id), period.d_id)

            key=(period.d_id, period.u_id, period.cpu, period.memory)
            totals[key]=totals.get(key, 0.0) + seconds

        return [Deploy_Run_Usage(d_id=key[0], u_id=key[1], service_name=names[key[0]], cpu=key[2], memory=key[3], seconds=seconds)
                for key, seconds in totals.items()]


    # 사용량 표시 이름 - service_name, 없으면 repo_url 끝 두 마디(owner/repo), 배포 기록이 없으면 배포 #번호
    @staticmethod
    def _services_deploy_usage_name(deploy: Deploy | None, d_id: int) -> str:
        if deploy is None:
            return f"배포 #{d_id}"

        if deploy.service_name:
            return deploy.service_name

        parts=[part for part in (deploy.repo_url or "").rstrip("/").removesuffix(".git").split("/") if part]
        if len(parts) >= 2:
            return "/".join(parts[-2:])

        return f"배포 #{d_id}"


    # 가동 구간 채우기 - running_since 는 있는데 열린 구간이 없는 배포(기록 기능 이전 배포)마다 하나 연다. 만든 수를 돌려준다
    @staticmethod
    async def services_deploy_run_periods_backfill(db: AsyncSession) -> int:
        try:
            open_ids=await Deploy_Crud.crud_deploy_run_period_open_d_ids(db)
            created=0

            for deploy in await Deploy_Crud.crud_deploy_get_running_since_set(db):
                if deploy.d_id not in open_ids:
                    await Deploy_Crud.crud_deploy_run_period_open(db, deploy, deploy.running_since)
                    created+=1

            await db.commit()
            return created

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"가동 구간 채우기 실패 :{mask_text(str(e))}")
