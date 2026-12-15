import asyncio
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

# 테스트는 실제 DB·LLM·AWS를 건드리지 않는다
TEST_DATA=Path(__file__).resolve().parent / ".data"
TEST_DATA.mkdir(exist_ok=True)

# 프로세스마다 따로 둔 DB 파일 - pytest 를 동시에 두 번 돌려도 서로의 표를 지우지 않는다 (끝나면 지운다)
TEST_DB=TEST_DATA / f"test-{os.getpid()}.db"
# timeout=10 - 앞선 시험이 남긴 백그라운드 작업이 잠깐 쓰기 잠금을 쥐고 있어도 다음 시험의 표 만들기가 "database is locked" 로 바로 죽지 않게 기다린다
os.environ["DB_URL"]=f"sqlite+aiosqlite:///{TEST_DB.as_posix()}?timeout=10"
os.environ["LLM_ENABLED"]="false"
# 실제 .env 의 LLM 키가 시험에 새어 들어가지 않게 비운다 (빈 값은 '키 없음')
os.environ["GEMINI_API_KEY"]=""
os.environ["ANTHROPIC_API_KEY"]=""
# 실제 .env 의 메일 설정이 시험에 새어 들어가 진짜 메일이 나가지 않게 비운다 (시험이 끝난 뒤 늦게 도는 백그라운드 작업은 시험별 monkeypatch 가 풀린 뒤에도 .env 값을 읽을 수 있다)
for name in ("MAIL_HOST", "MAIL_USER", "MAIL_PASSWORD", "MAIL_FROM", "MAIL_TO"):
    os.environ[name]=""
os.environ["WORK_DIR"]=str(TEST_DATA / "work")
os.environ["CACHE_DIR"]=str(TEST_DATA / "cache")
# shared/secrets.py 테스트용 고정 키 - 실제 운영 키가 아니다
os.environ["SECRET_KEY"]="beHhcE1V0jAvZWL3WoF7jmPUJgEMzSGZXGDt7_O_X5w="
# 블라인드 인덱스·액세스 토큰 서명용 테스트 키 - 실제 운영 키가 아니다
os.environ["BLIND_INDEX_KEY"]="test-blind-index-key-not-a-real-key"
os.environ["AUTH_JWT_KEY"]="test-auth-jwt-key-not-a-real-key-0123456789"
# 로그인 - 실제 .env 에서 AUTH_ENABLED=true 로 켜 두어도 시험은 끈 모드에서 시작한다 (로그인을 켠 시험은 각자 settings 를 바꾼다)
os.environ["AUTH_ENABLED"]="false"
# 실제 .env 의 로그인 허용 목록·Google/GitHub 앱 값이 시험에 새어 들어가지 않게 비운다
os.environ["AUTH_ALLOWED_EMAILS"]=""
os.environ["GOOGLE_CLIENT_ID_WEB"]=""
os.environ["GOOGLE_CLIENT_ID_ANDROID"]=""
os.environ["GITHUB_APP_CLIENT_ID"]=""
os.environ["GITHUB_APP_CLIENT_SECRET"]=""
os.environ["GITHUB_APP_OAUTH_REDIRECT_URI"]=""
# 실제 .env 의 퀵 생성 템플릿 주소가 시험에 새어 들어가지 않게 비운다 (필요한 시험이 직접 정한다)
os.environ["AWS_TEMPLATE_URL"]=""

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# deploys.u_id 등의 FK 가 users 를 가리켜, 시험 파일이 main 없이 create_all 해도 users 표를 알게 한다 (환경변수를 정한 뒤 불러온다)
from features.auth import models as auth_models  # noqa: E402,F401
# 알림 시험이 배포 조회에서 deploy_env_vars 를 읽는다 - 단독 실행에서도 표가 만들어지게 (Task 5 이전부터 있던 단독 실행 실패)
from features.envvars import models as envvar_models  # noqa: E402,F401


# 시험이 실제 DB(data/wizard.db)를 건드리지 못하게 - 시작할 때 설정이 시험용 파일을 가리키는지 확인하고 아니면 바로 멈춘다 (2026-11-29 실제 DB가 시험 데이터로 바뀐 일이 있었다. 원인은 못 찾았다)
def pytest_sessionstart(session):
    from shared.settings import settings

    if f"test-{os.getpid()}.db" not in settings.db_url:
        pytest.exit(f"시험이 시험용 DB 를 쓰고 있지 않습니다 (실제 DB 보호를 위해 멈춥니다): {settings.db_url.split('?', 1)[0]}", returncode=3)


