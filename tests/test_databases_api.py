import asyncio
import json
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import event, text

from auth_helpers import make_user, auth_header

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.databases import models as database_models  # noqa: F401
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need
from features.databases.services import Database_Service
from features.deploys import services as deploys_module
from features.deploys.crud import Deploy_Crud
from features.deploys.models import Deploy
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys.services import Deploy_Service
from features.envvars.scheme import Env_Found
from features.incidents.recovery import Recovery_Service
from features.incidents.models import Incident

from recovery_helpers import notified, aws_session, Fakes  # noqa: F401 - 시험 도구(fixture)
from test_pipeline_database import stub_boundaries
from test_watch_bad_commit import run_poll

# DB 선택·삭제 방식·DB 멈춤 다시 시도 API, 응답에 비밀이 없는지 (가짜 파이프라인·가짜 AWS 경계, 실제 호출 없음)

UNRELIABLE_CANCEL_MSG="DB 선택을 취소했지만 실행 중인 서비스의 이미지를 기록과 맞추지 못했어요. [다시 배포]로 다시 맞추세요"
SECRET_ARN="arn:aws:secretsmanager:ap-northeast-2:111122223333:secret:dw-db-secret-1-AbCdEf"
PASSWORD="Sup3r-Secret-Pw-9"
URL_NEED=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
DB_FOUND=[Env_Found(name="DATABASE_URL", required=True, has_default=False, kind="database", source="code", source_hint="app.py:1")]
READ_KEYS={"d_id", "engine", "state", "endpoint", "port", "delete_policy", "snapshot_id", "env_names"}


# 값을 바로 돌려주는 코루틴 (pipeline_resume_from 가짜)
async def _async_value(value):
    return value


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    started=[]

    def fake_start(d_id, start_step=None):
        started.append((d_id, start_step))
        return True

    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(fake_start))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.started=started
        yield c
        # 시험이 기다리지 않은 백그라운드 DB 작업이 다음 시험으로 새지 않게 끝낸다
        await drain()


# 백그라운드 DB 작업(멈춤·삭제)이 모두 끝날 때까지 기다린다 - 작업이 목록에서 빠지는 콜백까지
async def drain():
    while deploys_module.DB_JOBS:
        await asyncio.gather(*list(deploys_module.DB_JOBS.values()), return_exceptions=True)
        await asyncio.sleep(0)


# 배포 하나를 만들고(파이프라인은 가짜) 열을 채운다
async def make(client, **fields) -> int:
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    client.started.clear()
    if fields:
        async with AsyncSessionLocal() as db:
            await Deploy_Crud.crud_deploy_update(db, d_id, fields)
            await db.commit()
    return d_id


# DB 줄 - 기본은 감지만 된 상태
async def make_row(d_id:int, **fields):
    data={"d_id": d_id, "engine": "postgres", "env_style": "url", "env_names": json.dumps(URL_NEED.env_names), "need_json": URL_NEED.model_dump_json(),
          "identifier": f"dw-db-{d_id}", "state": "detected", "delete_policy": "snapshot"}
    data.update(fields)
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_create(db, data)
        await db.commit()


async def get_row(d_id:int):
    async with AsyncSessionLocal() as db:
        return await Database_Crud.crud_database_get_by_d_id(db, d_id)


async def get_deploy(d_id:int):
    async with AsyncSessionLocal() as db:
        return await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)


async def get_logs(d_id:int) -> list:
    async with AsyncSessionLocal() as db:
        return await Deploy_Crud.crud_deploy_log_get_after(db, d_id, 0)


# ---------- 만들 때 받는 DB 옵션 ----------

