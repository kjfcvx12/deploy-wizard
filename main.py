import asyncio
import contextlib
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from pathlib import Path

from shared.settings import settings
from shared.masking import mask_text
from shared.database import async_engine, AsyncSessionLocal, bootstrap_schema
from shared.migrate import migrate_check_startup
from shared.access_log import access_log_install
from shared.aws_session import get_aws_session

# 모델을 import 해야 create_all 이 테이블을 안다
from features.deploys import models as deploy_models
from features.accounts import models as account_models
from features.envvars import models as envvar_models
from features.health import models as health_models
from features.incidents import models as incident_models
from features.notifications import models as notification_models
from features.auth import models as auth_models
from features.databases import models as database_models
from features.gallery import models as gallery_models

from features.advice import router as advice
from features.explains import router as explains
from features.auth import router as auth
from features.deploys import router as deploys
from features.envvars import router as envvars
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys.services import Deploy_Service
from features.accounts import router as accounts
from features.watches import router as watches
from features.incidents import router as incidents
from features.notifications import router as notifications
from features.gallery import router as gallery
from features.pricing import router as pricing
from features.notifications.services import Notification_Service
from features.incidents.services import Incident_Service
from features.incidents.recovery import Recovery_Service
from features.watches.services import Watch_Service
from features.health.services import Health_Service
from features.usage_reports.services import Usage_Report_Service
from features.auth.services import Auth_Service
from features.gallery.services import Gallery_Service
from features.builds.remote import Remote_Builder


DIST_DIR=Path(__file__).parent / "dist"

# 화면 진입 파일(index.html 등)에 붙이는 캐시 머리글 - 저장은 해도 쓰기 전에 매번 확인 (변경 없으면 304)
SPA_NO_CACHE={"Cache-Control": "no-cache"}

logger=logging.getLogger(__name__)

# 접근 로그에 GitHub 콜백의 쿼리(code·state)가 남지 않게 한다
access_log_install()


# 죽은 배포의 갤러리 목록을 한 번 청소한다 - 실패해도 서버 시작은 막지 않는다
async def main_gallery_sweep() -> None:
    try:
        async with AsyncSessionLocal() as db:
            await Gallery_Service.services_gallery_sweep(db)
    except Exception as e:
        logger.warning("갤러리 청소 실패 : %s", mask_text(str(e))[:200])


# 서버가 켜질 때 남아 있는 빌드 인스턴스를 끈다 - 작업은 메모리에만 있어서 이때 살아 있는 빌더는 모두 주인 없는 것이다. BUILDER=remote 일 때만, 실패해도 서버 시작은 막지 않는다
async def main_builder_sweep() -> None:
    if not Remote_Builder.builder_is_remote():
        return

    try:
        lines=await asyncio.to_thread(lambda: Remote_Builder.services_builder_sweep(get_aws_session(), True))
        errors=[line for line in lines if Remote_Builder.builder_sweep_is_error(line)]
        found=len(lines)-len(errors)
        for line in errors:
            logger.warning("남은 빌드 인스턴스 정리 : %s", line)
        if found and not errors:
            logger.info("서버 시작 때 남아 있던 빌드 인스턴스 %d대를 껐어요", found)
    except Exception as e:
        logger.warning("빌드 인스턴스 정리 실패 : %s", mask_text(str(e))[:200])


