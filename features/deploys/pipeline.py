import asyncio
import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, status as http_status

from shared.settings import settings
from shared.database import AsyncSessionLocal
from shared.masking import mask_text
from shared.proc import Proc_Error
from shared.llm import LLM_Unavailable

from features.deploys.crud import Deploy_Crud

from features.repos.services import Repo_Service
from features.repos.scheme import Repo_App, Repo_Detect
from features.dockerfiles.services import Dockerfile_Service
from features.dockerfiles.scheme import Dockerfile_Result
from features.builds.services import Build_Service
from features.builds.builder import Builder_Service
from features.builds.remote import Builder_Unavailable
from features.express.services import Express_Service, Express_Error, SCALING_KEYS
from features.explains.services import Explain_Service
from features.accounts.services import Aws_Account_Service, Github_Service
from features.envvars.services import Env_Service
from features.envvars.scheme import Env_Found
from features.databases.services import Database_Service, Database_Pending
from features.databases.scheme import Database_Unsupported
from features.notifications.services import Notification_Service
from features.stacks.services import Stack_Service
from features.stacks.render import Stack_Render_Service, Stack_Render_Error, STACK_PORT, STACK_HEALTH_PATH
from features.stacks.scheme import Stack_Plan

logger=logging.getLogger(__name__)

# 함께 배포의 화면 빌드 실패 문구 머리 - 이어하기와 실패 처리가 이 머리로 알아본다 (explains 의 규칙도 같은 글)
FRONT_BUILD_FAILED="화면 빌드에 실패했어요"
STACK_COPY_FAILED="빌드용 복사본을 만들지 못했어요"
STACK_WRITE_FAILED="빌드용 설정 파일을 만들지 못했어요"
# '백엔드만'인데 화면 앱이 올라가게 되는 문구 머리 - 이어하기가 이 머리로 알아본다
SINGLE_NO_BACK="'백엔드만 배포'를 할 수 없어요"

# 배포 파이프라인 (M3)
# 클론 -> 언어 판별(규칙) -> Dockerfile 생성(템플릿+LLM) -> 빌드 -> 푸시 -> (DB 준비 ->) 배포
# 자동으로 하는 것은 되돌리기 하나. 실패하면 멈추고, 원인을 설명하고, 묻는다 (기획서 03장)

PROGRESS_STATUSES=['queued', 'cloning', 'analyzing', 'generating', 'building', 'pushing', 'provisioning_db', 'deploying', 'deleting']
# 이어하기에서 실패 지점 앞뒤를 가르는 순서 (다시 배포는 처음부터가 아니라 여기서부터)
STEP_ORDER=['cloning', 'analyzing', 'generating', 'building', 'pushing', 'provisioning_db', 'deploying']
# 살아 있는 서비스가 있는 배포를 다시 돌릴 때, 파이프라인이 서비스 배포 전에 덮어쓰는 열 - 서비스가 실제로 쓰는 값을 deploys.live_snapshot 에 먼저 남겨 둔다 (DB 선택 취소가 되돌린다)
LIVE_SNAPSHOT_FIELDS=('commit_sha', 'image_uri', 'repository_name', 'port', 'health_check_path', 'dockerfile', 'dockerfile_source', 'fix_count',
                      'language', 'support_level', 'app_dir', 'front_dir', 'back_port', 'back_health_path', 'error_step', 'error_msg', 'explain')
STEP_LABELS={'cloning': '클론', 'analyzing': '판별', 'generating': 'Dockerfile', 'building': '빌드', 'pushing': '푸시', 'provisioning_db': 'DB 준비', 'deploying': '배포'}
# 서비스 연결 역할을 방금 만들었을 때 AWS 에 반영되길 기다리는 시간(초) - 바로 서비스를 만들면 "Unable to assume the service linked role" 로 거절된다 (새 계정 첫 배포, 2026-12-21 실제 확인)
SERVICE_LINKED_ROLE_SETTLE_SECONDS=30


# 로그 버퍼 - git·docker 출력은 작업 스레드에서 오므로 모아 두었다가 비동기로 DB에 쓴다
class Deploy_Log_Buffer:

    def __init__(self, d_id:int):
        self.d_id=d_id
        self.step='queued'
        self.lines:list[dict]=[]
        self.lock=threading.Lock()
        self.stopped=False

    # 로그 한 줄 추가 (스레드 안전)
    def buffer_add(self, message:str, level:str='info') -> None:
        message=mask_text(message)[:2000]
        if not message:
            return
        with self.lock:
            self.lines.append({"d_id": self.d_id, "step": self.step, "level": level, "message": message})

    # 모인 로그를 DB에 쓴다
    async def buffer_flush(self) -> None:
        with self.lock:
            lines, self.lines=self.lines, []

        if not lines:
            return

        async with AsyncSessionLocal() as db:
            await Deploy_Crud.crud_deploy_log_create_many(db, lines)
            await db.commit()

    # 1초마다 비운다
    async def buffer_flush_loop(self) -> None:
        while not self.stopped:
            await self.buffer_flush()
            await asyncio.sleep(1)
        await self.buffer_flush()