@pytest.mark.asyncio
async def test_create_deploy_accepts_db_options(client):
    response=await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", "db_mode": "create", "db_delete_policy": "drop"})

    assert response.status_code == 201, response.text
    body=response.json()
    assert body["db_mode"] == "create" and body["db_delete_policy"] == "drop"
    deploy=await get_deploy(body["d_id"])
    assert deploy.db_mode == "create" and deploy.db_delete_policy == "drop"

    # 고르지 않으면 비어 있다 (아직 안 물음)
    plain=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()
    assert plain["db_mode"] is None and plain["db_delete_policy"] is None and plain["database"] is None

    for bad in ({"db_mode": "maybe"}, {"db_delete_policy": "burn"}, {"db_mode": "cancel"}):
        assert (await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", **bad})).status_code == 422


# 만들 때 고른 삭제 방식이 나중에 감지로 생기는 DB 줄에 복사된다 (고르지 않았으면 snapshot)
@pytest.mark.asyncio
async def test_prepare_copies_chosen_delete_policy_to_row(client):
    chosen=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", "db_delete_policy": "keep"})).json()["d_id"]
    plain=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    async with AsyncSessionLocal() as db:
        await Database_Service.services_database_prepare(db, chosen, DB_FOUND, ["psycopg"])
        await Database_Service.services_database_prepare(db, plain, DB_FOUND, ["psycopg"])

    assert (await get_row(chosen)).delete_policy == "keep"
    assert (await get_row(plain)).delete_policy == "snapshot"

    # 이미 있는 줄은 다시 감지해도 정책을 바꾸지 않는다
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_update(db, chosen, {"delete_policy": "drop"})
        await db.commit()
    async with AsyncSessionLocal() as db:
        await Database_Service.services_database_prepare(db, chosen, DB_FOUND, ["psycopg"])
    assert (await get_row(chosen)).delete_policy == "drop"


# ---------- POST /api/deploys/{d_id}/database ----------

@pytest.mark.asyncio
async def test_database_answer_requires_needs_input(client):
    running=await make(client, status="running")
    await make_row(running)
    no_row=await make(client, status="needs_input")
    created=await make(client, status="needs_input")
    await make_row(created, state="available")
    unknown=await make(client, status="needs_input")

    for d_id in (running, no_row, created):
        response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "create"})
        assert response.status_code == 409, (d_id, response.text)
        assert "DB" in response.json()["detail"]
    assert (await client.post(f"/api/deploys/{unknown}/database", json={"mode": "create"})).status_code == 409
    assert (await client.post("/api/deploys/9999/database", json={"mode": "create"})).status_code == 404

    # 아무것도 시작하지 않았고 상태도 그대로
    assert client.started == []
    assert (await get_deploy(running)).status == "running" and (await get_deploy(running)).db_mode is None
    assert (await get_deploy(created)).status == "needs_input"

    # 본문이 틀리면 422
    waiting=await make(client, status="needs_input")
    await make_row(waiting)
    for bad in ({"mode": "destroy"}, {"mode": "create", "delete_policy": "burn"}, {}):
        assert (await client.post(f"/api/deploys/{waiting}/database", json=bad)).status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["create", "none"])
async def test_database_answer_create_or_none_resumes_at_provisioning_db(client, mode):
    d_id=await make(client, status="needs_input")
    await make_row(d_id)

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": mode, "delete_policy": "keep"})

    assert response.status_code == 200, response.text
    body=response.json()
    assert body["deploy"]["status"] == "queued" and body["deploy"]["db_mode"] == mode
    assert body["message"]
    assert client.started == [(d_id, "provisioning_db")]
    deploy=await get_deploy(d_id)
    assert deploy.db_mode == mode and deploy.status == "queued" and deploy.db_delete_policy == "keep"
    assert (await get_row(d_id)).delete_policy == "keep"


@pytest.mark.asyncio
async def test_database_answer_keeps_policy_when_not_sent(client):
    d_id=await make(client, status="needs_input")
    await make_row(d_id, delete_policy="drop")

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "create"})).status_code == 200
    assert (await get_row(d_id)).delete_policy == "drop"


# 이전 작업이 아직 정리 중이라 시작하지 못하면 입력 대기로 되돌린다
@pytest.mark.asyncio
async def test_database_answer_restores_state_when_pipeline_busy(client, monkeypatch):
    d_id=await make(client, status="needs_input")
    await make_row(d_id)
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: False))

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "create"})

    assert response.status_code == 409 and "잠시 후" in response.json()["detail"]
    deploy=await get_deploy(d_id)
    assert deploy.status == "needs_input" and deploy.db_mode is None


# 이전에 고른 값(db_mode·정책)이 있었으면 되돌릴 때 그 값으로 돌아간다 (None 으로 지우지 않는다)
@pytest.mark.asyncio
async def test_database_answer_busy_restores_previous_choice(client, monkeypatch):
    d_id=await make(client, status="needs_input", db_mode="create", db_delete_policy="keep")
    await make_row(d_id)
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: False))

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "none", "delete_policy": "drop"})

    assert response.status_code == 409
    deploy=await get_deploy(d_id)
    assert deploy.status == "needs_input" and deploy.db_mode == "create" and deploy.db_delete_policy == "keep"


# 취소는 failed 가 아니라 stopped - 안내 한 줄을 로그에 남기고 DB 는 만들지 않는다
@pytest.mark.asyncio
async def test_database_answer_cancel_stops_deploy_without_failing(client):
    d_id=await make(client, status="needs_input", image_uri="img", repository_name="repo")
    await make_row(d_id)

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel", "delete_policy": "drop"})

    assert response.status_code == 200, response.text
    body=response.json()
    assert body["deploy"]["status"] == "stopped" and body["deploy"]["error_msg"] is None and body["deploy"]["error_step"] is None
    assert "다시 켜기" in body["message"] and "DB와 서비스 요금은 나가지 않아요 (이미지 저장 비용만 남아요)" in body["message"]
    assert client.started == []
    deploy=await get_deploy(d_id)
    assert deploy.status == "stopped" and deploy.db_mode is None
    # 취소는 정책을 바꾸지 않는다
    assert (await get_row(d_id)).delete_policy == "snapshot" and (await get_row(d_id)).state == "detected"
    logs=await get_logs(d_id)
    assert any(l.level == "info" and l.message == "DB 선택을 취소해 배포를 멈췄어요" for l in logs)


