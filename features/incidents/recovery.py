import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from shared.settings import settings
from shared.masking import mask_text
from shared.keyed_lock import keyed_lock

from features.incidents.crud import Incident_Crud
from features.incidents.models import Incident
from features.incidents.scheme import INCIDENT_ACTIVE_STATUSES
from features.incidents.services import Incident_Service
from features.incidents.recovery_state import (Recovery_State, DETAIL_MAX, RESUME_DETAIL, RESUME_SKIP_DETAIL, BOOKKEEPING_DETAIL, UNRECORDED_DETAIL,
                                               BOOKKEEPING_TRIES, BOOKKEEPING_RETRY_SECONDS)
from features.express.services import Express_Service, Express_Error
from features.envvars.services import Env_Service
from features.databases.services import Database_Service
from features.stacks.services import Stack_Service

# 자동 복구 (D1) - CLAUDE.md Hard rule 3: 자동으로 하는 것은 재시작(같은 이미지로 갱신)과 직전 정상 이미지로 되돌리기 둘뿐이다.
# 삭제·사양 변경·크기 조절은 하지 않는다. 쓰는 AWS API 는 update_express_gateway_service 하나 (docs/aws-notes.md "운영 복구")
# 그 밖에는 읽기만 한다 - 배포 경보 상태(describe_services/describe_alarms)와 이번 배포 완료 대기(describe_express_gateway_service 등)
# deploys / health 서비스는 이 파일을 거꾸로 import 하는 쪽과 순환하므로 쓰는 함수 안에서 불러온다
# 기록 반영 재시도·포기·서버 재개는 recovery_state.py 에 있고, 아래 Recovery_Service 가 같은 이름으로 다시 내보낸다

logger=logging.getLogger(__name__)

# 배포별 잠금 - 같은 배포에 재시작·되돌리기가 겹쳐 돌지 않게 (이벤트 루프마다 따로 두고, 다 쓰면 지운다)
RECOVERY_LOCKS:dict[tuple[int, int], list]={}

VERIFY_INTERVAL_SECONDS=15
DAILY_WINDOW_HOURS=24

NOT_RECOVERED_REASON="자동 복구를 했지만 정상으로 돌아오지 않았습니다"
NO_TARGET_REASON="되돌릴 이전 정상 버전이 없습니다 (정상으로 확인된 적이 있고 이미지가 남아 있는 직전 버전이 필요합니다)"
# Express Mode 배포 경보(오류율)가 켜져 있으면 AWS 가 복구 배포를 취소한다 (2026-12-06 실제 확인, docs/worklog/2026-12-06.md "M9")
ALARM_BLOCKED_DETAIL="Express Mode 배포 경보(오류율)가 꺼지지 않아 복구 배포를 보내지 않았습니다. 사용자 요청이 계속 오류를 받고 있을 수 있습니다. 고친 버전을 배포하거나 AWS 콘솔에서 서비스를 직접 확인하세요"
ALARM_ROLLED_BACK_DETAIL="AWS 가 Express Mode 배포 경보 때문에 이번 복구 배포를 취소했습니다. 서비스는 복구 전 이미지 그대로입니다"
# 경보가 아닌 이유(회로 차단기 - 새 작업이 뜨지 못함 등)로 AWS 가 취소한 경우. 뒤에 AWS 가 준 사유를 붙인다
AWS_ROLLED_BACK_DETAIL="AWS 가 이번 복구 배포를 취소하고 이전 배포로 돌아갔습니다. 서비스는 복구 전 이미지 그대로입니다"