class Deploy_Pipeline:
    # 실행 중인 작업 - 참조를 잡고 있어야 중간에 사라지지 않는다
    tasks:dict[int, asyncio.Task]={}


    # 파이프라인 시작 - 같은 배포를 두 번 돌리지 않는다. start_step 을 주면 그 단계부터 (멈춘 배포를 다시 켤 때 'deploying')
    @staticmethod
    def pipeline_start(d_id:int, start_step:str|None=None) -> bool:
        running=Deploy_Pipeline.tasks.get(d_id)
        if running and not running.done():
            return False

        task=asyncio.create_task(Deploy_Pipeline.pipeline_run(d_id, start_step))
        Deploy_Pipeline.tasks[d_id]=task
        task.add_done_callback(lambda _: Deploy_Pipeline.tasks.pop(d_id, None))
        return True


    # 지금 시각 - 다른 기능과 같은 형식 (UTC, 시간대 표시 없음)
    @staticmethod
    def pipeline_now() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)


    # 서비스가 지금 쓰는 값 남기기 - 서비스가 있는 배포를 다시 돌리기 시작할 때, 어떤 열도 덮기 전에 한 번. 같은 서비스에 대한 값이 이미 있으면(이어서 도는 실행) 새로 쓰지 않는다
    # 다시 돌리기 전 상태는 error_step 이 있으면 failed(서비스를 남긴 실패), 없으면 running
    # reliable=False: 값이 서비스가 쓰는 것과 같다고 믿을 수 없다 (이어서 도는 실행인데 남겨 둔 값이 없어 기록이 이미 덮였을 수 있다) - 취소가 이 값으로 기록을 되돌리지 않는다
    @staticmethod
    async def pipeline_snapshot_live(d_id:int, deploy, reliable:bool=True) -> None:
        try:
            existing=json.loads(deploy.live_snapshot) if deploy.live_snapshot else None
        except ValueError:
            existing=None
        if existing and existing.get("service_arn") == deploy.service_arn:
            return

        data={name: getattr(deploy, name) for name in LIVE_SNAPSHOT_FIELDS}
        data["service_arn"]=deploy.service_arn
        data["status_before"]='failed' if deploy.error_step else 'running'
        data["reliable"]=reliable
        await Deploy_Pipeline.pipeline_update(d_id, live_snapshot=json.dumps(data, ensure_ascii=False))


    # ECS 에 새 이미지를 보내기 직전 - 이 뒤로는 서비스가 새 이미지를 쓸 수 있어(실패해도 모른다) 남겨 둔 값을 믿을 수 없다고 표시한다. 남겨 둔 값이 없으면 아무것도 하지 않는다
    @staticmethod
    async def pipeline_snapshot_unreliable(d_id:int) -> None:
        async with AsyncSessionLocal() as db:
            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
            try:
                data=json.loads(deploy.live_snapshot) if deploy and deploy.live_snapshot else None
            except ValueError:
                data=None
            if not isinstance(data, dict) or data.get("reliable") is False:
                return
            data["reliable"]=False
            await Deploy_Crud.crud_deploy_update(db, d_id, {"live_snapshot": json.dumps(data, ensure_ascii=False)})
            await db.commit()


    # 상태·필드 저장 - 단계마다 짧은 세션을 따로 연다
    @staticmethod
    async def pipeline_update(d_id:int, **update_data) -> None:
        async with AsyncSessionLocal() as db:
            await Deploy_Crud.crud_deploy_update(db, d_id, update_data)
            await db.commit()


    # 스캔한 환경변수 저장 - 이름만 저장한다. 사용자가 이미 넣은 값은 그대로 둔다
    @staticmethod
    async def pipeline_save_envs(d_id:int, found:list[Env_Found]) -> None:
        async with AsyncSessionLocal() as db:
            await Env_Service.services_env_save_found(db, d_id, found)


    # AWS 세션 준비 (M6) - 연결된 계정 있으면 위임 세션, 없으면 개발 세션 (끔 모드는 M1~M5 그대로). 끊긴 연결·허락 없는 서버 계정은 판정 함수가 막는다 (Aws_Binding_Error)
    # deploys/services.py 가 이 파일을 임포트하므로 순환을 피해 함수 안에서 임포트한다
    @staticmethod
    async def pipeline_get_aws_session(deploy):
        from features.deploys.services import Deploy_Service

        async with AsyncSessionLocal() as db:
            return await Deploy_Service.services_deploy_session(db, deploy)


    # AWS 를 부르기 전에 세션 판정만 먼저 - 끊긴 연결이면 클론·빌드를 하기 전에 멈춘다 (실패 단계는 시작하려던 단계)
    @staticmethod
    async def pipeline_check_aws(deploy) -> None:
        from features.deploys.services import Deploy_Service

        async with AsyncSessionLocal() as db:
            await Deploy_Service.services_deploy_binding_check(db, deploy)


    # GitHub 설치 토큰 (M6) - 배포에 저장된 것은 우리 g_id 다. GitHub 의 installation_id 로 바꿔서 토큰을 받는다. 연결 없으면 None (public 클론)
    @staticmethod
    async def pipeline_get_github_token(github_installation_id:int|None):
        if not github_installation_id:
            return None

        async with AsyncSessionLocal() as db:
            return await Github_Service.services_github_token_by_g_id(db, github_installation_id)


    # 서비스 연결 역할을 방금 만들었으면 반영될 때까지 잠깐 기다린다 - 만든 게 없으면 기다리지 않는다
    @staticmethod
    async def pipeline_service_linked_roles_settle(made_roles:list[str], buffer):
        if not made_roles:
            return

        buffer.buffer_add(f"만든 역할이 AWS 에 반영되도록 {SERVICE_LINKED_ROLE_SETTLE_SECONDS}초 기다립니다")
        await asyncio.sleep(SERVICE_LINKED_ROLE_SETTLE_SECONDS)


    # ECS 역할 ARN (M6) - 연결된 계정이면 그 계정의 역할, 없으면 None 이라 .env 값을 쓴다
    @staticmethod
    async def pipeline_get_role_arns(aws_account_id:int|None):
        async with AsyncSessionLocal() as db:
            return await Aws_Account_Service.services_aws_account_role_arns(db, aws_account_id)


    # 단계 전환
    @staticmethod
    async def pipeline_step(buffer:Deploy_Log_Buffer, status:str, message:str) -> None:
        buffer.step=status
        buffer.buffer_add(message, 'cmd')
        await Deploy_Pipeline.pipeline_update(buffer.d_id, status=status)


    # 파이프라인 실행
    @staticmethod
    async def pipeline_run(d_id:int, start_step:str|None=None) -> None:
        buffer=Deploy_Log_Buffer(d_id)
        flusher=asyncio.create_task(buffer.buffer_flush_loop())

        try:
            await Deploy_Pipeline.pipeline_steps(d_id, buffer, start_step)

        except Exception as e:
            await Deploy_Pipeline.pipeline_fail(d_id, buffer, e)

        finally:
            buffer.stopped=True
            try:
                await flusher
            finally:
                await Deploy_Pipeline.pipeline_builder_close(d_id)


    # 빌더 정리 - 빌더를 고를 수 없거나 정리가 실패해도 배포 결과를 바꾸지 않는다 (여러 번 불러도 안전)
    @staticmethod
    async def pipeline_builder_close(d_id:int) -> None:
        try:
            builder=Builder_Service.services_builder_get()
            await asyncio.to_thread(builder.services_builder_close, d_id)
        except Exception as e:
            logger.warning("빌더 정리 실패 d_id=%s : %s", d_id, mask_text(str(e)))


    # 이어서 시작할 단계 - 실패 지점 앞 단계는 저장된 값이 남아 있으면 다시 하지 않는다
    @staticmethod
    async def pipeline_resume_from(d_id:int, deploy) -> str:
        if deploy.error_step not in STEP_ORDER:
            return 'cloning'
        if not deploy.commit_sha:
            return 'cloning'
        # 클론에서 실패했으면 새 커밋을 받지 못한 것 - 남은 예전 커밋·이미지로 이어 가면 옛 버전이 다시 배포된다 (2026-12-06 실제 확인)
        if deploy.error_step == 'cloning':
            return 'cloning'
        # 함께 배포가 레포의 코드 때문에 멈췄으면(판별·화면 빌드) 고친 커밋을 받아야 한다
        if deploy.app_mode == 'fullstack' and (deploy.error_step == 'analyzing' or (
                deploy.error_step == 'building' and (deploy.error_msg or '').startswith(FRONT_BUILD_FAILED))):
            return 'cloning'
        # '백엔드만'이 화면 앱이라 멈춘 것도 레포를 고친 커밋이 필요하다
        if (deploy.app_mode == 'single' and deploy.error_step == 'analyzing'
                and (deploy.error_msg or '').startswith(SINGLE_NO_BACK)):
            return 'cloning'
        if deploy.error_step == 'analyzing':
            return 'analyzing'
        if not (deploy.language and deploy.support_level):
            return 'analyzing'
        if deploy.error_step == 'generating':
            return 'generating'
        if not deploy.dockerfile:
            return 'generating'
        if deploy.error_step == 'building':
            return 'building'

        if deploy.error_step == 'pushing' or not deploy.image_uri:
            # 빌드까지는 끝났던 경우, 또는 올려 둔 이미지를 작업 종료 때 지운 경우 - 로컬에 이미지가 남아 있으면 빌드도 건너뛴다
            image_tag=f"deploy-wizard-{d_id}:{deploy.commit_sha[:7]}"
            # BUILDER 값이 틀리면 이미지가 있는지 알 수 없다 - 'pushing' 으로 두면 곧 멈출 때 이어할 지점이 남고, 고친 뒤 다시 확인한다
            try:
                builder=Builder_Service.services_builder_get()
            except ValueError:
                return 'pushing'
            exists=await asyncio.to_thread(builder.services_builder_image_exists, d_id, image_tag)
            return 'pushing' if exists else 'building'

        # 이미지까지 올린 뒤 DB 준비에서 멈춘 배포는 DB 준비부터 (배포로 건너뛰면 DB 가 빠진다)
        if deploy.error_step == 'provisioning_db':
            return 'provisioning_db'

        return 'deploying'


    # Dockerfile 결과로 저장할 값 - 함께 배포는 밖에 여는 값이 고정이고, 백엔드의 값은 back_* 에 둔다 (M8)
    @staticmethod
    def pipeline_dockerfile_fields(result:Dockerfile_Result, fullstack:bool) -> dict:
        fields={"dockerfile": result.dockerfile, "dockerfile_source": result.source}
        if fullstack:
            fields.update(port=STACK_PORT, health_check_path=STACK_HEALTH_PATH,
                          back_port=result.port, back_health_path=result.health_check_path)
        else:
            fields.update(port=result.port, health_check_path=result.health_check_path)
        return fields


    # 함께 배포를 고른 배포는 못 하게 됐으면 멈춘다 - 조용히 백엔드만 올리지 않는다
    @staticmethod
    def pipeline_stack_require(plan:Stack_Plan|None) -> Stack_Plan:
        if plan is None or not plan.available:
            reason=plan.reason if plan else "앱을 하나만 찾았어요 - 화면 1개와 백엔드 1개가 있어야 해요"
            raise ValueError(f"함께 배포를 할 수 없어요 - {reason}")
        return plan


    # '백엔드만'은 백엔드를 가려내지 못했고 올라갈 첫 앱이 화면이면 멈춘다. 첫 앱이 화면이 아니거나 앱이 하나면(plan 없음) 지금까지처럼
    @staticmethod
    def pipeline_single_require(plan:Stack_Plan|None, repo_path:Path, detect:Repo_Detect) -> None:
        if plan is None or plan.back is not None:
            return
        if detect.language == "node" and Stack_Service.services_stack_is_front(repo_path / detect.app_dir):
            raise ValueError(f"{SINGLE_NO_BACK} - 배포될 {Stack_Service.services_stack_show(detect.app_dir)} 앱이 화면(정적 파일) 앱이고, "
                             f"이 레포 모양에서는 백엔드를 골라 올릴 수 없어요 ({plan.reason})")


    # 복사본 만들기 (examples 면 분석용 예시 파일까지) -> 바꾼 줄. 409 가 아닌 오류에는 서버 경로가 섞일 수 있어 서버 로그에만 남긴다
    @staticmethod
    async def pipeline_stack_copy(d_id:int, repo_path:Path, plan:Stack_Plan, workspace:Path, examples:bool=False) -> list[str]:
        try:
            changed=await asyncio.to_thread(Stack_Service.services_stack_prepare, repo_path, plan, workspace)
            if examples:
                await asyncio.to_thread(Stack_Service.services_stack_copy_examples, repo_path, plan, workspace)
            return changed

        except Exception as e:
            if isinstance(e, HTTPException) and e.status_code == http_status.HTTP_409_CONFLICT:
                raise ValueError(str(e.detail))
            logger.warning("함께 배포 복사본 실패 d_id=%s : %s", d_id, mask_text(str(getattr(e, "detail", e))))
            raise ValueError(STACK_COPY_FAILED)


    # 이미지를 만들 복사본 workspace/front·back 만들기 -> 백엔드 폴더. 바꾼 줄과 경고를 로그에 남긴다
    @staticmethod
    async def pipeline_stack_prepare(buffer:Deploy_Log_Buffer, repo_path:Path, plan:Stack_Plan, workspace:Path) -> Path:
        changed=await Deploy_Pipeline.pipeline_stack_copy(buffer.d_id, repo_path, plan, workspace)

        for line in changed:
            buffer.buffer_add(f"빌드용 복사본에서 바꿨어요 :{line}")
        for warning in Stack_Service.services_stack_summary(plan).warnings:
            buffer.buffer_add(warning, 'warn')

        return workspace / "back"


    # 함께 배포를 고르지 않은 두 앱 레포 - 이유 한 줄만 더한다. 판정이 실패해도 배포는 지금처럼 간다
    @staticmethod
    async def pipeline_stack_note(buffer:Deploy_Log_Buffer, repo_path:Path, detect:Repo_Detect) -> None:
        try:
            plan=await asyncio.to_thread(Stack_Service.services_stack_plan, repo_path, detect)
            if plan is None:
                return
            if plan.available:
                buffer.buffer_add("화면 + API 를 함께 배포할 수 있는 레포예요 - 고르지 않아 하나만 배포합니다")
            else:
                buffer.buffer_add(f"함께 배포는 할 수 없어요 - {plan.reason}")
        except Exception:
            pass


    # 환경변수 이름과 DB 힌트. 화면과 갈라지는 레포(plan)는 분석 화면과 같게 - 예시 파일까지 넣은 백엔드 복사본을 따로 만들어 읽고 지우며, 화면 빌드 변수는 뺀다
    # 이미지를 만드는 복사본에는 .env* 를 넣지 않는다. required 가 아니면(백엔드만) 복사본을 못 만들 때 분석 화면처럼 원래 폴더를 읽는다
    @staticmethod
    async def pipeline_read_app(d_id:int, app_path:Path, repo_path:Path, plan:Stack_Plan|None,
                                scan_path:Path, required:bool=True) -> tuple[list[Env_Found], list[str]]:
        try:
            copied=False
            if plan:
                try:
                    await Deploy_Pipeline.pipeline_stack_copy(d_id, repo_path, plan, scan_path, examples=True)
                    await asyncio.to_thread(Repo_Service.services_repo_normalize, scan_path / "back")
                    app_path=scan_path / "back"
                    copied=True
                except ValueError:
                    if required:
                        raise

            found=await Env_Service.services_env_analyze(app_path)
            if copied:
                found=[env for env in found if env.source == "code" or env.name not in plan.read.build_vars]
            hints=await asyncio.to_thread(Database_Service.services_database_hints, app_path)

            return found, hints

        finally:
            # 지우기 실패가 배포를 멈추지 않게 삼킨다
            if plan:
                try:
                    await asyncio.to_thread(Repo_Service.services_repo_remove, scan_path)
                except Exception:
                    pass


    # 빌드 설정 파일 쓰기 - 렌더러가 만든 이유는 그대로 올리고, 그 밖의 오류에는 서버 경로가 섞일 수 있어 서버 로그에만 남긴다
    @staticmethod
    async def pipeline_stack_write(d_id:int, write, *args) -> Path:
        try:
            return await asyncio.to_thread(write, *args)

        except Stack_Render_Error:
            raise

        except (OSError, ValueError) as e:
            logger.warning("함께 배포 설정 파일 쓰기 실패 d_id=%s : %s", d_id, mask_text(str(e)))
            raise ValueError(STACK_WRITE_FAILED)


    # 화면 빌드 - 사용자 코드라 실패해도 자동으로 고치지 않는다. Docker 에 못 닿는 오류는 그대로 올린다
    @staticmethod
    async def pipeline_build_front(buffer:Deploy_Log_Buffer, workspace:Path, plan:Stack_Plan, front_tag:str) -> None:
        front_path=await Deploy_Pipeline.pipeline_stack_write(buffer.d_id, Stack_Render_Service.services_stack_write_front,
                                                              workspace, plan.read)
        buffer.buffer_add("화면을 빌드합니다")
        builder=Builder_Service.services_builder_get()

        try:
            await asyncio.to_thread(builder.services_builder_build, buffer.d_id, front_path, front_tag,
                                    plan.front.support_level, buffer.buffer_add)
        except Proc_Error as e:
            # 빌더 인프라 오류와 Docker 에 못 닿는 오류는 화면 코드 탓이 아니다 - 감싸지 않는다
            if isinstance(e, Builder_Unavailable) or Build_Service.services_build_docker_unreachable(e.output):
                raise
            raise Proc_Error(f"{FRONT_BUILD_FAILED}. {Stack_Service.services_stack_show(plan.front.app_dir)} 의 코드를 "
                             "확인해 주세요 (자동으로 고치지 않아요)", e.output)


    # 합치기 빌드 - 백엔드 이미지에 nginx 와 화면 파일을 더한다
    @staticmethod
    async def pipeline_build_final(buffer:Deploy_Log_Buffer, workspace:Path, plan:Stack_Plan, result:Dockerfile_Result,
                                   back_tag:str, front_tag:str, image_tag:str) -> None:
        builder=Builder_Service.services_builder_get()
        config=await asyncio.to_thread(builder.services_builder_image_config, buffer.d_id, back_tag)
        final_path=await Deploy_Pipeline.pipeline_stack_write(buffer.d_id, Stack_Render_Service.services_stack_write_final,
                                                              workspace, plan.read, result.port, result.health_check_path,
                                                              back_tag, front_tag, config)
        buffer.buffer_add("화면과 백엔드를 한 이미지로 합칩니다")
        await asyncio.to_thread(builder.services_builder_build, buffer.d_id, final_path, image_tag, "official", buffer.buffer_add)


    # 단계들
    @staticmethod
    async def pipeline_steps(d_id:int, buffer:Deploy_Log_Buffer, start_step:str|None=None) -> None:
        async with AsyncSessionLocal() as db:
            deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)

        if not deploy:
            return

        repo_url, branch=deploy.repo_url, deploy.branch
        cpu, memory=deploy.cpu, deploy.memory
        # 증설 값은 4개가 다 있을 때만 쓴다 (일부만 있으면 보내지 않는다)
        scaling_values=(deploy.min_tasks, deploy.max_tasks, deploy.scale_metric, deploy.scale_target)
        scaling=dict(zip(SCALING_KEYS, scaling_values)) if all(v is not None for v in scaling_values) else None
        service_arn=deploy.service_arn
        slug=Repo_Service.services_repo_slug(repo_url)
        repo_path=settings.work_path / f"deploy_{d_id}"
        # 화면 + API 함께 배포 (M8) - 이미지는 복사본에서 만든다. app_mode 가 비면 지금까지처럼 앱 하나
        fullstack=deploy.app_mode == 'fullstack'
        workspace=settings.work_path / f"stack_{d_id}"
        plan=None

        resume=start_step or await Deploy_Pipeline.pipeline_resume_from(d_id, deploy)

        # 작업 종료로 이미지를 지웠으면 DB 준비·배포 단계만 돌릴 수 없다 - 평소 이어하기 규칙으로
        if resume in ('provisioning_db', 'deploying') and not deploy.image_uri:
            resume=await Deploy_Pipeline.pipeline_resume_from(d_id, deploy)

        resume_index=STEP_ORDER.index(resume)

        # 끊긴 연결·허락 없는 서버 계정은 시작 전에 막는다 - 클론·빌드를 헛돌리지 않는다. 오류 기록은 이 단계로 남는다
        buffer.step=resume
        # 이미지를 만드는 곳 - BUILDER 값이 틀렸으면 클론·Docker 작업 전에, 이어할 단계를 남기고 멈춘다
        builder=Builder_Service.services_builder_get()
        # 빌더 준비 - 원격일 때만 서버 계정 세션을 넘긴다 (원격 빌더가 작업 파일 주소를 만들 때 쓴다). 로컬은 세션 없이(None) 아무 일도 하지 않는다
        builder_session=Aws_Account_Service.services_aws_account_builder_server_session() if Builder_Service.services_builder_is_remote() else None
        await asyncio.to_thread(builder.services_builder_open, d_id, builder_session)
        await Deploy_Pipeline.pipeline_check_aws(deploy)
        buffer.step='queued'

        # 올려 둔 이미지가 ECR 에서 사라졌으면(수명 주기 규칙·손으로 삭제) 배포 단계만 돌려도 작업이 이미지를 받지 못해 멈춘다 - 처음부터 다시 만든다
        session=None
        if resume in ('provisioning_db', 'deploying') and deploy.image_uri and deploy.repository_name:
            try:
                session=await Deploy_Pipeline.pipeline_get_aws_session(deploy)
                present=await asyncio.to_thread(Build_Service.services_build_registry_has_image, session,
                                                deploy.repository_name, deploy.image_uri.rsplit(":", 1)[-1])
            except Exception:
                # 확인하지 못하면 예전처럼 이어 간다 - 확인 실패로 멀쩡한 배포를 다시 빌드하지 않는다
                present=True

            if not present:
                buffer.buffer_add("올려 둔 이미지가 레지스트리에 없어 레포부터 다시 만듭니다", 'warn')
                resume='cloning'
                resume_index=0

        # 아래에서 기록이 새 빌드 값으로 바뀌므로, 떠 있는 서비스가 쓰는 값을 먼저 남긴다 (서비스는 배포 단계에 가서야 바뀐다)
        # 처음부터 도는 실행이 아니면(이어서 돎) 기록이 앞선 실행에 이미 덮였을 수 있다 - 남겨 둔 값이 없었다면 믿을 수 없는 값으로 표시한다
        if service_arn:
            await Deploy_Pipeline.pipeline_snapshot_live(d_id, deploy, reliable=resume_index == 0)

        await Deploy_Pipeline.pipeline_update(d_id, error_step=None, error_msg=None, explain=None)

        if resume != 'cloning':
            buffer.step=resume
            buffer.buffer_add(f"{STEP_LABELS[resume]} 단계부터 이어서 진행합니다 (커밋 {deploy.commit_sha[:7]})", 'cmd')

        # 1. 클론 - GitHub 설치가 연결돼 있으면 그 설치의 토큰으로 (private 레포도 가능)
        if resume_index <= 0:
            await Deploy_Pipeline.pipeline_step(buffer, 'cloning', f"레포를 가져옵니다 :{repo_url}" + (f" ({branch})" if branch else ""))
            token=await Deploy_Pipeline.pipeline_get_github_token(deploy.github_installation_id)
            commit_sha=await asyncio.to_thread(Repo_Service.services_repo_clone, repo_url, branch, repo_path, buffer.buffer_add, token)
            buffer.buffer_add(f"커밋 {commit_sha[:7]}")
            await Deploy_Pipeline.pipeline_update(d_id, commit_sha=commit_sha)
        else:
            commit_sha=deploy.commit_sha

        # 2. 언어 판별 (규칙)
        if resume_index <= 1:
            await Deploy_Pipeline.pipeline_step(buffer, 'analyzing', "매니페스트로 언어를 판별합니다")
            detect=await asyncio.to_thread(Repo_Service.services_repo_detect, repo_path)

            # 함께 배포·'백엔드만'을 고른 배포는 백엔드가 주 앱이다
            if deploy.app_mode in ('fullstack', 'single'):
                plan=await asyncio.to_thread(Stack_Service.services_stack_plan, repo_path, detect)
                if fullstack:
                    plan=Deploy_Pipeline.pipeline_stack_require(plan)
                else:
                    await asyncio.to_thread(Deploy_Pipeline.pipeline_single_require, plan, repo_path, detect)
                if plan and plan.back:
                    apps=[Repo_App(**detect.model_dump(exclude={"other_apps"})), *detect.other_apps]
                    detect=Repo_Detect(**plan.back.model_dump(),
                                       other_apps=[app for app in apps if app.app_dir != plan.back.app_dir])

            if fullstack:
                detect=detect.model_copy(update={"has_dockerfile": False})
                app_path=await Deploy_Pipeline.pipeline_stack_prepare(buffer, repo_path, plan, workspace)
            else:
                app_path=repo_path if detect.app_dir == "." else repo_path / detect.app_dir

            level_label="정식 지원" if detect.support_level == "official" else "실험 지원"
            buffer.buffer_add(f"{detect.language} ({level_label}) · {detect.app_dir}/{detect.manifest}")
            if fullstack:
                buffer.buffer_add(f"화면 + API 를 함께 배포합니다 · 화면 {Stack_Service.services_stack_show(plan.front.app_dir)}")
            else:
                for other in detect.other_apps:
                    buffer.buffer_add(f"다른 앱도 발견했습니다 :{other.app_dir} ({other.language}) - 지금은 하나만 배포합니다", 'warn')
                if deploy.app_mode is None and detect.other_apps:
                    await Deploy_Pipeline.pipeline_stack_note(buffer, repo_path, detect)

            for note in await asyncio.to_thread(Repo_Service.services_repo_normalize, app_path):
                buffer.buffer_add(note, 'warn')

            await Deploy_Pipeline.pipeline_update(d_id, language=detect.language, support_level=detect.support_level,
                                                  app_dir=detect.app_dir,
                                                  front_dir=plan.front.app_dir if fullstack else None,
                                                  readme_excerpt=await asyncio.to_thread(Repo_Service.services_repo_readme, repo_path))

            # 환경변수 이름 찾기 - 이름만 저장하고, 로그에도 개수만 남긴다
            # '백엔드만'도 함께 배포할 수 있는 레포면 분석 화면처럼 화면 폴더를 빼고 읽는다
            found, hints=await Deploy_Pipeline.pipeline_read_app(d_id, app_path, repo_path,
                                                                 plan if plan and plan.available else None,
                                                                 settings.work_path / f"stack_{d_id}_scan", required=fullstack)
            await Deploy_Pipeline.pipeline_save_envs(d_id, found)
            buffer.buffer_add(f"환경변수 {len(found)}개를 찾았습니다 (필수 {sum(1 for f in found if f.required)}개)")

            # 데이터베이스가 필요한 앱인지 - 의존성 힌트와 환경변수 이름으로 감지만 한다 (만들지는 다음 단계에서 사용자가 고른 뒤)
            async with AsyncSessionLocal() as db:
                need=await Database_Service.services_database_prepare(db, d_id, found, hints)
            if isinstance(need, Database_Unsupported):
                buffer.buffer_add(need.reason, 'warn')
            elif need is not None:
                buffer.buffer_add(f"PostgreSQL을 쓰는 앱으로 보여요 (변수 :{', '.join(need.env_names)})")
        else:
            detect=Repo_App(language=deploy.language, support_level=deploy.support_level,
                            app_dir=deploy.app_dir or ".", manifest="")
            # 함께 배포는 빌드할 일이 남았으면 판정과 복사본을 다시 만든다 (저장하지 않는 값이다)
            if fullstack and resume_index <= 3:
                redetect=await asyncio.to_thread(Repo_Service.services_repo_detect, repo_path)
                plan=Deploy_Pipeline.pipeline_stack_require(
                    await asyncio.to_thread(Stack_Service.services_stack_plan, repo_path, redetect))
                detect=plan.back.model_copy(update={"has_dockerfile": False})
                app_path=await Deploy_Pipeline.pipeline_stack_prepare(buffer, repo_path, plan, workspace)
                for note in await asyncio.to_thread(Repo_Service.services_repo_normalize, app_path):
                    buffer.buffer_add(note, 'warn')
            else:
                # Dockerfile 을 만들려면 매니페스트·has_dockerfile 이 필요하다 - 저장하지 않는 값이라 클론해 둔 폴더에서 같은 앱을 다시 찾는다
                if resume_index == 2:
                    redetect=await asyncio.to_thread(Repo_Service.services_repo_detect, repo_path)
                    detect=next((app for app in (redetect, *redetect.other_apps) if app.app_dir == detect.app_dir), detect)
                app_path=repo_path if detect.app_dir == "." else repo_path / detect.app_dir

        # 3. Dockerfile 생성 (템플릿 + LLM)
        if resume_index <= 2:
            await Deploy_Pipeline.pipeline_step(buffer, 'generating', "Dockerfile을 준비합니다")
            result=await Dockerfile_Service.services_dockerfile_generate(app_path, detect, repo_url, commit_sha)
            await asyncio.to_thread(Dockerfile_Service.services_dockerfile_write, app_path, result)

            buffer.buffer_add(f"출처 {result.source}" + (" (캐시)" if result.cached else "") + f" · 포트 {result.port}")
            if result.reason:
                buffer.buffer_add(result.reason, 'warn' if result.source == 'template_rule' else 'info')

            await Deploy_Pipeline.pipeline_update(d_id, **Deploy_Pipeline.pipeline_dockerfile_fields(result, fullstack),
                                                  fix_count=0)
        else:
            # 함께 배포의 Dockerfile 은 백엔드 것이다 - 포트·경로도 백엔드 값으로
            port=deploy.back_port if fullstack else deploy.port
            health_check_path=deploy.back_health_path if fullstack else deploy.health_check_path
            result=Dockerfile_Result(dockerfile=deploy.dockerfile, port=port,
                                     health_check_path=health_check_path or "/", source=deploy.dockerfile_source)
            # 함께 배포는 빌드를 건너뛰면 복사본이 없다
            if not (fullstack and resume_index > 3):
                await asyncio.to_thread(Dockerfile_Service.services_dockerfile_write, app_path, result)

        # 4. 빌드 - 실패하면 Dockerfile만 자가수정 (정식 2회, 실험 1회)
        image_tag=f"deploy-wizard-{d_id}:{commit_sha[:7]}"
        # 함께 배포는 화면 -> 백엔드 -> 합치기 세 번 빌드한다. 올리는 것은 합친 image_tag 하나
        front_tag=f"deploy-wizard-{d_id}-front:{commit_sha[:7]}"
        back_tag=f"deploy-wizard-{d_id}-back:{commit_sha[:7]}"
        fix_limit=settings.fix_limit_official if detect.support_level == "official" else settings.fix_limit_experimental
        fix_count=deploy.fix_count if resume_index == 3 else 0

        if resume_index <= 3:
            await Deploy_Pipeline.pipeline_step(buffer, 'building', "이미지를 빌드합니다 (linux/amd64)")

            # DB 를 쓰는 앱이면 RDS 인증서를 이미지에 넣는다 - 만들지는 아직 안 골랐어도 넣는다 (묻는 것은 푸시 뒤다)
            async with AsyncSessionLocal() as db:
                has_db_app=await Database_Service.services_database_state(db, d_id) is not None
            ca_instruction=Database_Service.services_database_ca_instruction() if has_db_app and deploy.db_mode != 'none' else None

            if fullstack:
                await Deploy_Pipeline.pipeline_build_front(buffer, workspace, plan, front_tag)

            while True:
                try:
                    await asyncio.to_thread(builder.services_builder_build, d_id, app_path, back_tag if fullstack else image_tag,
                                            detect.support_level, buffer.buffer_add, extra_instruction=ca_instruction)
                    break

                except Proc_Error as e:
                    # 빌더 인프라 오류(인스턴스·자리·시간)는 Dockerfile 문제가 아니다 - LLM 호출·수정 횟수를 쓰지 않고 원래 메시지로 멈춘다
                    if isinstance(e, Builder_Unavailable):
                        raise

                    # Docker 엔진에 못 닿는 오류는 Dockerfile 문제가 아니다 - LLM 호출·수정 횟수를 쓰지 않는다
                    if Build_Service.services_build_docker_unreachable(e.output):
                        buffer.buffer_add("Docker 엔진에 연결할 수 없어 Dockerfile 자가수정을 하지 않습니다 - Docker Desktop 을 켠 뒤 [다시 배포]", 'warn')
                        raise

                    # 레포에 원래 있던 Dockerfile은 사용자 코드다. 고치지 않는다
                    if result.source == 'repo' or fix_count >= fix_limit:
                        raise

                    try:
                        result=await Dockerfile_Service.services_dockerfile_fix(result, e.output, detect)
                    except (LLM_Unavailable, ValueError) as fix_error:
                        buffer.buffer_add(f"자가수정을 할 수 없습니다 :{fix_error}", 'warn')
                        raise e

                    fix_count+=1
                    buffer.buffer_add(f"빌드 실패 -> Dockerfile 자가수정 {fix_count}/{fix_limit} :{result.reason}", 'warn')
                    await asyncio.to_thread(Dockerfile_Service.services_dockerfile_write, app_path, result)
                    await Deploy_Pipeline.pipeline_update(d_id, **Deploy_Pipeline.pipeline_dockerfile_fields(result, fullstack),
                                                          fix_count=fix_count)

            if fullstack:
                await Deploy_Pipeline.pipeline_build_final(buffer, workspace, plan, result, back_tag, front_tag, image_tag)
        else:
            buffer.buffer_add(f"이미 빌드된 이미지를 그대로 씁니다 :{image_tag}")

        # 5. ECR 푸시
        if session is None:
            session=await Deploy_Pipeline.pipeline_get_aws_session(deploy)

        if resume_index <= 4:
            await Deploy_Pipeline.pipeline_step(buffer, 'pushing', "ECR에 이미지를 올립니다")
            repository_name=f"deploy-wizard/{slug}-{d_id}"
            image_uri=await asyncio.to_thread(builder.services_builder_push, d_id, session, image_tag, repository_name,
                                              commit_sha[:7], buffer.buffer_add)
            buffer.buffer_add(image_uri)
            await Deploy_Pipeline.pipeline_update(d_id, image_uri=image_uri, repository_name=repository_name)
            # 올리기가 끝났으니 빌더를 바로 닫는다 - 인스턴스를 DB 준비·배포 시간 내내 켜 두지 않는다 (나중 정리는 이미 닫힌 빌더에 아무 일도 안 한다)
            await Deploy_Pipeline.pipeline_builder_close(d_id)
        else:
            image_uri, repository_name=deploy.image_uri, deploy.repository_name
            buffer.buffer_add(f"이미 올린 이미지를 그대로 씁니다 :{image_uri}")

        # 6. DB 준비 - DB 가 필요한 앱이고 사용자가 '만들지 않기'를 고르지 않았을 때만. 아직 안 골랐으면 묻고 멈춘다
        # 이미 만든 DB 는 건너뛰고 접속 값만 다시 만든다 (이어하기·다시 배포·멈춘 뒤 다시 켜기)
        db_environment, db_secrets, db_network={}, {}, None
        db_info={}
        async with AsyncSessionLocal() as db:
            db_state=await Database_Service.services_database_state(db, d_id)
        has_db=db_state is not None and deploy.db_mode != 'none'

        if has_db:
            buffer.step='provisioning_db'
            # 만들어 둔 DB(available)를 다시 쓸 때만 조용히 - 만들 일이 있으면 배포부터 이어 해도 단계를 알린다 (DB 가 'deploying' 아래서 몰래 만들어지지 않게)
            if resume_index <= 5 or (deploy.db_mode == 'create' and db_state != 'available'):
                await Deploy_Pipeline.pipeline_step(buffer, 'provisioning_db', "DB를 준비합니다")

            try:
                # DB 를 만들 배포(또는 만들지 묻기 전)는 연결된 계정의 스택이 DB 권한 버전(v6)인지 먼저 본다 - 옛 스택이면 물어보지 않고 AWS 에 아무것도 만들기 전에 한국어로 멈춘다 (서버 계정은 통과)
                if deploy.db_mode in ('create', None):
                    async with AsyncSessionLocal() as db:
                        await Aws_Account_Service.services_aws_account_assert_db_template(db, session, deploy.aws_account_id)

                async with AsyncSessionLocal() as db:
                    db_environment, db_secrets, db_network=await Database_Service.services_database_step(db, session, deploy, buffer.buffer_add, info=db_info)
            except Database_Pending:
                # 첫 배포의 환경변수 입력 대기처럼 실패가 아니라 대기다. 이미지는 그대로 둔다
                await Deploy_Pipeline.pipeline_update(d_id, status='needs_input')
                buffer.buffer_add("DB를 만들까요? 이 앱은 PostgreSQL을 쓰는 것으로 보여요. [만들기]를 고르면 데이터베이스(RDS)를 새로 만들어 연결하고 (시간당 요금이 들어요), "
                                  "[만들지 않기]를 고르면 DB 없이 배포해요", 'warn')
                return

        # 7. Express Mode 배포 - 이미 서비스가 있으면 새 이미지로 갈아끼운다
        async with AsyncSessionLocal() as db:
            missing=await Env_Service.services_env_pending_names(db, d_id)
            environment=await Env_Service.services_env_runtime_dict(db, d_id)

        # 합친 이미지의 백엔드 포트는 이미지의 ENV PORT 다 - 다른 값이 들어가면 nginx 가 백엔드에 닿지 못한다
        if fullstack and ("PORT" in environment or "PORT" in missing):
            environment=Stack_Service.services_stack_environment(environment)
            missing=[name for name in missing if name != "PORT"]
            buffer.buffer_add("PORT 환경변수는 컨테이너에 넣지 않아요 (함께 배포는 백엔드 포트가 이미지에 정해져 있어요)", 'warn')

        # DB 가 채우는 변수는 값이 비어 있어도 묻지 않고, 사용자가 같은 이름에 넣은 값은 DB 값이 이긴다 (합치는 규칙은 자동 복구와 같다)
        db_names=set(db_environment) | set(db_secrets)
        missing=[name for name in missing if name not in db_names]
        environment, dropped=Database_Service.services_database_merge_environment(environment, db_environment, db_secrets)
        for name in dropped:
            buffer.buffer_add(f"{name}은 DB 값으로 채웁니다 (입력한 값은 쓰지 않아요)")
        secrets=db_secrets or None

        if missing and not service_arn:
            # 첫 배포는 값이 빌 때 멈추고 묻는다. 실패가 아니라 대기라 이미지는 그대로 둔다
            await Deploy_Pipeline.pipeline_update(d_id, status='needs_input')
            buffer.buffer_add(f"환경변수 입력이 필요합니다 :{', '.join(missing)}", 'warn')
            return

        if missing:
            buffer.buffer_add(f"값이 비어 있는 필수 환경변수가 있습니다 (그대로 배포합니다) :{', '.join(missing)}", 'warn')

        # 밖에 여는 포트·상태 확인 경로 - 함께 배포는 nginx 의 것, 앱 하나는 앱의 것
        port, health_check_path=(STACK_PORT, STACK_HEALTH_PATH) if fullstack else (result.port, result.health_check_path)

        # 앱이 켜지자마자 죽으면 Express 오류 문구로는 원인을 알 수 없다 - 앱 컨테이너 로그 꼬리를 붙인다 (2026-12-06 장애 시험 D2·D4)
        try:
            if service_arn:
                await Deploy_Pipeline.pipeline_step(buffer, 'deploying', "기존 서비스에 새 버전을 배포합니다")
                # 보내기 직전 시각 - 대기가 이 뒤에 생긴 배포만 보게 한다 (직전 배포의 성공으로 바로 끝나지 않게)
                since=datetime.now(timezone.utc)
                # 서비스를 만드는 길에는 남겨 둔 값이 없다 (처음 만드는 서비스) - 갱신 길만 표시한다
                await Deploy_Pipeline.pipeline_snapshot_unreliable(d_id)
                await asyncio.to_thread(Express_Service.services_express_update, session, service_arn, image_uri,
                                        port, health_check_path, environment=environment, secrets=secrets)
                async with AsyncSessionLocal() as db:
                    await Database_Service.services_database_allow_task_sg(db, session, deploy, service_arn, buffer.buffer_add)
            else:
                await Deploy_Pipeline.pipeline_step(buffer, 'deploying', "ECS Express Mode 서비스를 만듭니다")
                service_name=f"dw-{slug}-{d_id}"
                role_arns=await Deploy_Pipeline.pipeline_get_role_arns(deploy.aws_account_id)
                # 새 계정에는 ECS·로드밸런서 서비스 연결 역할이 없다 - 없는 것만 만든다 (실패해도 배포는 계속한다)
                made_roles=await asyncio.to_thread(Express_Service.services_express_ensure_service_linked_roles, session)
                if made_roles:
                    buffer.buffer_add(f"이 계정에 없던 서비스 연결 역할을 만들었습니다: {', '.join(made_roles)}")
                await Deploy_Pipeline.pipeline_service_linked_roles_settle(made_roles, buffer)
                since=datetime.now(timezone.utc)
                created=await asyncio.to_thread(Express_Service.services_express_create, session, service_name, image_uri,
                                                port, health_check_path, environment=environment,
                                                role_arns=role_arns, on_progress=buffer.buffer_add,
                                                cpu=cpu, memory=memory, scaling=scaling, secrets=secrets, network=db_network)
                service_arn=created.service_arn
                # arn은 받자마자 저장한다. 이후에 실패해도 정리할 수 있어야 한다
                await Deploy_Pipeline.pipeline_update(d_id, service_name=created.service_name or service_name,
                                                      service_arn=service_arn)
                # 서비스가 생기면 바로 작업 보안그룹에서 오는 DB 연결을 허용한다 - 대기 중 롤아웃에서도 앱이 DB 에 닿아야 헬스체크를 통과한다
                async with AsyncSessionLocal() as db:
                    await Database_Service.services_database_allow_task_sg(db, session, deploy, service_arn, buffer.buffer_add)

            status=await asyncio.to_thread(Express_Service.services_express_wait, session, service_arn, buffer.buffer_add,
                                          since=since)
        except Express_Error as e:
            if service_arn:
                await Deploy_Pipeline.pipeline_attach_app_log(session, service_arn, buffer, e)
            raise

        buffer.step='running'
        buffer.buffer_add(f"배포 완료 :{status.endpoint}", 'cmd')
        # running_since 가 비어 있을 때(처음 뜸, 멈춘 뒤 다시 켬)만 지금 시각으로 채우고 알림 기록도 비워 새로 센다. 살아 있는 서비스의 재배포는 시간을 이어서 센다
        running_fields={"status": 'running', "endpoint": status.endpoint, "live_snapshot": None}
        if deploy.running_since is None:
            running_fields.update({"running_since": Deploy_Pipeline.pipeline_now(), "plan_notified_at": None})
        await Deploy_Pipeline.pipeline_update(d_id, **running_fields)
        await Deploy_Pipeline.pipeline_release_record(d_id, buffer)
        Deploy_Pipeline.pipeline_notify(d_id, 'deploy_succeeded', buffer)

        # 멈춘 DB 를 복원해 서비스가 running 이 된 뒤에만 이전 멈춤 스냅샷을 정리한다 - 정리가 실패해도 이미 뜬 배포를 실패로 만들지 않는다
        if db_info.get("restored_snapshot_id"):
            try:
                async with AsyncSessionLocal() as db:
                    await Database_Service.services_database_prune_after_running(db, session, deploy, db_info["restored_snapshot_id"], buffer.buffer_add)
            except Exception as e:
                buffer.buffer_add(f"이전 스냅샷 정리를 건너뜁니다 ({type(e).__name__})", 'warn')

        stack_tags=[back_tag, front_tag] if fullstack else []
        await asyncio.to_thread(builder.services_builder_remove_local, d_id, [image_tag, image_uri, *stack_tags])


    # 앱 로그 꼬리 붙이기 - 배포 로그에 남기고, 오류의 output 으로 해설·환경변수 이름 찾기에 넘긴다. 못 읽었으면 아무것도 하지 않는다
    @staticmethod
    async def pipeline_attach_app_log(session, service_arn:str, buffer:Deploy_Log_Buffer, error:Exception) -> None:
        # 로그를 못 읽어도 원래 배포 오류를 가리지 않는다 - 빈 꼬리와 같게 본다
        try:
            tail=await asyncio.to_thread(Express_Service.services_express_app_log_tail, session, service_arn)
        except Exception:
            return

        # 빈 줄은 빼고 센다 - 로그에 남지 않는 줄을 개수에 넣지 않는다
        lines=[mask_text(line) for line in tail if line.strip()]
        if not lines:
            return

        buffer.buffer_add(f"앱 로그 (마지막 {len(lines)}줄)", 'warn')
        for line in lines:
            buffer.buffer_add(line)

        previous=getattr(error, "output", "") or ""
        error.output="\n".join(filter(None, [previous, *lines]))


    # 완료·실패 알림 - 백그라운드로 띄우고 기다리지 않는다. 알림이 어떻게 되든 파이프라인은 그대로 간다
    @staticmethod
    def pipeline_notify(d_id:int, kind:str, buffer:Deploy_Log_Buffer|None=None) -> None:
        try:
            Notification_Service.services_notification_deploy_fire(d_id, kind)
        except Exception as e:
            if buffer is not None:
                buffer.buffer_add(f"알림을 건너뜁니다 ({type(e).__name__})", 'warn')


    # 릴리스 기록 - running 에 닿은 배포만. 기록이 실패해도 이미 떠 있는 배포를 실패로 만들지 않는다
    @staticmethod
    async def pipeline_release_record(d_id:int, buffer:Deploy_Log_Buffer) -> None:
        # deploys/services.py 가 이 파일을 임포트하므로 순환을 피해 함수 안에서 임포트한다
        from features.deploys.services import Deploy_Service

        try:
            async with AsyncSessionLocal() as db:
                await Deploy_Service.services_deploy_release_record(db, d_id)
        except Exception as e:
            reason=e.detail if isinstance(e, HTTPException) else str(e)
            buffer.buffer_add(f"릴리스 기록을 건너뜁니다 ({type(e).__name__}: {mask_text(str(reason))[:200]})", 'warn')


    # 실패 처리 - 멈추고, 원인을 한국어로 설명한다. 리소스는 지우지 않는다
    @staticmethod
    async def pipeline_fail(d_id:int, buffer:Deploy_Log_Buffer, error:Exception) -> None:
        error_step=buffer.step
        error_msg=mask_text(str(error))[:4000]
        buffer.buffer_add(f"실패 :{error_msg}", 'error')

        log_tail=mask_text(getattr(error, "output", "") or "")[-6000:]

        try:
            explain=await Explain_Service.services_explain_error(error_step, error_msg, log_tail)
            explain_json=explain.model_dump_json()
            buffer.buffer_add(f"해설 출처 {explain.source}" + (" (캐시)" if explain.cached else ""))
        except Exception:
            explain_json=None

        # 값이 없어 죽은 변수 이름은 환경변수 목록에 남긴다 - 이름만, 실패하면 건너뛴다 (실패 처리를 막지 않는다)
        try:
            # 화면 빌드 로그의 이름은 백엔드의 환경변수가 아니다
            names=[] if error_msg.startswith(FRONT_BUILD_FAILED) else Env_Service.services_env_names_from_error(f"{error_msg}\n{log_tail}")
            if names:
                async with AsyncSessionLocal() as db:
                    await Env_Service.services_env_save_found(db, d_id, [
                        Env_Found(name=name, required=True, has_default=False, kind='unknown', source='runtime_error', source_hint=None)
                        for name in names])
        except Exception as e:
            buffer.buffer_add(f"환경변수 이름 기록을 건너뜁니다 ({type(e).__name__})", 'warn')

        # 서비스가 없는 실패(떠 있던 적 없음)만 running_since 를 비운다. 서비스가 살아 있으면 시간을 이어서 센다 (실행 중에 service_arn 이 저장됐을 수 있어 다시 읽는다)
        failed_fields={"status": 'failed', "error_step": error_step, "error_msg": error_msg, "explain": explain_json}
        async with AsyncSessionLocal() as db:
            current=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        if current is not None and not current.service_arn:
            failed_fields["running_since"]=None
        await Deploy_Pipeline.pipeline_update(d_id, **failed_fields)
        await Deploy_Pipeline.pipeline_record_issue(d_id, error_step, error_msg, explain_json)
        Deploy_Pipeline.pipeline_notify(d_id, 'deploy_failed', buffer)


    # 문제 이력 남기기 - 다시 배포해도 지난 실패를 모아서 볼 수 있게
    @staticmethod
    async def pipeline_record_issue(d_id:int, step:str, error_msg:str, explain_json:str|None) -> None:
        async with AsyncSessionLocal() as db:
            await Deploy_Crud.crud_deploy_issue_create(db, d_id, step, error_msg, explain_json)
            await db.commit()


    # 서버가 꺼지면서 끊긴 배포 정리 - 시작할 때 한 번
    @staticmethod
    async def pipeline_recover() -> int:
        error_msg="서버가 재시작되어 작업이 중단되었습니다. [다시 배포]로 이어서 할 수 있습니다."

        async with AsyncSessionLocal() as db:
            stuck=await Deploy_Crud.crud_deploy_get_by_status(db, PROGRESS_STATUSES)

            for deploy in stuck:
                step=deploy.status
                update_data={"error_step": step, "error_msg": error_msg, "status": "failed"}
                # 서비스가 살아 있으면 running_since 를 이어서 센다
                if not deploy.service_arn:
                    update_data["running_since"]=None
                await Deploy_Crud.crud_deploy_update(db, deploy.d_id, update_data)
                await Deploy_Crud.crud_deploy_issue_create(db, deploy.d_id, step, error_msg, None)

            await db.commit()
            return len(stuck)