# 다시 배포하다 DB 를 묻는 중이면 옛 서비스가 아직 떠 있다 - 취소해도 멈추지 않는다. 서비스가 쓰는 값을 남겨 둔 것이 없으면 기록을 맞출 수 없어 failed(deploying) 로 두고 서비스는 그대로 둔다
@pytest.mark.asyncio
async def test_database_answer_cancel_with_live_service_without_snapshot_fails_record_and_warns(client):
    arn="arn:aws:ecs:ap-northeast-2:1:service/x"
    d_id=await make(client, status="needs_input", service_arn=arn, endpoint="https://x.example", image_uri="img", repository_name="repo")
    await make_row(d_id)

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})

    assert response.status_code == 200, response.text
    body=response.json()
    assert body["deploy"]["status"] == "failed" and body["deploy"]["error_step"] == "deploying" and body["deploy"]["service_arn"] == arn and body["deploy"]["endpoint"] == "https://x.example"
    assert "기존 서비스" in body["message"] and "계속" in body["message"] and "요금이 나가는 것은 없어요" not in body["message"]
    assert client.started == []
    deploy=await get_deploy(d_id)
    assert deploy.status == "failed" and deploy.error_step == "deploying" and deploy.service_arn == arn and deploy.db_mode is None and deploy.error_msg == UNRELIABLE_CANCEL_MSG
    assert (await get_row(d_id)).state == "detected"
    logs=await get_logs(d_id)
    assert any(l.level == "info" and l.message == "DB 선택을 취소해 기존 서비스를 그대로 두었어요" for l in logs)
    # 서비스가 쓰는 값을 남겨 둔 것이 없으면 기록을 되돌릴 수 없다 - 기록 그대로 두고 failed 로 알린다
    assert any(l.level == "warn" and "기록을 되돌리지 못했어요" in l.message for l in logs)
    assert deploy.image_uri == "img"


# 취소 뒤 [다시 켜기]는 DB 를 다시 묻는다 (배포 단계로 건너뛰어 DB 없이 뜨지 않는다)
@pytest.mark.asyncio
async def test_start_after_cancel_asks_about_database_again(client, monkeypatch):
    async def ok(db, deploy):
        return None

    monkeypatch.setattr(Deploy_Service, "services_deploy_check_aws_ready", staticmethod(ok))
    d_id=await make(client, status="needs_input", image_uri="img", repository_name="repo")
    await make_row(d_id)
    await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})

    response=await client.post(f"/api/deploys/{d_id}/start")

    assert response.status_code == 200, response.text
    assert client.started == [(d_id, "provisioning_db")]


@pytest.mark.asyncio
async def test_database_answer_ownership(client, monkeypatch):
    async with AsyncSessionLocal() as db:
        a=await make_user(db, "a@example.com")
        b=await make_user(db, "b@example.com")
        db.add(Deploy(repo_url="https://github.com/o/r", status="needs_input", u_id=a))
        await db.commit()
    d_id=(await client.get("/api/deploys")).json()[0]["d_id"]
    await make_row(d_id, u_id=a)
    monkeypatch.setattr(settings, "auth_enabled", True)

    # 남의 배포는 404 (존재를 숨긴다), 로그인 없이는 401. 아무것도 시작·변경하지 않는다
    for path, body in ((f"/api/deploys/{d_id}/database", {"mode": "create"}), (f"/api/deploys/{d_id}/database/stop", None)):
        assert (await client.post(path, json=body, headers=auth_header(b))).status_code == 404
        assert (await client.post(path, json=body)).status_code == 401
    assert client.started == []
    assert (await get_deploy(d_id)).status == "needs_input" and (await get_deploy(d_id)).db_mode is None

    # 내 배포는 된다 (켬 모드에서 서버 계정 배포는 허락이 있어야 한다)
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET server_aws_allowed=1 WHERE u_id=:u"), {"u": a})
        await db.commit()
    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "none"}, headers=auth_header(a))).status_code == 200
    assert client.started == [(d_id, "provisioning_db")]


# ---------- 삭제 방식 ----------

# 삭제가 부르는 DB 처리와 AWS 세션을 가짜로 바꾸고 받은 정책을 모은다
def wire_delete(monkeypatch) -> list:
    seen=[]

    async def fake_session(db, deploy, cleanup=False):
        return object()

    async def fake_delete(db, session, deploy, policy=None, buffer_add=None):
        seen.append(policy)
        return {"policy": policy or "snapshot", "deleted": ["dw-db-1"], "kept": [], "snapshot_id": None if policy == "drop" else "dw-final-1-x"}

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(fake_session))
    monkeypatch.setattr(deploys_module.Database_Service, "services_database_delete_for_deploy", staticmethod(fake_delete))
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["snapshot", "keep"])
async def test_delete_passes_db_policy_and_returns_database(client, monkeypatch, policy):
    seen=wire_delete(monkeypatch)
    d_id=await make(client, status="stopped")
    await make_row(d_id, state="snapshotted")

    response=await client.delete(f"/api/deploys/{d_id}?db_policy={policy}")

    # DB 처리는 백그라운드 - 응답은 deleting, 끝나면 deleted
    assert response.status_code == 200, response.text
    body=response.json()
    assert body["database"] == {"state": "deleting", "policy": policy} and body["status"] == "deleting" and body["message"]
    await drain()
    assert seen == [policy]
    assert (await get_deploy(d_id)).status == "deleted"