class Recovery_Service:

    # 인시던트를 지금 값으로 읽는다 - open|recovering 이 아니면 None (이미 닫혔거나 없다)
    @staticmethod
    async def services_recovery_get_active(db:AsyncSession, i_id:int) -> Incident | None:
        incident=await Incident_Crud.crud_incident_get_by_i_id(db, i_id)

        if incident is None:
            return None

        await db.refresh(incident)
        return incident if incident.status in INCIDENT_ACTIVE_STATUSES else None


    # 자동 복구를 해도 되는지 - AWS 를 부르기 직전마다 다시 확인한다. 안 되는 이유(한국어)를 돌려주고, 모두 맞으면 None
    @staticmethod
    async def services_recovery_check(db:AsyncSession, incident:Incident) -> str | None:
        from features.deploys.services import Deploy_Service

        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, incident.d_id)
        except HTTPException:
            return "배포를 찾을 수 없어 자동 복구를 하지 않습니다"

        await db.refresh(deploy)

        if deploy.status != 'running':
            return "배포가 실행 중이 아니라 자동 복구를 하지 않습니다"
        if not deploy.auto_recover:
            return "이 배포는 자동 복구가 꺼져 있습니다"
        if not deploy.service_arn:
            return "서비스 정보가 없어 자동 복구를 하지 않습니다"

        attempts=await Incident_Crud.crud_incident_action_count(db, incident.i_id)
        if attempts >= settings.recovery_max_attempts_per_incident:
            return f"이 문제에 대한 자동 복구 시도 한도({settings.recovery_max_attempts_per_incident}회)에 닿았습니다"

        # 되돌리기가 AWS 에 갔는데 배포 기록 반영이 끝나지 않은 배포는, 사용자가 새 버전을 배포하기 전까지 자동 복구를 하지 않는다 (기록이 거짓이라 잘못된 이미지로 재시작할 수 있다)
        latest=await Incident_Crud.crud_incident_action_latest_by_d_id(db, incident.d_id)
        if latest is not None and latest.action == 'rollback' and latest.result == 'failed' and Recovery_State.services_recovery_is_unrecorded(latest.detail):
            current=await Deploy_Service.services_deploy_release_current(db, incident.d_id)
            if current is None or current.created_at is None or current.created_at <= latest.started_at:
                return "지난 되돌리기의 배포 기록 반영이 실패한 상태라 자동 복구를 하지 않습니다. 배포 상태를 확인한 뒤 다시 배포해 주세요"

        # 다른 인시던트의 되돌리기 시도가 끝나지 못하고 running 으로 남아 있어도 (표식을 쓰지 못한 경우) 같은 이유로 막는다
        stuck=await Incident_Crud.crud_incident_action_running_rollback_other(db, incident.d_id, incident.i_id)
        if stuck is not None:
            current=await Deploy_Service.services_deploy_release_current(db, incident.d_id)
            if current is None or current.created_at is None or current.created_at <= stuck.started_at:
                return "지난 되돌리기가 끝나지 않은 채 남아 있어 자동 복구를 하지 않습니다. 배포 상태를 확인한 뒤 다시 배포해 주세요"

        since=Incident_Service.services_incident_now() - timedelta(hours=DAILY_WINDOW_HOURS)
        if await Incident_Crud.crud_incident_action_count_since(db, incident.d_id, since) >= settings.recovery_daily_limit:
            return f"하루 자동 복구 한도({settings.recovery_daily_limit}회)에 닿았습니다"

        return None


    # 자동 복구 시작 - 배포별 잠금 안에서 규칙 표대로 실행한다. 어떤 오류도 needs_action 으로 끝낸다 (recovering 에 멈추지 않는다)
    # updater/waiter/sleeper/checker/alarm_reader 는 시험용 - 각각 AWS 갱신, 갱신 완료 대기, 기다림, 헬스 점검, 배포 경보 상태 읽기를 대신한다
    @staticmethod
    async def services_recovery_start(db:AsyncSession, i_id:int, updater=None, waiter=None, sleeper=None, checker=None, alarm_reader=None) -> None:
        try:
            incident=await Recovery_Service.services_recovery_get_active(db, i_id)
            if incident is None:
                return

            async with keyed_lock(RECOVERY_LOCKS, (id(asyncio.get_running_loop()), incident.d_id)):
                await Recovery_Service.services_recovery_run(db, i_id, updater, waiter, sleeper, checker, alarm_reader)

        except Exception as e:
            logger.warning("자동 복구 실패 i_id=%s : %s", i_id, mask_text(str(e))[:200])
            try:
                await db.rollback()
                detail=mask_text(f"{type(e).__name__}: {e}")[:DETAIL_MAX]
                now=Incident_Service.services_incident_now()
                # 끝내는 기록이 실패한 경우에도 되돌리기가 AWS 에 갔을 수 있다 - 멈춰 있던 되돌리기 시도는 서버 재개 때처럼 모두 표식을 붙인다
                await Incident_Crud.crud_incident_action_fail_running(db, i_id, Recovery_State.services_recovery_mark_unrecorded(detail), now, 'rollback')
                await Incident_Crud.crud_incident_action_fail_running(db, i_id, detail, now)
                await db.commit()
            except Exception:
                await db.rollback()
            await Incident_Service.services_incident_fail_safe(db, i_id, e)


    # 규칙 표 실행 - bad_release 는 되돌리기만, 그 밖에는 재시작 -> (안 되면) 되돌리기. 대상이 없으면 되돌리기는 하지 않는다
    @staticmethod
    async def services_recovery_run(db:AsyncSession, i_id:int, updater, waiter, sleeper, checker, alarm_reader=None) -> None:
        from features.deploys.services import Deploy_Service

        incident=await Recovery_Service.services_recovery_get_active(db, i_id)
        if incident is None:
            return

        reason=NOT_RECOVERED_REASON
        order=['rollback'] if incident.kind == 'bad_release' else ['restart', 'rollback']

        for action in order:
            incident=await Recovery_Service.services_recovery_get_active(db, i_id)
            if incident is None:
                return

            problem=await Recovery_Service.services_recovery_check(db, incident)
            if problem:
                reason=problem
                break

            release=None
            if action == 'rollback':
                release=await Deploy_Service.services_deploy_release_rollback_target(db, incident.d_id)
                if release is None:
                    reason=NO_TARGET_REASON
                    break

            outcome, why=await Recovery_Service.services_recovery_act(db, incident, action, release, updater, waiter, sleeper, checker, alarm_reader)
            if outcome in ('ok', 'closed'):
                return
            if outcome == 'halt':
                reason=why
                break
            # 마지막으로 실패한 동작의 이유를 남긴다 - AWS 가 취소했으면 그 사유, 아니면 "정상으로 돌아오지 않음"
            reason=why or NOT_RECOVERED_REASON

        await Recovery_Service.services_recovery_give_up(db, i_id, reason)


    # 동작 하나 - recovering 으로 바꾸고 시도를 기록한 뒤 경보 대기 -> 갱신 -> 이번 배포 완료 대기 -> 대기 -> 검증. 'ok'|'failed'|'halt'|'closed'(그 사이 인시던트가 닫힘)를 돌려준다
    @staticmethod
    async def services_recovery_act(db:AsyncSession, incident:Incident, action:str, release, updater, waiter, sleeper, checker,
                                    alarm_reader=None) -> tuple[str, str | None]:
        from features.deploys.services import Deploy_Service
        from features.health.services import Health_Service

        i_id, d_id=incident.i_id, incident.d_id
        rel_id, rel_image=(release.d_r_id, release.image_uri) if release else (None, None)

        if not await Incident_Crud.crud_incident_transition(db, i_id, ('open', 'recovering'), 'recovering'):
            await db.commit()
            return 'closed', None

        record=await Incident_Crud.crud_incident_action_create(db, i_id, action, rel_id)
        await db.commit()
        r_a_id=record.r_a_id

        result, detail, halt='failed', None, None
        update_attempted=False
        update_rejected=False
        rolled_back=False

        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id)
            await db.refresh(deploy)

            # 재시작은 지금 이미지 그대로, 되돌리기는 직전 정상 버전의 이미지로 같은 갱신을 한다
            image_uri=rel_image or deploy.image_uri
            if not image_uri or deploy.port is None or not deploy.service_arn:
                raise ValueError("이미지·포트·서비스 정보가 없어 실행할 수 없습니다")

            start_image, service_arn, port, path=deploy.image_uri, deploy.service_arn, deploy.port, deploy.health_check_path or "/"

            # 갱신은 primaryContainer 를 통째로 바꾸므로 DB 가 있는 배포는 DB 환경변수·비밀 참조도 같이 보낸다 (빠지면 앱이 DB 를 잃는다)
            db_environment, db_secrets=await Database_Service.services_database_runtime_values(db, deploy)
            user_environment=await Env_Service.services_env_runtime_dict(db, d_id)
            if deploy.app_mode == 'fullstack':
                user_environment=Stack_Service.services_stack_environment(user_environment)
            environment, _=Database_Service.services_database_merge_environment(user_environment, db_environment, db_secrets)
            update_extra={"secrets": db_secrets} if db_secrets else {}
            session=await Deploy_Service.services_deploy_session(db, deploy)
            await db.commit()

            # AWS 를 부르기 직전의 마지막 확인 - 세션 준비 사이에 멈추거나 자동 복구가 꺼졌을 수 있다
            halt=await Recovery_Service.services_recovery_check_final(db, i_id, d_id)
            await db.commit()

            if halt is None:
                # 경보 대기·갱신·완료 대기 동안 헬스체크를 멈춘다 - 복구 중의 실패로 새 인시던트를 열지 않게. 어떻게 끝나도 다시 켠다
                Health_Service.services_health_pause(d_id)
                try:
                    # 경보는 오류보다 몇 분 늦게 켜진다 - 보낼 때 꺼져 있어도 대기 중에 켜져 AWS 가 취소할 수 있다. 그때만 꺼지길 다시 기다렸다 보낸다
                    for attempt in range(max(settings.recovery_alarm_retries, 0) + 1):
                        rolled_back=False
                        detail=None

                        halt=await Recovery_Service.services_recovery_wait_alarm(session, service_arn, alarm_reader, sleeper)

                        # 경보를 기다리는 사이(최대 RECOVERY_ALARM_WAIT_SECONDS) 배포가 멈췄거나 자동 복구가 꺼졌을 수 있다 - 보내기 직전에 다시 확인
                        if halt is None:
                            halt=await Recovery_Service.services_recovery_check_final(db, i_id, d_id)
                            await db.commit()

                        if halt is not None:
                            break

                        # 갱신 직전 시각 - 대기가 직전 배포(이미 SUCCESSFUL)를 이번 배포로 보지 않게 그 뒤에 생긴 배포만 본다
                        since=datetime.now(timezone.utc)
                        update=updater or Express_Service.services_express_update
                        update_attempted=True
                        # 이번 갱신이 거절됐는지는 이번 시도 기준 - 앞 시도가 취소된 채로 다음 시도가 멈추면 앞 시도의 값(적용 안 됨)을 그대로 둔다
                        update_rejected=False
                        try:
                            await asyncio.to_thread(update, session, service_arn, image_uri, port, path, environment=environment, **update_extra)
                        except Exception as e:
                            # AWS 가 깨끗이 거절했거나 보내기 전에 막힌 경우만 아무것도 적용되지 않은 것으로 본다
                            update_rejected=Recovery_State.services_recovery_update_rejected(e)
                            raise

                        wait=waiter or Express_Service.services_express_wait
                        try:
                            await asyncio.to_thread(wait, session, service_arn, since=since)
                        except Express_Error as e:
                            # ROLLBACK_FAILED 는 서비스가 어느 이미지인지 알 수 없어 예전처럼 다룬다 (되돌리기면 표식을 남긴다)
                            if "ROLLBACK_SUCCESSFUL" not in str(e):
                                raise
                            # AWS 가 이번 배포를 취소했다 - 서비스는 복구 전 이미지 그대로라 기록(deploys.image_uri)이 맞다. 표식을 남기지 않는다
                            rolled_back=True
                            update_rejected=True
                            detail=Recovery_Service.services_recovery_rolled_back_detail(e)

                        # 경보 때문에 취소된 경우만 다시 시도한다 - 다른 사유의 취소는 그대로 알린다
                        if not (rolled_back and detail == ALARM_ROLLED_BACK_DETAIL):
                            break
                finally:
                    Health_Service.services_health_resume(d_id)

                if halt is None and not rolled_back and await Recovery_Service.services_recovery_verify(db, d_id, sleeper, checker):
                    if action == 'rollback':
                        halt=await Recovery_Service.services_recovery_apply_rollback(d_id, rel_id, start_image, sleeper)
                    result='ok' if halt is None else 'failed'
                elif halt is None and not rolled_back:
                    detail="복구 뒤 정상으로 확인되지 않았습니다"

            detail=halt or detail

        except Exception as e:
            await db.rollback()
            detail=mask_text(f"{type(e).__name__}: {e}")[:DETAIL_MAX]

        # 되돌리기 갱신이 AWS 에 갔을 수 있는데 기록에는 반영되지 않았으면 표식을 남긴다 - 기록(deploys.image_uri)은 나쁜 이미지 그대로라 이후 자동 복구를 막아야 한다
        # 갱신 호출이 예외로 끝나도 (시간 초과처럼) AWS 가 받았는지 알 수 없으니 표식을 남긴다. 깨끗이 거절된 경우(services_recovery_update_rejected)만 제외
        if action == 'rollback' and update_attempted and not update_rejected and result != 'ok':
            detail=Recovery_State.services_recovery_mark_unrecorded(detail)

        await Incident_Crud.crud_incident_action_finish(db, r_a_id, result, detail, Incident_Service.services_incident_now())
        await db.commit()

        if halt is not None:
            return 'halt', halt
        # AWS 가 취소한 경우는 그 사유를 넘긴다 - 'halt' 가 아니라 'failed' 라 재시작이 취소돼도 되돌리기는 이어서 한다
        if result != 'ok':
            return 'failed', detail if rolled_back else None

        now=Incident_Service.services_incident_now()
        if not await Incident_Crud.crud_incident_transition(db, i_id, ('recovering',), 'resolved', {"resolved_at": now}):
            await db.commit()
            return 'closed', None

        await db.commit()
        await db.refresh(incident)
        await Incident_Service.services_incident_notify(db, incident, 'incident_recovered')
        return 'ok', None


    # AWS 가 복구 배포를 취소했을 때(ROLLBACK_SUCCESSFUL) 남길 글 - 사유에 경보가 있으면 경보 문구, 아니면 AWS 사유를 붙인 일반 문구
    @staticmethod
    def services_recovery_rolled_back_detail(e:Exception) -> str:
        text=str(e)
        if "alarm" in text.lower():
            return ALARM_ROLLED_BACK_DETAIL

        # Express_Error 는 "배포 실패 (상태) :사유" 형태 - 사유만 떼어 붙인다
        reason=text.split(" :", 1)[1].strip() if " :" in text else text.strip()
        return mask_text(f"{AWS_ROLLED_BACK_DETAIL} (사유: {reason or '사유 없음'})")[:DETAIL_MAX]


    # 배포 경보가 켜져 있으면 꺼지길 기다린다 - 켜진 채 보내면 AWS 가 이번 배포를 취소한다 (2026-12-06 실제 확인)
    # 기다린 시간은 잠든 횟수로 센다. 끝까지 켜져 있으면 멈출 이유를, 꺼졌거나 모르면(템플릿 v4 계정 등) None
    @staticmethod
    async def services_recovery_wait_alarm(session, service_arn:str, alarm_reader=None, sleeper=None) -> str | None:
        read=alarm_reader or Express_Service.services_express_rollback_alarm_state
        sleep=sleeper or asyncio.sleep
        # 간격이 0 이하로 설정돼도 끝나도록 최소 1초로 센다
        poll=max(settings.recovery_alarm_poll_seconds, 1)
        waited=0

        state=await asyncio.to_thread(read, session, service_arn)
        while state == "ALARM" and waited < settings.recovery_alarm_wait_seconds:
            await sleep(poll)
            waited+=poll
            state=await asyncio.to_thread(read, session, service_arn)

        return ALARM_BLOCKED_DETAIL if state == "ALARM" else None


    # AWS 를 부르기 직전 확인 - 배포가 running 이고 자동 복구가 켜져 있고 인시던트가 아직 처리 중인지. 안 되면 이유, 되면 None (시도 횟수는 이미 기록했으니 세지 않는다)
    @staticmethod
    async def services_recovery_check_final(db:AsyncSession, i_id:int, d_id:int) -> str | None:
        from features.deploys.services import Deploy_Service

        if await Recovery_Service.services_recovery_get_active(db, i_id) is None:
            return "인시던트가 이미 닫혀 자동 복구를 하지 않습니다"

        try:
            deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id)
        except HTTPException:
            return "배포를 찾을 수 없어 자동 복구를 하지 않습니다"

        await db.refresh(deploy)

        if deploy.status != 'running' or not deploy.auto_recover or not deploy.service_arn:
            return "복구를 시작하기 직전에 배포 상태나 자동 복구 설정이 바뀌어 자동 복구를 하지 않습니다"

        return None


    # 검증 - 대기 뒤 15초마다 같은 주소를 점검한다. 검증 시간 안에 연속 정상이 기준 횟수에 닿으면 True
    @staticmethod
    async def services_recovery_verify(db:AsyncSession, d_id:int, sleeper=None, checker=None) -> bool:
        from features.deploys.services import Deploy_Service
        from features.health.services import Health_Service

        deploy=await Deploy_Service.services_deploy_get_d_id(db, d_id)
        await db.refresh(deploy)
        url=Health_Service.services_health_safe_url(deploy.endpoint, deploy.health_check_path) if deploy.endpoint else None
        await db.commit()

        sleep=sleeper or asyncio.sleep
        check=checker or Health_Service.services_health_default_checker

        await sleep(settings.recovery_wait_seconds)

        if url is None:
            return False

        semaphore=asyncio.Semaphore(1)
        rounds=settings.recovery_verify_seconds // VERIFY_INTERVAL_SECONDS
        streak=0

        for n in range(rounds + 1):
            ok, _, _, _=await Health_Service.services_health_check_one(url, check, semaphore)
            streak=streak + 1 if ok else 0

            if streak >= settings.recovery_verify_ok_count:
                return True

            if n < rounds:
                await sleep(VERIFY_INTERVAL_SECONDS)

        return False


    # 기록 반영 재시도·포기·서버 재개는 recovery_state.py 의 구현을 그대로 쓴다
    services_recovery_apply_rollback=staticmethod(Recovery_State.services_recovery_apply_rollback)
    services_recovery_give_up=staticmethod(Recovery_State.services_recovery_give_up)
    services_recovery_resume=staticmethod(Recovery_State.services_recovery_resume)