# 시험이 끝나면 이 프로세스의 DB 파일을 지운다 - 연결을 닫고 지우며, 못 지우면 남겨 둬도 다음 실행에 영향이 없다
def pytest_sessionfinish(session, exitstatus):
    try:
        from shared.database import async_engine

        asyncio.run(async_engine.dispose())
    except Exception:
        pass

    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            Path(str(TEST_DB) + suffix).unlink()
        except OSError:
            pass


# AWS 계정 번호 연결 시도 제한 - 프로세스 전역 기록이라 앞선 시험의 시도가 다음 시험의 제한에 섞이지 않게 매 시험마다 비운다 (시계도 기본으로 되돌린다)
@pytest.fixture(autouse=True)
def aws_connect_limiter_isolated():
    import time
    from features.accounts.limiter import AWS_CONNECT_LIMITER

    AWS_CONNECT_LIMITER.limiter_reset()
    AWS_CONNECT_LIMITER.clock=time.monotonic
    yield
    AWS_CONNECT_LIMITER.limiter_reset()
    AWS_CONNECT_LIMITER.clock=time.monotonic


# 갤러리 공개 GET 상한 - 프로세스 전역 기록이라 앞선 시험의 요청이 다음 시험에 섞이지 않게 매 시험마다 비운다 (시계도 기본으로 되돌리고, 실제 .env 의 TRUSTED_PROXY_HEADER 는 꺼 둔다)
@pytest.fixture(autouse=True)
def gallery_public_limiter_isolated(monkeypatch):
    import time
    from shared.settings import settings
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    monkeypatch.setattr(settings, "trusted_proxy_header", "")
    GALLERY_PUBLIC_LIMITER.limiter_reset()
    GALLERY_PUBLIC_LIMITER.clock=time.monotonic
    yield
    GALLERY_PUBLIC_LIMITER.limiter_reset()
    GALLERY_PUBLIC_LIMITER.clock=time.monotonic


# 알림 - 실제 .env 의 메일·푸시 설정이 시험에 새어 들어가 진짜 발송이 일어나지 않게 매 시험마다 비워 둔다
@pytest.fixture(autouse=True)
def notification_settings_isolated(monkeypatch):
    from shared.settings import settings

    for name in ("mail_host", "mail_to", "mail_user", "mail_password", "mail_from"):
        monkeypatch.setattr(settings, name, None)

    monkeypatch.setattr(settings, "expo_push_url", "http://expo.invalid/push/send")
    monkeypatch.setattr(settings, "app_link_base", "deploywizard://")


# 가격 - 앞선 시험의 갱신 실패 기록·잠금이 남지 않게 하고, 실제 .env 의 ECS_CPU/ECS_MEMORY 가 기본 사양 시험에 새어 들어가지 않게 매 시험마다 비워 둔다
@pytest.fixture(autouse=True)
def pricing_state_isolated(monkeypatch):
    from shared.settings import settings
    from features.pricing import services as pricing_services

    pricing_services.REFRESH_FAILED_AT.clear()
    pricing_services.REFRESH_LOCKS.clear()
    monkeypatch.setattr(settings, "ecs_cpu", None)
    monkeypatch.setattr(settings, "ecs_memory", None)


# 시험이 끝나면 그 시험이 띄운 백그라운드 작업이 남지 않게 한다 - 인시던트·알림 작업은 끝나기를 기다리고, 배포 파이프라인 작업은 취소한 뒤 기다린다
# (다음 시험의 표 만들기와 겹쳐 "database is locked" 가 나는 것을 막는다.) 다른 이벤트 루프(모듈 단위 루프)의 작업은 여기서 건드리지 않는다
@pytest_asyncio.fixture(autouse=True)
async def background_tasks_finished():
    yield

    from features.deploys.pipeline import Deploy_Pipeline
    from features.incidents.services import INCIDENT_TASKS
    from features.notifications.services import NOTIFICATION_TASKS

    loop=asyncio.get_running_loop()

    for task in [task for task in list(Deploy_Pipeline.tasks.values()) if task.get_loop() is loop and not task.done()]:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    for tasks in (INCIDENT_TASKS, NOTIFICATION_TASKS):
        own=[task for task in list(tasks) if task.get_loop() is loop]
        if own:
            _, pending=await asyncio.wait(own, timeout=15)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