@pytest.mark.asyncio
async def test_delete_without_policy_uses_recorded_policy(client, monkeypatch):
    seen=wire_delete(monkeypatch)
    d_id=await make(client, status="stopped")
    await make_row(d_id, state="snapshotted", delete_policy="keep")

    response=await client.delete(f"/api/deploys/{d_id}")
    assert response.status_code == 200 and response.json()["database"]["policy"] == "keep"
    await drain()
    assert seen == [None]


@pytest.mark.asyncio
async def test_delete_rejects_invalid_policy_in_korean(client, monkeypatch):
    seen=wire_delete(monkeypatch)
    d_id=await make(client, status="stopped")
    await make_row(d_id, state="snapshotted")

    response=await client.delete(f"/api/deploys/{d_id}?db_policy=burn")

    assert response.status_code == 400
    assert "DB 삭제 방식" in response.json()["detail"]
    assert seen == [] and (await get_deploy(d_id)).status == "stopped"


# drop 은 요청이 한 번 더 확인했다고 밝혀야 한다 (confirm_drop=true) - 아니면 아무것도 지우지 않는다
@pytest.mark.asyncio
async def test_delete_requires_second_confirm_for_drop(client, monkeypatch):
    seen=wire_delete(monkeypatch)
    d_id=await make(client, status="stopped")
    await make_row(d_id, state="snapshotted")

    for query in ("db_policy=drop", "db_policy=drop&confirm_drop=false"):
        response=await client.delete(f"/api/deploys/{d_id}?{query}")
        assert response.status_code == 400, response.text
        assert "영구 삭제" in response.json()["detail"] and "confirm_drop" in response.json()["detail"]
    assert seen == [] and (await get_deploy(d_id)).status == "stopped"

    # 기록된 정책이 drop 이면 정책을 안 보내도 같다
    await update_row(d_id, {"delete_policy": "drop"})
    assert (await client.delete(f"/api/deploys/{d_id}")).status_code == 400
    assert seen == []

    response=await client.delete(f"/api/deploys/{d_id}?db_policy=drop&confirm_drop=true")
    assert response.status_code == 200, response.text
    assert response.json()["database"] == {"state": "deleting", "policy": "drop"}
    await drain()
    assert seen == ["drop"]
    assert (await get_deploy(d_id)).status == "deleted"


# 안쪽 호출도 confirm_drop 을 안 주면 drop 을 막는다 (기본값은 닫힘)
@pytest.mark.asyncio
async def test_delete_service_confirm_drop_defaults_closed(client, monkeypatch):
    from fastapi import HTTPException

    seen=wire_delete(monkeypatch)
    d_id=await make(client, status="stopped")
    await make_row(d_id, state="snapshotted", delete_policy="drop")

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as exc_info:
            await Deploy_Service.services_deploy_delete(db, d_id)
        assert exc_info.value.status_code == 400
        result=await Deploy_Service.services_deploy_delete(db, d_id, confirm_drop=True)
    await drain()
    # 정책을 안 줬으니 기록된 값(drop)이 쓰인다 - 서비스는 정책을 따로 넘기지 않는다(None)
    assert seen == [None] and result["database"]["policy"] == "drop"


# 지울 DB 가 없으면 drop 이어도 확인이 필요 없다
@pytest.mark.asyncio
async def test_delete_drop_without_live_database_needs_no_confirm(client, monkeypatch):
    wire_delete(monkeypatch)
    no_row=await make(client, status="stopped")
    detected=await make(client, status="stopped")
    await make_row(detected)

    assert (await client.delete(f"/api/deploys/{no_row}?db_policy=drop")).status_code == 200
    assert (await client.delete(f"/api/deploys/{detected}?db_policy=drop")).status_code == 200


async def update_row(d_id:int, data:dict):
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_update(db, d_id, data)
        await db.commit()


# ---------- POST /api/deploys/{d_id}/database/stop ----------

@pytest.mark.asyncio
async def test_database_stop_retry_endpoint(client, monkeypatch):
    seen=[]

    async def fake_session(db, deploy, cleanup=False):
        return object()

    async def fake_stop(db, session, deploy, buffer_add=None):
        seen.append(deploy.d_id)
        return "dw-stop-1-snap"

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(fake_session))
    monkeypatch.setattr(deploys_module.Database_Service, "services_database_stop_for_deploy", staticmethod(fake_stop))
    d_id=await make(client, status="stopped", db_mode="create")
    await make_row(d_id, state="available")

    response=await client.post(f"/api/deploys/{d_id}/database/stop")

    # 스냅샷·삭제는 백그라운드 - 응답은 바로 오고, 작업이 끝나면 멈춤 함수가 불렸다
    assert response.status_code == 200, response.text
    assert response.json()["snapshot_id"] is None and "시작했어요" in response.json()["message"]
    await drain()
    assert seen == [d_id]


@pytest.mark.asyncio
async def test_database_stop_retry_conflicts(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("AWS 를 부르면 안 된다")

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(boom))
    running=await make(client, status="running")
    await make_row(running, state="available")
    no_row=await make(client, status="stopped")
    done=await make(client, status="stopped")
    await make_row(done, state="snapshotted")

    for d_id in (running, no_row, done):
        response=await client.post(f"/api/deploys/{d_id}/database/stop")
        assert response.status_code == 409, (d_id, response.text)
    assert (await client.post("/api/deploys/9999/database/stop")).status_code == 404