@asynccontextmanager
async def lifespan(app:FastAPI):
    # 로그인을 켰는데 키가 빠졌으면 여기서 멈춘다 (로그인 계획 Task 4)
    Auth_Service.services_auth_startup_check()

    # 암호화 전 값이 남은 옛 DB 는 표·열을 더하기 전에 먼저 거른다 - 거절한 DB 의 모양을 바꾸지 않게 (없는 표·열은 건너뛴다)
    async with async_engine.connect() as conn:
        await conn.run_sync(migrate_check_startup)

    # 표를 만들고, 이미 있는 표에는 새 열이 안 생기므로 모자란 열만 더한다
    await bootstrap_schema()

    # 암호화 전 값(이전 전 옛 DB)이 남아 있으면 여기서 멈춘다 - 평문과 암호문이 섞여 저장되지 않게 (로그인 계획 Task 8)
    async with async_engine.connect() as conn:
        await conn.run_sync(migrate_check_startup)

    # 서버가 꺼지면서 끊긴 배포를 실패로 돌려놓는다
    await Deploy_Pipeline.pipeline_recover()

    # 켜진 채 남은 빌드 인스턴스를 끈다 (원격 빌더일 때만) - 실패해도 서버 시작은 막지 않는다
    await main_builder_sweep()

    # 기록 기능 이전부터 떠 있던 배포의 가동 구간을 채운다 (월 사용량 요약) - 실패해도 서버 시작은 막지 않는다
    try:
        async with AsyncSessionLocal() as db:
            await Deploy_Service.services_deploy_run_periods_backfill(db)
    except Exception as e:
        logger.warning("가동 구간 채우기 실패 : %s", mask_text(str(e))[:200])

    # 서버가 꺼지면서 끊긴 자동 복구·인시던트 처리를 정리한다 (D1) - 실패해도 서버 시작은 막지 않는다
    try:
        async with AsyncSessionLocal() as db:
            await Recovery_Service.services_recovery_resume(db)
    except Exception as e:
        logger.warning("인시던트 정리 실패 : %s", mask_text(str(e))[:200])

    # 삭제됐거나 없는 배포의 갤러리 목록을 치운다 - 실패해도 서버 시작은 막지 않는다
    await main_gallery_sweep()

    # 코드 변경 감지 폴링 - 계속 도는 백그라운드 태스크 (M6)
    poll_task=asyncio.create_task(Watch_Service.services_watch_poll_loop())

    # 헬스 감시 루프 - HEALTH_MONITOR_ENABLED 가 꺼져 있으면 None (D1)
    health_task=Health_Service.services_health_monitor_start()

    # 월 사용량 요약 루프 - USAGE_REPORT_ENABLED 가 꺼져 있으면 None
    report_task=Usage_Report_Service.services_usage_report_loop_start()

    yield

    # 모두 먼저 취소한 뒤 하나씩 기다린다 - 한쪽 종료가 꼬여도 다른 쪽이 남지 않게
    background_tasks=[task for task in (poll_task, health_task, report_task) if task is not None]
    for task in background_tasks:
        task.cancel()
    for task in background_tasks:
        with contextlib.suppress(asyncio.CancelledError):
            await task

    # 인시던트 처리 중이던 태스크도 취소하고 기다린다
    await Incident_Service.services_incident_tasks_cancel()
    await Notification_Service.services_notification_tasks_cancel()

    await async_engine.dispose()

app=FastAPI(title="AWS 자동 배포 마법사", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def root():
    return {"message": "ok"}

app.include_router(auth.router)
app.include_router(advice.router)
app.include_router(explains.router)
app.include_router(deploys.router)
app.include_router(envvars.router)
app.include_router(accounts.router)
app.include_router(watches.router)
app.include_router(incidents.router)
app.include_router(notifications.router)
app.include_router(pricing.router)
app.include_router(gallery.router)
app.add_exception_handler(RequestValidationError, notifications.router_notification_validation_error)


# 빌드된 프론트가 있으면 같이 서빙한다 (npm run build -> dist/)
if DIST_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path:str):
        file=(DIST_DIR / path).resolve()
        # dist 밖의 파일은 절대 내주지 않는다
        # 화면 파일은 매번 서버에 새로 확인하게 한다 - 새 버전을 올린 뒤에도 브라우저가 옛 index.html 을 붙들면, 지워진 옛 /assets 를 찾다가 빈 화면이 된다
        if path and file.is_relative_to(DIST_DIR.resolve()) and file.is_file():
            return FileResponse(file, headers=SPA_NO_CACHE)
        return FileResponse(DIST_DIR / "index.html", headers=SPA_NO_CACHE)



#uvicorn main:app --port=8081 --reload