# ---------- 응답의 database 필드 ----------

@pytest.mark.asyncio
async def test_deploy_read_hides_secret_arn_password(client):
    d_id=await make(client, status="running", endpoint="https://x.example")
    await make_row(d_id, state="available", endpoint="dw-db-1.abc.ap-northeast-2.rds.amazonaws.com", port=5432, snapshot_id="dw-stop-1-s",
                   secret_arn=SECRET_ARN, security_group_id="sg-0abc", subnet_group_name="dw-sng-1",
                   need_json=json.dumps({"engine": "postgres", "password": PASSWORD, "url": f"postgres://appuser:{PASSWORD}@h/appdb"}))
    other=await make(client, status="stopped")

    detail=await client.get(f"/api/deploys/{d_id}")
    listed=await client.get("/api/deploys")
    plain=await client.get(f"/api/deploys/{other}")

    for response in (detail, listed):
        assert response.status_code == 200
        text=response.text
        for secret in (SECRET_ARN, PASSWORD, "postgres://", "need_json", "secret_arn", "security_group_id", "sg-0abc", "subnet_group"):
            assert secret not in text, secret
    database=detail.json()["database"]
    assert set(database) == READ_KEYS
    assert database["engine"] == "postgres" and database["state"] == "available" and database["delete_policy"] == "snapshot"
    assert database["endpoint"] == "dw-db-1.abc.ap-northeast-2.rds.amazonaws.com" and database["port"] == 5432
    assert database["env_names"] == ["DATABASE_URL"]
    by_id={row["d_id"]: row for row in listed.json()}
    assert by_id[d_id]["database"] == database and by_id[other]["database"] is None
    assert plain.json()["database"] is None


# 목록은 DB 줄을 한 번에 읽는다 (배포마다 쿼리를 하나씩 보내지 않는다)
@pytest.mark.asyncio
async def test_deploy_list_reads_databases_with_one_query(client):
    for _ in range(4):
        d_id=await make(client, status="running")
        await make_row(d_id, state="available")

    statements=[]

    def spy(conn, cursor, statement, parameters, context, executemany):
        if "deploy_databases" in statement:
            statements.append(statement)

    event.listen(async_engine.sync_engine, "before_cursor_execute", spy)
    try:
        response=await client.get("/api/deploys")
    finally:
        event.remove(async_engine.sync_engine, "before_cursor_execute", spy)

    assert response.status_code == 200 and len(response.json()) == 4
    assert all(row["database"]["state"] == "available" for row in response.json())
    assert len(statements) == 1, statements


# 멈춘 응답은 방금 바뀐 DB 상태를 보인다 (낡은 available 이 아니라 멈추는 중)
@pytest.mark.asyncio
async def test_stop_response_shows_fresh_database_state(client, monkeypatch):
    async def fake_session(db, deploy, cleanup=False):
        return object()

    async def fake_express_delete(session, service_arn):
        return None

    # 응답을 읽을 때까지 가짜 스냅샷을 붙잡아 둔다 - 바쁜 PC 에서 백그라운드 작업이 응답보다 먼저 끝나 시험이 흔들리던 것을 막는다
    release=asyncio.Event()

    async def fake_stop(db, session, deploy, buffer_add=None):
        await release.wait()
        await Database_Crud.crud_database_update(db, deploy.d_id, {"state": "snapshotted", "snapshot_id": "dw-stop-1-s"})
        await db.commit()
        return "dw-stop-1-s"

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(fake_session))
    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete", staticmethod(fake_express_delete))
    monkeypatch.setattr(deploys_module.Database_Service, "services_database_stop_for_deploy", staticmethod(fake_stop))
    d_id=await make(client, status="running", service_arn="arn:svc", db_mode="create")
    await make_row(d_id, state="available")

    body=(await client.post(f"/api/deploys/{d_id}/stop")).json()

    # 응답은 DB 를 기다리지 않는다 - 멈추는 중(snapshotting)으로 보이고, 끝나면 snapshotted
    assert body["status"] == "stopped" and body["database"]["state"] == "snapshotting"
    release.set()
    await drain()
    assert (await get_row(d_id)).state == "snapshotted"
    assert (await client.get(f"/api/deploys/{d_id}")).json()["database"]["state"] == "snapshotted"


# ---------- 분석 결과의 database 줄 ----------

# 레포 하나를 tmp_path 에 만든다
def make_repo(tmp_path, files:dict[str, str]):
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    return tmp_path


@pytest.mark.asyncio
async def test_advice_database_line_for_postgres_app(tmp_path):
    from features.advice.services import Advice_Service

    make_repo(tmp_path, {"requirements.txt": "flask\npsycopg2-binary\n", "app.py": 'import os\nURL=os.environ["DATABASE_URL"]\n'})

    advice=await Advice_Service.services_advice_inspect(tmp_path, "abc1234")

    assert advice.database is not None
    assert "PostgreSQL" in advice.database and "db.t4g.micro" in advice.database
    assert "요금은 확인 화면에서 보여드려요" in advice.database and "스냅샷" in advice.database
    # 숫자 금액은 아직 넣지 않는다 (가격 기능이 붙기 전)
    assert "$" not in advice.database


@pytest.mark.asyncio
async def test_advice_database_line_explains_unsupported_and_absent(tmp_path):
    from features.advice.services import Advice_Service

    mysql=tmp_path / "mysql"
    mysql.mkdir()
    make_repo(mysql, {"requirements.txt": "flask\npymysql\n", "app.py": 'import os\nURL=os.environ["DATABASE_URL"]\n'})
    plain=tmp_path / "plain"
    plain.mkdir()
    make_repo(plain, {"requirements.txt": "flask\n", "app.py": "print(1)\n"})

    unsupported=await Advice_Service.services_advice_inspect(mysql, "abc1234")
    absent=await Advice_Service.services_advice_inspect(plain, "abc1234")

    assert "MySQL" in unsupported.database and "만들 수 없어요" in unsupported.database
    assert absent.database is None


@pytest.mark.asyncio
async def test_advice_needs_database_agrees_with_database_line(tmp_path):
    from features.advice.services import Advice_Service

    pg=tmp_path / "pg"
    pg.mkdir()
    app='import os\nURL=os.environ["DATABASE_URL"]\n'
    make_repo(pg, {"requirements.txt": "flask\npsycopg2-binary\n", "app.py": app})
    mysql=tmp_path / "mysql"
    mysql.mkdir()
    make_repo(mysql, {"requirements.txt": "flask\npymysql\n", "app.py": app})

    supported=await Advice_Service.services_advice_inspect(pg, "abc1234")
    unsupported=await Advice_Service.services_advice_inspect(mysql, "abc1234")

    need=next(n for n in supported.needs if n.kind == "database")
    assert need.supported is True and need.message == "마법사가 PostgreSQL을 만들어 줍니다"
    need=next(n for n in unsupported.needs if n.kind == "database")
    assert need.supported is False and "MySQL" in need.message and "만들 수 있어요" in need.message


# ---------- 다시 배포하다 DB 를 묻는 중 취소 - 서비스가 쓰는 값으로 기록을 되돌린다 ----------

ARN="arn:aws:ecs:ap-northeast-2:1:service/x"
OLD_IMAGE="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:ooooooo"
OLD={"commit_sha": "b" * 40, "image_uri": OLD_IMAGE, "repository_name": "deploy-wizard/r-1", "port": 3000, "health_check_path": "/old",
     "dockerfile": "FROM old\n", "dockerfile_source": "repo", "language": "node", "support_level": "experimental", "app_dir": "web", "fix_count": 1}


# 서비스가 떠 있는 배포를 다시 배포해 DB 질문에서 멈춘 상태까지 파이프라인을 실제로 돌린다 (가짜 경계) - 돌리기 전 열 값을 돌려준다
async def redeploy_until_db_question(client, monkeypatch, **fields) -> int:
    stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])
    d_id=await make(client, status="queued", service_arn=ARN, service_name="dw-r-1", endpoint="https://x.example", **{**OLD, **fields})
    await Deploy_Pipeline.pipeline_run(d_id)
    return d_id


@pytest.mark.asyncio
async def test_cancel_with_live_service_restores_what_the_service_runs(client, monkeypatch):
    d_id=await redeploy_until_db_question(client, monkeypatch)

    # 시나리오 확인 - 질문에서 멈췄고 기록은 새 빌드 값으로 덮였다 (서비스는 아직 옛 이미지)
    paused=await get_deploy(d_id)
    assert paused.status == "needs_input" and paused.commit_sha == "a" * 40 and paused.image_uri != OLD_IMAGE and paused.port == 8000
    assert paused.live_snapshot and (await get_row(d_id)).state == "detected"

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})

    assert response.status_code == 200, response.text
    body=response.json()["deploy"]
    assert body["status"] == "running" and body["service_arn"] == ARN
    deploy=await get_deploy(d_id)
    for name, value in OLD.items():
        assert getattr(deploy, name) == value, name
    assert deploy.live_snapshot is None and deploy.status == "running" and deploy.error_step is None and deploy.endpoint == "https://x.example"


# 취소한 뒤 자동 복구의 재시작은 서비스가 쓰는 옛 이미지·포트·헬스 경로 그대로 보낸다 (검증 안 된 새 이미지를 올리지 않는다)
@pytest.mark.asyncio
async def test_recovery_restart_after_cancel_uses_the_old_image(client, monkeypatch, notified, aws_session):
    d_id=await redeploy_until_db_question(client, monkeypatch)
    stub_boundaries  # 파이프라인 가짜는 이미 끼워져 있다
    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200

    async with AsyncSessionLocal() as db:
        incident=Incident(d_id=d_id, kind="unhealthy", status="open", summary="문제")
        db.add(incident)
        await db.commit()
        i_id=incident.i_id
    fakes=Fakes(healthy_images=(OLD_IMAGE,))

    async with AsyncSessionLocal() as db:
        await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert fakes.updates and all(update[2] == OLD_IMAGE and update[3] == 3000 and update[4] == "/old" for update in fakes.updates)


# 서비스를 남긴 실패였으면 취소가 running 으로 바꾸지 않고 실패 그대로 되돌린다
@pytest.mark.asyncio
async def test_cancel_returns_failed_deploy_with_service_to_failed(client, monkeypatch):
    # 커밋을 모르는 실패 - 처음(클론)부터 도는 실행이라 남겨 둔 값을 믿을 수 있다
    d_id=await redeploy_until_db_question(client, monkeypatch, commit_sha=None, error_step="analyzing", error_msg="이전 실패 메시지")

    paused=await get_deploy(d_id)
    assert paused.status == "needs_input" and paused.error_step is None

    response=await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})

    assert response.status_code == 200, response.text
    deploy=await get_deploy(d_id)
    assert deploy.status == "failed" and deploy.error_step == "analyzing" and deploy.error_msg == "이전 실패 메시지"
    assert deploy.service_arn == ARN and deploy.image_uri == OLD_IMAGE and deploy.commit_sha is None


# DB 질문 뒤 이어서 도는 실행이 snapshot 을 새 값으로 덮지 않는다 (같은 서비스면 처음 값 그대로)
@pytest.mark.asyncio
async def test_resumed_run_keeps_first_snapshot_and_success_clears_it(client, monkeypatch):
    import json as jsonlib

    d_id=await redeploy_until_db_question(client, monkeypatch)
    first=jsonlib.loads((await get_deploy(d_id)).live_snapshot)
    assert first["image_uri"] == OLD_IMAGE and first["commit_sha"] == "b" * 40 and first["status_before"] == "running"

    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"db_mode": "none", "status": "queued"})
        await db.commit()
    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    deploy=await get_deploy(d_id)
    assert deploy.status == "running" and deploy.live_snapshot is None


# 서비스를 내리면(멈춤) 낡은 snapshot 을 남기지 않는다
@pytest.mark.asyncio
async def test_stop_clears_live_snapshot(client, monkeypatch):
    async def fake_session(db, deploy, cleanup=False):
        return object()

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(fake_session))
    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete", staticmethod(lambda session, arn: None))
    d_id=await make(client, status="running", service_arn=ARN, live_snapshot='{"service_arn": "' + ARN + '", "status_before": "running"}')

    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code == 200
    assert (await get_deploy(d_id)).live_snapshot is None


# 정리 중이라 못 시작해 되돌릴 때 DB 줄의 삭제 방식도 이전 값으로 돌아간다
@pytest.mark.asyncio
async def test_database_answer_busy_restores_row_policy(client, monkeypatch):
    d_id=await make(client, status="needs_input", db_delete_policy="keep")
    await make_row(d_id, delete_policy="keep")
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: False))

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "create", "delete_policy": "drop"})).status_code == 409

    assert (await get_row(d_id)).delete_policy == "keep"
    assert (await get_deploy(d_id)).db_delete_policy == "keep"


# 취소한 커밋을 감시가 다시 배포하지 않는다 - 같은 원격 HEAD 는 건너뛰고(표시만), 더 새 커밋이 오면 다시 배포한다
@pytest.mark.asyncio
async def test_poll_after_cancel_skips_cancelled_commit_but_takes_newer(client, monkeypatch):
    d_id=await redeploy_until_db_question(client, monkeypatch)
    cancelled=(await get_deploy(d_id)).commit_sha
    assert cancelled == "a" * 40

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200
    deploy=await get_deploy(d_id)
    assert deploy.commit_sha == "b" * 40 and deploy.bad_commit_sha == cancelled
    assert any(l.level == "info" and l.message == "취소한 커밋(aaaaaaa)은 새 커밋이 올라오기 전까지 자동 재배포하지 않아요" for l in await get_logs(d_id))

    redeployed, marked=await run_poll(monkeypatch, d_id, cancelled)
    assert redeployed == [] and marked == [(d_id, cancelled)]

    redeployed, marked=await run_poll(monkeypatch, d_id, "e" * 40)
    assert redeployed == [d_id] and marked == []
    assert (await get_deploy(d_id)).bad_commit_sha is None


# 서비스 없이 멈춘 취소는 나쁜 커밋을 남기지 않는다
@pytest.mark.asyncio
async def test_cancel_without_service_sets_no_bad_commit(client):
    d_id=await make(client, status="needs_input", commit_sha="a" * 40)
    await make_row(d_id)

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200
    assert (await get_deploy(d_id)).bad_commit_sha is None


# 남겨 둔 값 없이 이어서 도는 실행(옛 방식으로 시작한 것)은 믿을 수 없는 값으로 표시하고, 취소는 기록을 되돌리지 않는다
@pytest.mark.asyncio
async def test_resumed_run_without_snapshot_is_unreliable_and_cancel_does_not_restore(client, monkeypatch):
    import json as jsonlib

    d_id=await redeploy_until_db_question(client, monkeypatch, error_step="analyzing", error_msg="이전 실패")
    paused=await get_deploy(d_id)
    assert jsonlib.loads(paused.live_snapshot)["reliable"] is False

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200

    deploy=await get_deploy(d_id)
    # 기록(이미 덮인 값)은 그대로 두되, 서비스가 쓰는 이미지와 맞지 않으니 running 이 아니라 failed(deploying) 로 두어 자동 복구·폴링이 건드리지 않게 한다. 서비스는 그대로
    assert deploy.status == "failed" and deploy.error_step == "deploying" and deploy.error_msg == UNRELIABLE_CANCEL_MSG
    assert deploy.service_arn == ARN and deploy.commit_sha == paused.commit_sha and deploy.bad_commit_sha is None and deploy.live_snapshot is None
    assert deploy.image_uri == paused.image_uri
    assert any(l.level == "warn" and "기록을 되돌리지 못했어요" in l.message for l in await get_logs(d_id))


# ECS 에 새 이미지를 보낸 뒤 실패한 실행은 남겨 둔 값을 믿을 수 없게 표시한다 - 이어서 도는 실행이 DB 를 묻고 취소해도 기록을 되돌리지 않는다
@pytest.mark.asyncio
async def test_snapshot_unreliable_after_update_call_and_cancel_keeps_record(client, monkeypatch):
    import json as jsonlib
    from features.deploys import pipeline as pipeline_module

    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])

    def failing_update(*args, **kwargs):
        raise pipeline_module.Express_Error("롤아웃 실패")

    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(failing_update))
    d_id=await make(client, status="queued", service_arn=ARN, service_name="dw-r-1", endpoint="https://x.example", db_mode="none", **OLD)

    await Deploy_Pipeline.pipeline_run(d_id)

    failed=await get_deploy(d_id)
    assert failed.status == "failed" and failed.error_step == "deploying"
    snapshot=jsonlib.loads(failed.live_snapshot)
    assert snapshot["image_uri"] == OLD_IMAGE and snapshot["reliable"] is False

    # 사용자가 [다시 배포] - 이번에는 DB 를 다시 묻는다. 이어서 도는 실행은 남겨 둔 값을 덮어쓰지 않는다
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued", "db_mode": None})
        await db.commit()
    await Deploy_Pipeline.pipeline_run(d_id)
    assert (await get_deploy(d_id)).status == "needs_input"
    assert jsonlib.loads((await get_deploy(d_id)).live_snapshot)["image_uri"] == OLD_IMAGE

    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200
    deploy=await get_deploy(d_id)
    assert deploy.status == "failed" and deploy.error_step == "deploying" and deploy.error_msg == UNRELIABLE_CANCEL_MSG
    assert deploy.image_uri != OLD_IMAGE and deploy.bad_commit_sha is None
    assert any(l.level == "warn" and "기록을 되돌리지 못했어요" in l.message for l in await get_logs(d_id))


# 되돌리지 못한 취소가 남긴 failed 배포는 자동 복구도 폴링도 건드리지 않는다 - 서비스가 쓰는 적 없는 새 이미지를 기록이 가리키기 때문 (재시작 = 같은 이미지 규칙)
@pytest.mark.asyncio
async def test_unreliable_cancel_failed_deploy_is_skipped_by_recovery_and_poller(client, monkeypatch, notified, aws_session):
    d_id=await redeploy_until_db_question(client, monkeypatch, error_step="analyzing", error_msg="이전 실패")
    assert (await client.post(f"/api/deploys/{d_id}/database", json={"mode": "cancel"})).status_code == 200
    assert (await get_deploy(d_id)).status == "failed"

    async with AsyncSessionLocal() as db:
        assert d_id not in [deploy.d_id for deploy in await Deploy_Crud.crud_deploy_get_pollable(db)]
        incident=Incident(d_id=d_id, kind="unhealthy", status="open", summary="문제")
        db.add(incident)
        await db.commit()
        i_id=incident.i_id
    fakes=Fakes(healthy_images=(OLD_IMAGE,))

    async with AsyncSessionLocal() as db:
        await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert fakes.updates == []


# 믿을 수 없다고 표시된 값은 나중에 처음(클론)부터 도는 실행이 새로 쓰지 않는다 - 취소가 그 값으로 되돌리지 않는 것 그대로다
@pytest.mark.asyncio
async def test_unreliable_snapshot_is_not_overwritten_by_run_from_cloning(client, monkeypatch):
    import json as jsonlib

    d_id=await redeploy_until_db_question(client, monkeypatch, error_step="analyzing", error_msg="이전 실패")
    unreliable=(await get_deploy(d_id)).live_snapshot
    assert jsonlib.loads(unreliable)["reliable"] is False

    # 처음부터 도는 실행 - 클론부터. 기록이 새 빌드 값으로 이미 덮였지만 같은 서비스의 남겨 둔 값은 그대로여야 한다
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued", "db_mode": None, "image_uri": None, "error_step": None})
        await db.commit()
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_resume_from", staticmethod(lambda d_id, deploy: _async_value("cloning")))
    await Deploy_Pipeline.pipeline_run(d_id)

    after=await get_deploy(d_id)
    assert after.status == "needs_input" and after.live_snapshot == unreliable
    assert jsonlib.loads(after.live_snapshot)["reliable"] is False
