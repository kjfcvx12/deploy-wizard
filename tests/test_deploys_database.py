import asyncio
import json
import threading
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from fastapi import HTTPException

from botocore.exceptions import ReadTimeoutError, ClientError, EndpointConnectionError

from databases_helpers import Life_Aws, Fake_Time, client_error, calls_of
from test_pipeline_database import stub_boundaries, set_built, get_logs, get_status, IMAGE_URI, SECRET_ARN, URL_NEED

from shared.database import Base, async_engine, AsyncSessionLocal

from features.databases import models as database_models  # noqa: F401
from features.databases import services as db_module
from features.databases.crud import Database_Crud
from features.databases.services import Database_Service
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys import pipeline as pipeline_module
from features.deploys import services as deploys_module
from features.deploys.services import Deploy_Service
from features.deploys.crud import Deploy_Crud
from features.express.scheme import Express_Status

# 멈춤·다시 켜기·삭제·작업 종료가 DB 를 다루는 길 (가짜 AWS·가짜 파이프라인 경계, 실제 호출 없음)

SVC_ARN="arn:aws:ecs:ap-northeast-2:1:service/x"


@pytest.fixture(autouse=True)
def fake_time(monkeypatch):
    fake=Fake_Time()
    monkeypatch.setattr(db_module, "time", fake)
    return fake


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    started=[]
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: started.append((d_id, start_step)) or True))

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


# DB 멈춤 다시 시도를 부르고 작업이 끝나길 기다린다 - (부른 결과, 배포 로그)
async def stop_db(d_id:int):
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)
    await drain()
    return result, await get_logs(d_id)


# 배포 삭제를 부르고 백그라운드 DB 작업이 끝나길 기다린다 - 부른 결과
async def delete_and_wait(d_id:int, **kwargs):
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, **kwargs)
    await drain()
    return result


# 배포 하나 만들고 열을 채운다
async def make(client, **fields) -> int:
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    if fields:
        async with AsyncSessionLocal() as db:
            await Deploy_Crud.crud_deploy_update(db, d_id, fields)
            await db.commit()
    return d_id


# DB 줄 - 기본은 떠 있는 DB
async def make_db(d_id:int, **fields):
    data={"d_id": d_id, "engine": "postgres", "env_style": "url", "env_names": json.dumps(URL_NEED.env_names), "need_json": URL_NEED.model_dump_json(),
          "identifier": f"dw-db-{d_id}", "state": "available", "endpoint": "old.rds", "port": 5432, "security_group_id": "sg-old",
          "subnet_group_name": f"dw-db-sng-{d_id}", "secret_arn": SECRET_ARN, "delete_policy": "snapshot"}
    data.update(fields)
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_create(db, data)
        await db.commit()


async def get_row(d_id:int):
    async with AsyncSessionLocal() as db:
        return await Database_Crud.crud_database_get_by_d_id(db, d_id)


# 가짜 AWS 를 연결하고, Express 삭제를 같은 호출 기록에 남긴다
def wire(monkeypatch, aws:Life_Aws) -> list:
    async def build_session(db, aws_account_id, cleanup=False):
        return aws

    def express_delete(session, service_arn):
        aws.calls.append(("ecs", "delete_express_gateway_service", {"serviceArn": service_arn}))

    def repo_delete(session, repository_name):
        aws.calls.append(("ecr", "delete_repository", {"repositoryName": repository_name}))

    monkeypatch.setattr(deploys_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(build_session))
    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete", staticmethod(express_delete))
    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete_repository", staticmethod(repo_delete))
    return aws.calls


def names_of(aws:Life_Aws) -> list[str]:
    return [m for _, m, _ in aws.calls]


RUNNING=dict(status="running", service_arn=SVC_ARN, endpoint="https://x.example", repository_name="deploy-wizard/r-1", image_uri=IMAGE_URI,
             commit_sha="a" * 40, language="python", support_level="official", app_dir=".", dockerfile="FROM python:3.12\n",
             dockerfile_source="template_rule", port=8000, health_check_path="/", db_mode="create")


# ---------- 멈춤 ----------

@pytest.mark.asyncio
async def test_stop_snapshots_db_after_service_is_down(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    body=(await client.post(f"/api/deploys/{d_id}/stop")).json()

    # 응답은 DB 를 기다리지 않는다 - 서비스는 내렸고 DB 는 멈추는 중
    assert body["status"] == "stopped" and body["service_arn"] is None and body["database"]["state"] == "snapshotting"
    await drain()
    order=names_of(aws)
    assert order.index("delete_express_gateway_service") < order.index("create_db_snapshot") < order.index("delete_db_instance")
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id and row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    assert row.endpoint == "old.rds"
    assert row.snapshot_id in aws.snapshots


@pytest.mark.asyncio
async def test_stop_db_error_still_stops_service_and_logs_warn(client, monkeypatch):
    aws=Life_Aws(snapshot_final="failed")
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    # ECS 서비스는 이미 지웠으니 멈춤은 성공으로 끝낸다. DB 는 그대로라는 경고를 남긴다
    assert response.status_code == 200 and response.json()["status"] == "stopped"
    assert "delete_express_gateway_service" in names_of(aws) and "delete_db_instance" not in names_of(aws)
    row=await get_row(d_id)
    assert row.state == "available" and row.snapshot_id is None
    logs=await get_logs(d_id)
    warns=[l for l in logs if l.level == "warn" and l.message.startswith("DB를 멈추지 못했어요")]
    assert warns and "요금이 계속 나옵니다" in warns[0].message


@pytest.mark.asyncio
async def test_stop_database_retry_on_stopped_deploy(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    result, logs=await stop_db(d_id)

    # 요청은 바로 끝나고(작업 시작 안내), 스냅샷 이름은 작업이 남기는 로그·기록에 있다
    assert "시작했어요" in result["message"] and result["snapshot_id"] is None
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    assert any(l.level == "info" and "DB를 멈췄어요" in l.message and row.snapshot_id in l.message for l in logs)

    # 이미 멈춘 DB 를 또 멈출 수는 없다
    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as e:
            await Deploy_Service.services_deploy_stop_database(db, d_id)
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_stop_database_retry_needs_stopped_deploy(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as e:
            await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert e.value.status_code == 409 and aws.calls == []


@pytest.mark.asyncio
async def test_stop_start_delete_without_database_unchanged(client, monkeypatch):
    aws=Life_Aws()
    calls=wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "db_mode": None})

    body=(await client.post(f"/api/deploys/{d_id}/stop")).json()
    assert body["status"] == "stopped" and calls == [("ecs", "delete_express_gateway_service", {"serviceArn": SVC_ARN})]

    body=(await client.post(f"/api/deploys/{d_id}/start")).json()
    assert body["status"] == "queued" and client.started[-1] == (d_id, "deploying")

    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "stopped"})
        await db.commit()
    response=await client.delete(f"/api/deploys/{d_id}")
    assert response.status_code == 200 and "database" not in response.json()
    assert [m for _, m, _ in calls] == ["delete_express_gateway_service", "delete_repository"]

    async with AsyncSessionLocal() as db:
        preview=await Deploy_Service.services_deploy_session_end(db, dry_run=True)
    assert preview["databases"] == []


# ---------- 다시 켜기 ----------

@pytest.mark.asyncio
async def test_start_uses_provisioning_db_start_step_when_db_snapshotted(client, monkeypatch):
    wire(monkeypatch, Life_Aws())
    d_id=await make(client, **{**RUNNING, "status": "stopped", "service_arn": None, "endpoint": None})
    await make_db(d_id, state="snapshotted", snapshot_id=f"dw-stop-{d_id}-20261207000000")

    body=(await client.post(f"/api/deploys/{d_id}/start")).json()

    assert body["status"] == "queued" and client.started[-1] == (d_id, "provisioning_db")


@pytest.mark.asyncio
async def test_start_without_image_follows_resume_rules_even_with_snapshotted_db(client, monkeypatch):
    wire(monkeypatch, Life_Aws())
    d_id=await make(client, **{**RUNNING, "status": "stopped", "service_arn": None, "endpoint": None, "image_uri": None, "repository_name": None})
    await make_db(d_id, state="snapshotted", snapshot_id=f"dw-stop-{d_id}-20261207000000")

    await client.post(f"/api/deploys/{d_id}/start")

    assert client.started[-1] == (d_id, None)


@pytest.mark.asyncio
async def test_stop_then_start_restores_then_prunes_old_snapshots(client, monkeypatch):
    aws=Life_Aws()
    aws.restore_host="new.rds"
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)
    old_id=f"dw-stop-{d_id}-20200101000000"
    aws.add_snapshot(old_id)

    assert (await client.post(f"/api/deploys/{d_id}/stop")).json()["status"] == "stopped"
    await drain()
    new_id=(await get_row(d_id)).snapshot_id
    assert {old_id, new_id} <= set(aws.snapshots)

    assert (await client.post(f"/api/deploys/{d_id}/start")).status_code == 200
    assert client.started[-1] == (d_id, "provisioning_db")

    seen={}
    calls=stub_boundaries(monkeypatch, session=aws)
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))

    def wait_spy(*a, **kw):
        # 서비스가 running 이 되기 전에는 이전 스냅샷이 그대로 있어야 한다
        seen["snapshots"]=set(aws.snapshots)
        return Express_Status(service_arn="arn:svc", endpoint="https://x.example")

    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait", staticmethod(wait_spy))
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "queued"})
        await db.commit()

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    assert (await get_status(client, d_id))["status"] == "running"
    assert seen["snapshots"] == {old_id, new_id}
    assert set(aws.snapshots) == {new_id}
    row=await get_row(d_id)
    assert row.state == "available" and row.endpoint == "new.rds" and row.security_group_id == "sg-new"
    # 복원한 DB 의 접속 값이 서비스에 간다 (비밀 참조만)
    assert calls["create"][0]["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    assert calls_of(aws, "restore_db_instance_from_db_snapshot")[0]["DBSnapshotIdentifier"] == new_id
    logs=await get_logs(d_id)
    assert any("이전 멈춤 스냅샷 1개를 정리했습니다" in l.message for l in logs)


@pytest.mark.asyncio
async def test_start_restore_failure_prunes_nothing_and_keeps_snapshot(client, monkeypatch):
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": client_error("InvalidDBSnapshotState", "bad")})
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "status": "queued", "service_arn": None, "endpoint": None})
    old_id, new_id=f"dw-stop-{d_id}-20200101000000", f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(old_id, new_id)
    await make_db(d_id, state="snapshotted", snapshot_id=new_id)
    stub_boundaries(monkeypatch, session=aws)

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    body=await get_status(client, d_id)
    assert body["status"] == "failed" and body["error_step"] == "provisioning_db"
    assert "DB 준비 중 AWS 오류" in body["error_msg"]
    assert not [m for m in names_of(aws) if m.startswith("delete_")]
    assert set(aws.snapshots) == {old_id, new_id}
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == new_id


@pytest.mark.asyncio
async def test_restore_for_deploy_requires_snapshotted_state(client):
    d_id=await make(client, db_mode="create")
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        with pytest.raises(db_module.Database_Error):
            await Database_Service.services_database_restore_for_deploy(db, Life_Aws(), deploy, lambda m, level='info': None)


# ---------- 스냅샷 정리 ----------

@pytest.mark.asyncio
@pytest.mark.parametrize("empty", ["", None])
async def test_prune_refuses_empty_snapshot_id(client, empty):
    aws=Life_Aws()
    d_id=await make(client, db_mode="create")
    await make_db(d_id)
    aws.add_snapshot(f"dw-stop-{d_id}-20200101000000")
    messages=[]

    async with AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        count=await Database_Service.services_database_prune_after_running(db, aws, deploy, empty, lambda m, level='info': messages.append((level, m)))

    # 빈 id 로 정리하면 멈춤 스냅샷이 전부 지워진다 - 아무것도 하지 않고 경고만 남긴다
    assert count == 0 and aws.calls == [] and len(aws.snapshots) == 1
    assert messages and messages[0][0] == "warn"


@pytest.mark.asyncio
async def test_prune_failure_only_warns(client):
    aws=Life_Aws(fail={"describe_db_snapshots": client_error("ThrottlingException")})
    d_id=await make(client, db_mode="create")
    await make_db(d_id)
    messages=[]

    async with AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        count=await Database_Service.services_database_prune_after_running(db, aws, deploy, "dw-stop-1-x", lambda m, level='info': messages.append((level, m)))

    assert count == 0 and messages


# ---------- 작업 종료 ----------

@pytest.mark.asyncio
async def test_session_end_stops_database_after_service(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert report["failed"] == [] and len(report["databases"]) == 1 and report["databases"][0].startswith(f"#{d_id} ")
    order=names_of(aws)
    assert order.index("delete_express_gateway_service") < order.index("create_db_snapshot") < order.index("delete_db_instance")
    assert (await get_row(d_id)).state == "snapshotted"
    assert (await get_status(client, d_id))["status"] == "stopped"
    # 작업 종료는 비밀을 지우지 않는다 (복원한 DB 가 같은 비밀번호를 쓴다)
    assert calls_of(aws, "delete_secret") == []


@pytest.mark.asyncio
async def test_session_end_dry_run_reports_database_without_calling_aws(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, dry_run=True)

    assert len(report["databases"]) == 1 and aws.calls == []
    assert (await get_row(d_id)).state == "available"


@pytest.mark.asyncio
async def test_session_end_handles_stopped_deploy_with_live_db(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    # 서비스도 이미지도 없는 멈춘 배포 - 예전에는 건너뛰어 DB 요금이 계속 났다
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        preview=await Deploy_Service.services_deploy_session_end(db, dry_run=True)
    assert len(preview["databases"]) == 1 and aws.calls == []

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, keep_images=True)

    assert len(report["databases"]) == 1 and report["failed"] == [] and report["stopped"] == []
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_session_end_db_failure_is_reported_and_service_stop_is_kept(client, monkeypatch):
    aws=Life_Aws(snapshot_final="failed")
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert len(report["failed"]) == 1 and "DB" in report["failed"][0] and report["databases"] == []
    assert len(report["stopped"]) == 1
    body=await get_status(client, d_id)
    assert body["status"] == "stopped" and body["service_arn"] is None
    assert (await get_row(d_id)).state == "available"


@pytest.mark.asyncio
async def test_session_end_skips_database_of_in_progress_deploy(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, status="provisioning_db", db_mode="create")
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert report["databases"] == [] and len(report["in_progress"]) == 1 and aws.calls == []


# ---------- 삭제 ----------

@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["snapshot", "keep", "drop"])
async def test_delete_applies_policy_snapshot_keep_drop(client, monkeypatch, policy):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, db_policy=policy, confirm_drop=True)

    # 서비스·이미지는 지웠고 DB 처리는 백그라운드 - 바로 deleting 으로 응답한다
    assert result["status"] == "deleting" and result["database"] == {"state": "deleting", "policy": policy}
    assert [m for _, m, _ in aws.calls if m in ("delete_express_gateway_service", "delete_repository")] == ["delete_express_gateway_service", "delete_repository"]
    await drain()

    deletes=calls_of(aws, "delete_db_instance")
    row=await get_row(d_id)
    assert (await client.get(f"/api/deploys/{d_id}")).status_code == 404
    if policy == "snapshot":
        assert deletes[0]["SkipFinalSnapshot"] is False and row.snapshot_id.startswith(f"dw-final-{d_id}-")
        assert row.state == "deleted" and row.delete_policy == "snapshot"
    elif policy == "keep":
        assert deletes == []
        assert row.state == "available" and row.delete_policy == "keep"
    else:
        assert deletes[0]["SkipFinalSnapshot"] is True and calls_of(aws, "delete_secret")
        assert row.state == "deleted" and row.delete_policy == "drop" and row.snapshot_id is None


@pytest.mark.asyncio
async def test_delete_uses_row_policy_when_argument_missing(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id, delete_policy="drop")

    result=await delete_and_wait(d_id, confirm_drop=True)

    assert result["database"]["policy"] == "drop"
    assert (await get_row(d_id)).state == "deleted"


@pytest.mark.asyncio
async def test_delete_rejects_unknown_policy_before_touching_aws(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as e:
            await Deploy_Service.services_deploy_delete(db, d_id, db_policy="burn", confirm_drop=True)

    assert e.value.status_code == 400 and aws.calls == []
    assert (await get_status(client, d_id))["status"] == "running"


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["snapshot", "keep", "drop"])
async def test_delete_on_stopped_deploy_with_snapshotted_db_applies_policy(client, monkeypatch, policy):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "status": "stopped", "service_arn": None, "endpoint": None})
    stop_id=f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(stop_id)
    await make_db(d_id, state="snapshotted", snapshot_id=stop_id)

    result=await delete_and_wait(d_id, db_policy=policy, confirm_drop=True)

    assert result["database"]["policy"] == policy and calls_of(aws, "delete_db_instance") == []
    if policy == "drop":
        assert aws.snapshots == {}
    else:
        assert stop_id in aws.snapshots
    assert (await get_row(d_id)).state == ("snapshotted" if policy == "keep" else "deleted")


@pytest.mark.asyncio
async def test_delete_retry_after_db_error_succeeds(client, monkeypatch):
    aws=Life_Aws(fail={"delete_db_instance": client_error("AccessDeniedException", "denied")})
    calls=wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    result=await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)

    # 서비스·이미지는 이미 지웠으니 그대로 기록하고, 배포는 삭제로 표시하지 않는다 (원래 상태로 돌아가 다시 눌러 이어 간다). 실패는 배포 로그에 남는다
    assert result["status"] == "deleting"
    body=await get_status(client, d_id)
    assert body["status"] == "stopped" and body["service_arn"] is None and body["image_uri"] is None
    assert (await get_row(d_id)).state == "available"
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and "DB를 지우지 못했어요" in l.message and "스택 업데이트" in l.message for l in logs)

    aws.fail={}
    result=await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)

    assert result["database"]["policy"] == "snapshot"
    assert [m for _, m, _ in calls].count("delete_express_gateway_service") == 1
    assert [m for _, m, _ in calls].count("delete_repository") == 1
    assert (await get_row(d_id)).state == "deleted"
    assert (await client.get(f"/api/deploys/{d_id}")).status_code == 404


@pytest.mark.asyncio
async def test_delete_with_detected_only_row_does_not_call_aws(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, status="failed")
    await make_db(d_id, state="detected", endpoint=None, port=None, security_group_id=None, subnet_group_name=None, secret_arn=None)

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, confirm_drop=True)

    assert "database" not in result and aws.calls == []


# ---------- 끊긴 멈춤 이어가기 ----------

@pytest.mark.asyncio
async def test_stop_records_snapshot_id_before_calling_aws_and_resumes_same_id(client, monkeypatch):
    aws=Life_Aws(fail={"create_db_snapshot": RuntimeError("서버가 꺼졌다고 치자")})
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    _, logs=await stop_db(d_id)

    # AWS 호출 전에 이름을 기록했고, 넓은 except 가 없어 snapshotting 으로 남는다
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    first_id=row.snapshot_id
    assert any(l.level == "warn" and "DB를 멈추지 못했어요" in l.message for l in logs)

    aws.fail={}
    await stop_db(d_id)

    assert (await get_row(d_id)).snapshot_id == first_id
    # 실패한 첫 시도와 이어간 시도가 같은 이름을 썼다
    assert [c["DBSnapshotIdentifier"] for c in calls_of(aws, "create_db_snapshot")] == [first_id, first_id]
    assert set(aws.snapshots) == {first_id}
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_interrupted_stop_with_db_already_gone_completes_without_second_snapshot(client, monkeypatch):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    stop_id=f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(stop_id)
    await make_db(d_id, state="snapshotting", snapshot_id=stop_id)

    await stop_db(d_id)

    assert calls_of(aws, "create_db_snapshot") == []
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == stop_id


@pytest.mark.asyncio
async def test_stop_delete_sent_then_fail_marks_snapshotted_with_id(client, monkeypatch):
    aws=Life_Aws(delete_polls=10**6)
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    # 서비스는 내렸고, DB 삭제 요청도 갔다 - 기록은 스냅샷 id 와 함께 snapshotted (다시 켜기가 복원할 수 있다)
    assert response.status_code == 200 and response.json()["status"] == "stopped"
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id in aws.snapshots
    assert row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and "DB 삭제를 요청했지만" in l.message for l in logs)


@pytest.mark.asyncio
async def test_stop_error_before_delete_returns_row_to_available_without_new_id(client, monkeypatch):
    aws=Life_Aws(snapshot_final="failed")
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    _, logs=await stop_db(d_id)

    row=await get_row(d_id)
    assert row.state == "available" and row.snapshot_id is None
    assert any(l.level == "warn" and "DB를 멈추지 못했어요" in l.message for l in logs)


@pytest.mark.asyncio
async def test_start_is_refused_while_db_stop_is_unfinished(client, monkeypatch):
    wire(monkeypatch, Life_Aws())
    d_id=await make(client, **{**RUNNING, "status": "stopped", "service_arn": None, "endpoint": None})
    await make_db(d_id, state="snapshotting", snapshot_id=f"dw-stop-{d_id}-20261207000000")

    response=await client.post(f"/api/deploys/{d_id}/start")

    assert response.status_code == 409 and "작업 종료" in response.json()["detail"] and "[멈춤]" not in response.json()["detail"]
    # 만들 때의 시작 한 번뿐 - 다시 켜기는 파이프라인을 시작하지 않았다
    assert len(client.started) == 1


# ---------- 끊긴 복원 이어가기 ----------

@pytest.mark.asyncio
async def test_restore_failure_after_request_keeps_restoring_and_retry_completes(client, monkeypatch):
    aws=Life_Aws(instance=None, restore_polls=10**6)
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "status": "queued", "service_arn": None, "endpoint": None})
    stop_id=f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(stop_id)
    await make_db(d_id, state="snapshotted", snapshot_id=stop_id)
    stub_boundaries(monkeypatch, session=aws)
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    # 복원 요청은 받아들여졌고 DB 가 만들어지는 중이다 - snapshotted 로 되돌리면 작업 종료가 못 본다
    body=await get_status(client, d_id)
    assert body["status"] == "failed" and body["error_step"] == "provisioning_db"
    assert (await get_row(d_id)).state == "restoring"
    assert len(calls_of(aws, "restore_db_instance_from_db_snapshot")) == 1

    aws.instance["restoring"]=0
    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    assert (await get_status(client, d_id))["status"] == "running"
    row=await get_row(d_id)
    assert row.state == "available" and row.endpoint == "new.rds"
    assert set(aws.snapshots) == {stop_id}


@pytest.mark.asyncio
async def test_restore_failure_before_request_returns_to_snapshotted(client, monkeypatch):
    aws=Life_Aws(instance=None, fail={"create_security_group": client_error("InternalFailure", "boom")})
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "status": "queued", "service_arn": None, "endpoint": None})
    await make_db(d_id, state="snapshotted", snapshot_id=f"dw-stop-{d_id}-20261207000000")
    stub_boundaries(monkeypatch, session=aws)

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    assert (await get_status(client, d_id))["status"] == "failed"
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_session_end_flags_live_restoring_instance_and_never_deletes_it(client, monkeypatch, dry_run):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    aws.instance={"DBInstanceStatus": "creating", "restoring": 5}
    d_id=await make(client, status="failed", error_step="provisioning_db", db_mode="create")
    await make_db(d_id, state="restoring", snapshot_id=f"dw-stop-{d_id}-20261207000000")

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, dry_run=dry_run)

    assert len(report["failed"]) == 1
    assert "DB(restoring)가 살아 있어 요금이 나가요" in report["failed"][0] and "[다시 켜기]" in report["failed"][0]
    assert [m for m in names_of(aws) if m.startswith(("delete_", "create_", "restore_"))] == []
    assert (await get_row(d_id)).state == "restoring"


@pytest.mark.asyncio
async def test_session_end_says_nothing_when_restoring_instance_does_not_exist(client, monkeypatch):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, status="failed", error_step="provisioning_db", db_mode="create")
    await make_db(d_id, state="restoring", snapshot_id=f"dw-stop-{d_id}-20261207000000")

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert report["failed"] == [] and report["databases"] == []


@pytest.mark.asyncio
async def test_session_end_resumes_interrupted_stop(client, monkeypatch):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    stop_id=f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(stop_id)
    await make_db(d_id, state="snapshotting", snapshot_id=stop_id)

    async with AsyncSessionLocal() as db:
        preview=await Deploy_Service.services_deploy_session_end(db, dry_run=True)
    assert len(preview["databases"]) == 1 and aws.calls == []

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, keep_images=True)

    assert len(report["databases"]) == 1 and report["failed"] == []
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == stop_id and calls_of(aws, "create_db_snapshot") == []


@pytest.mark.asyncio
async def test_session_end_image_purge_failure_still_stops_database(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)

    def repo_fail(session, repository_name):
        raise RuntimeError("ecr down")

    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete_repository", staticmethod(repo_fail))
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert len(report["failed"]) == 1 and "ecr down" in report["failed"][0]
    assert len(report["databases"]) == 1 and (await get_row(d_id)).state == "snapshotted"
    # 이미지 정리가 실패해도 서비스를 내린 기록은 되돌려지지 않는다
    body=await get_status(client, d_id)
    assert body["status"] == "stopped" and body["service_arn"] is None and body["image_uri"]


@pytest.mark.asyncio
async def test_session_end_service_delete_failure_leaves_database_alone(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)

    def service_fail(session, service_arn):
        raise RuntimeError("ecs down")

    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete", staticmethod(service_fail))
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert len(report["failed"]) == 1 and report["databases"] == []
    # 지우기 전에 작업 보안그룹을 읽은 것뿐 - 서비스가 남았으니 허용 규칙도 거두지 않는다
    assert names_of(aws) == ["describe_express_gateway_service"] and (await get_row(d_id)).state == "available"


# ---------- 고친 것 2차 ----------

# 이어서 하던 멈춤이 상태 확인 단계에서 실패해도 기록된 이름을 지우지 않는다 - DB 가 이미 지워졌을 수 있다
@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["describe_db_instances", "describe_db_snapshots"])
async def test_resumed_stop_failing_on_status_check_keeps_snapshotting_and_id(client, monkeypatch, method):
    aws=Life_Aws(instance=None, fail={method: client_error("ThrottlingException", "slow")})
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    stop_id=f"dw-stop-{d_id}-20261207000000"
    aws.add_snapshot(stop_id)
    await make_db(d_id, state="snapshotting", snapshot_id=stop_id)

    _, logs=await stop_db(d_id)

    # 실패 뒤 기록 갱신이 세션 롤백 때문에 깨지면 안 된다 (원인은 AWS 오류 그대로 보인다)
    failure=[l.message for l in logs if l.level == "warn"]
    assert failure and "greenlet" not in failure[0] and "AWS 오류" in failure[0]
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id == stop_id

    aws.fail={}
    await stop_db(d_id)

    assert calls_of(aws, "create_db_snapshot") == []
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == stop_id


# DB 삭제 호출이 모호하게 실패했을 때 - 추측하지 않고 DB 를 확인한다. 지우는 중이면 snapshotted, 살아 있거나 확인 못 하면 snapshotting (이어서 끝낼 수 있다)
def deleting_after(error):
    def fail():
        aws_holder["aws"].instance={"DBInstanceStatus": "deleting"}
        return error
    return fail


aws_holder={}


@pytest.mark.asyncio
async def test_stop_ambiguous_delete_failure_with_db_deleting_marks_snapshotted_with_id(client, monkeypatch):
    aws=Life_Aws()
    aws_holder["aws"]=aws
    aws.fail["delete_db_instance"]=deleting_after(ReadTimeoutError(endpoint_url="https://rds.example"))
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    await stop_db(d_id)

    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id in aws.snapshots and row.snapshot_id.startswith(f"dw-stop-{d_id}-")


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["connect", "503", "check_fails"])
async def test_stop_ambiguous_delete_failure_with_db_alive_keeps_snapshotting_with_id_then_resumes(client, monkeypatch, failure):
    errors={"connect": EndpointConnectionError(endpoint_url="https://rds.example"),
            "503": ClientError({"Error": {"Code": "ServiceUnavailable", "Message": "x"}, "ResponseMetadata": {"HTTPStatusCode": 503}}, "DeleteDBInstance"),
            "check_fails": ReadTimeoutError(endpoint_url="https://rds.example")}
    aws=Life_Aws(fail={"delete_db_instance": errors[failure]})
    if failure == "check_fails":
        aws.fail["describe_db_instances"]=[None, client_error("ThrottlingException")]
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    await stop_db(d_id)

    # 첫 시도라도 살아 있는 DB 를 snapshotted 로 두지 않는다 - 이름을 가진 snapshotting 으로 남아 이어서 끝낼 수 있다
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id in aws.snapshots
    first_id=row.snapshot_id

    aws.fail={}
    await stop_db(d_id)

    assert (await get_row(d_id)).snapshot_id == first_id and set(aws.snapshots) == {first_id}
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_session_end_finishes_first_run_row_left_snapshotting(client, monkeypatch):
    aws=Life_Aws(fail={"delete_db_instance": EndpointConnectionError(endpoint_url="https://rds.example")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    # 멈춤 요청: 서비스는 내렸지만 DB 삭제 호출이 연결 오류로 실패 -> snapshotting 으로 남는다
    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code == 200
    await drain()
    row=await get_row(d_id)
    assert row.state == "snapshotting"
    first_id=row.snapshot_id

    aws.fail={}
    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, keep_images=True)

    assert len(report["databases"]) == 1 and report["failed"] == []
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == first_id and set(aws.snapshots) == {first_id}


@pytest.mark.asyncio
async def test_stop_clean_delete_rejection_on_first_run_returns_to_available(client, monkeypatch):
    aws=Life_Aws(fail={"delete_db_instance": client_error("InvalidDBInstanceState")})
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id)

    await stop_db(d_id)

    row=await get_row(d_id)
    assert row.state == "available" and row.snapshot_id is None


# 복원 호출이 모호하게 실패했을 때
@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "alive", "check_fails"])
async def test_restore_ambiguous_failure_state(client, monkeypatch, case):
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": ReadTimeoutError(endpoint_url="https://rds.example")})
    if case == "alive":
        aws.instance={"DBInstanceStatus": "creating", "restoring": 5}
    if case == "check_fails":
        aws.fail["describe_db_instances"]=client_error("ThrottlingException")
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "status": "queued", "service_arn": None, "endpoint": None})
    await make_db(d_id, state="snapshotted", snapshot_id=f"dw-stop-{d_id}-20261207000000")
    stub_boundaries(monkeypatch, session=aws)

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    assert (await get_status(client, d_id))["status"] == "failed"
    assert (await get_row(d_id)).state == ("snapshotted" if case == "missing" else "restoring")


# 작업 종료는 한 배포에서 롤백이 나도 나머지 배포를 계속 처리한다
@pytest.mark.asyncio
async def test_session_end_continues_after_a_rollback_in_an_earlier_deploy(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    first=await make(client, **RUNNING)
    second=await make(client, **{**RUNNING, "service_arn": "arn:svc:2", "repository_name": "deploy-wizard/r-2"})
    third=await make(client, **{**RUNNING, "service_arn": "arn:svc:3", "repository_name": "deploy-wizard/r-3"})
    newest_first_arn=f"arn:svc:{third}"
    await Deploy_Crud_update(third, service_arn=newest_first_arn)
    deleted=[]

    def express_delete(session, service_arn):
        deleted.append(service_arn)
        if service_arn == newest_first_arn:
            raise RuntimeError("ecs down")

    monkeypatch.setattr(deploys_module.Express_Service, "services_express_delete", staticmethod(express_delete))

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    # 가장 먼저 처리되는 배포가 실패해 롤백해도 나머지 둘은 내려간다
    assert len(report["failed"]) == 1 and newest_first_arn in deleted
    assert len(report["stopped"]) == 2 and len(deleted) == 3
    assert (await get_status(client, first))["status"] == "stopped" and (await get_status(client, second))["status"] == "stopped"
    assert (await get_status(client, third))["status"] == "running"


async def Deploy_Crud_update(d_id:int, **fields):
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, fields)
        await db.commit()


# 이미 restoring 으로 들어온 행은 요청 전에 실패해도 restoring 을 유지한다 (앞선 시도의 DB 가 살아 있을 수 있다)
@pytest.mark.asyncio
async def test_restoring_row_retry_failing_before_request_stays_restoring(client, monkeypatch):
    aws=Life_Aws(fail={"create_db_subnet_group": client_error("InternalFailure", "boom")})
    wire(monkeypatch, aws)
    aws.instance={"DBInstanceStatus": "creating", "restoring": 5}
    d_id=await make(client, **{**RUNNING, "status": "queued", "service_arn": None, "endpoint": None})
    await make_db(d_id, state="restoring", snapshot_id=f"dw-stop-{d_id}-20261207000000")
    stub_boundaries(monkeypatch, session=aws)

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    assert (await get_status(client, d_id))["status"] == "failed"
    assert (await get_row(d_id)).state == "restoring"
    assert calls_of(aws, "restore_db_instance_from_db_snapshot") == []



# ---------- 최종 검토 수정 - 멈춤·삭제의 DB 부분은 요청 밖(백그라운드)에서 ----------

# 가짜 AWS 호출 하나를 멈춰 세웠다가 풀 수 있게 한다 - (호출에 걸어 둘 함수, 들어왔는지, 풀기)
def blocker():
    entered=threading.Event()
    gate=threading.Event()

    def block():
        entered.set()
        assert gate.wait(20), "시험이 막은 호출을 풀지 않았다"
        return None

    return block, entered, gate


# 막아 둔 호출에 작업이 들어올 때까지 기다린다
async def until_entered(entered:threading.Event) -> None:
    for _ in range(1000):
        if entered.is_set():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("작업이 AWS 호출까지 오지 않았다")


@pytest.mark.asyncio
async def test_stop_returns_before_db_stop_finishes_and_second_taps_are_refused(client, monkeypatch):
    block, entered, gate=blocker()
    aws=Life_Aws(fail={"create_db_snapshot": block})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")

    # DB 스냅샷이 아직 안 끝났는데 응답이 왔다 - 서비스는 내렸고 배포는 stopped, DB 는 멈추는 중
    assert response.status_code == 200
    body=response.json()
    assert body["status"] == "stopped" and body["service_arn"] is None and body["endpoint"] is None and body["running_since"] is None
    assert body["database"]["state"] == "snapshotting"
    await until_entered(entered)
    assert deploys_module.DB_JOBS and d_id in deploys_module.DB_JOBS
    assert (await get_row(d_id)).state == "snapshotting"
    assert "delete_db_instance" not in names_of(aws)

    # 한 번 더 누르면 409 - 다시 멈춤·DB 멈춤 다시 시도·다시 켜기·삭제 모두
    for method, path in (("post", "stop"), ("post", "database/stop"), ("post", "start"), ("post", "redeploy"), ("delete", "")):
        again=await getattr(client, method)(f"/api/deploys/{d_id}/{path}".rstrip("/"))
        assert again.status_code == 409, (method, path)
        assert "DB 멈춤이 진행 중이에요" in again.json()["detail"], (method, path)
    assert len(calls_of(aws, "create_db_snapshot")) == 1 and client.started == [(d_id, None)]

    gate.set()
    await drain()

    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id in aws.snapshots
    assert not deploys_module.DB_JOBS and not deploys_module.DB_JOB_KINDS
    logs=await get_logs(d_id)
    assert any(l.level == "info" and "DB를 멈췄어요" in l.message for l in logs)
    assert any("DB는 스냅샷을 남기고 내리는 중" in l.message for l in logs)


@pytest.mark.asyncio
async def test_db_stop_background_failure_logs_warn_keeps_deploy_stopped_and_row_resumable(client, monkeypatch):
    aws=Life_Aws(fail={"create_db_snapshot": RuntimeError("서버가 꺼졌다고 치자")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    assert response.status_code == 200
    body=await get_status(client, d_id)
    assert body["status"] == "stopped" and body["service_arn"] is None
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and l.message.startswith("DB를 멈추지 못했어요") and "요금이 계속 나옵니다" in l.message and "[DB 멈춤 다시 시도]" in l.message for l in logs)
    # 새 작업이 막히지 않는다 - 목록에서 빠졌고, 이어서 멈추면 같은 이름으로 끝난다
    assert not deploys_module.DB_JOBS
    aws.fail={}
    await stop_db(d_id)
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_db_job_session_failure_is_logged_as_warn_not_raised(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async def broken_session(db, deploy, cleanup=False):
        raise RuntimeError("로그인 만료")

    monkeypatch.setattr(Deploy_Service, "services_deploy_session", staticmethod(broken_session))

    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, {"status": "stopped", "service_arn": None})
        await db.commit()
    result, logs=await stop_db(d_id)

    assert "시작했어요" in result["message"]
    assert any(l.level == "warn" and "로그인 만료" in l.message for l in logs)
    assert (await get_row(d_id)).state == "available" and not deploys_module.DB_JOBS


@pytest.mark.asyncio
async def test_delete_with_live_db_returns_deleting_immediately_and_ends_deleted(client, monkeypatch):
    block, entered, gate=blocker()
    aws=Life_Aws(fail={"delete_db_instance": block})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.delete(f"/api/deploys/{d_id}?db_policy=snapshot")

    assert response.status_code == 200
    body=response.json()
    assert body["status"] == "deleting" and body["database"] == {"state": "deleting", "policy": "snapshot"}
    assert body["deleted"] == [SVC_ARN, "deploy-wizard/r-1"] and "삭제를 시작했어요" in body["message"]
    await until_entered(entered)
    status_now=await get_status(client, d_id)
    assert status_now["status"] == "deleting" and status_now["service_arn"] is None and status_now["image_uri"] is None
    assert (await get_row(d_id)).state == "deleting"

    # 지우는 동안 다시 누르면 409
    assert (await client.delete(f"/api/deploys/{d_id}")).status_code == 409
    assert (await client.post(f"/api/deploys/{d_id}/start")).status_code == 409

    gate.set()
    await drain()

    assert (await client.get(f"/api/deploys/{d_id}")).status_code == 404
    row=await get_row(d_id)
    assert row.state == "deleted" and row.snapshot_id.startswith(f"dw-final-{d_id}-")
    assert len(calls_of(aws, "delete_db_instance")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("before, expected", [("running", "stopped"), ("failed", "failed"), ("stopped", "stopped")])
async def test_delete_background_failure_restores_retryable_status(client, monkeypatch, before, expected):
    aws=Life_Aws(fail={"delete_db_instance": client_error("AccessDeniedException", "denied")})
    wire(monkeypatch, aws)
    fields={**RUNNING, "status": before}
    if before != "running":
        fields.update({"service_arn": None, "endpoint": None})
    d_id=await make(client, **fields)
    await make_db(d_id)

    result=await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)

    assert result["status"] == "deleting"
    body=await get_status(client, d_id)
    assert body["status"] == expected and body["image_uri"] is None and body["service_arn"] is None
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and "삭제를 다시 누르면 이어서 지워요" in l.message for l in logs)
    assert not deploys_module.DB_JOBS
    # 같은 [삭제]를 다시 누르면 이어서 지운다
    aws.fail={}
    await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)
    assert (await get_row(d_id)).state == "deleted" and (await client.get(f"/api/deploys/{d_id}")).status_code == 404


@pytest.mark.asyncio
async def test_delete_failure_after_db_delete_accepted_keeps_deleting_and_refuses_start_then_retry_resumes(client, monkeypatch):
    aws=Life_Aws(delete_polls=10**6)
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)

    # AWS 가 DB 삭제를 받아들인 뒤(대기 시간 초과)의 실패 - 예전 상태(available)로 되돌리면 [다시 켜기]가 죽은 주소에 서비스를 띄운다
    row=await get_row(d_id)
    assert row.state == "deleting" and row.snapshot_id.startswith(f"dw-final-{d_id}-")
    body=await get_status(client, d_id)
    assert body["status"] == "stopped"
    for path in ("start", "redeploy"):
        refused=await client.post(f"/api/deploys/{d_id}/{path}")
        assert refused.status_code == 409 and "DB 삭제가 끝나지 않았어요" in refused.json()["detail"]
    assert len(client.started) == 1

    # 다시 지우면 삭제 요청을 또 보내지 않고 사라지길 기다렸다 끝낸다
    aws.delete_polls=0
    await delete_and_wait(d_id, db_policy="snapshot", confirm_drop=True)

    assert len(calls_of(aws, "delete_db_instance")) == 1
    assert (await get_row(d_id)).state == "deleted" and (await client.get(f"/api/deploys/{d_id}")).status_code == 404


@pytest.mark.asyncio
async def test_delete_without_live_db_stays_synchronous(client, monkeypatch):
    aws=Life_Aws()
    calls=wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "db_mode": None})

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id)

    assert result == {"message": "배포 삭제", "deleted": [SVC_ARN, "deploy-wizard/r-1"]}
    assert (await client.get(f"/api/deploys/{d_id}")).status_code == 404
    assert not deploys_module.DB_JOBS and [m for _, m, _ in calls] == ["delete_express_gateway_service", "delete_repository"]


@pytest.mark.asyncio
async def test_session_end_does_not_touch_db_that_the_server_is_already_stopping(client, monkeypatch):
    block, entered, gate=blocker()
    aws=Life_Aws(fail={"create_db_snapshot": block})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)
    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code == 200
    await until_entered(entered)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, keep_images=True)

    assert report["databases"] == [] and report["failed"] == []
    assert len(report["in_progress"]) == 1 and "이미 멈추는 중" in report["in_progress"][0]
    assert len(calls_of(aws, "create_db_snapshot")) == 1 and "delete_db_instance" not in names_of(aws)

    gate.set()
    await drain()
    assert (await get_row(d_id)).state == "snapshotted"


# ---------- 작업 종료 - 만들다 실패한(failed) DB 도 살아 있으면 멈춘다 ----------

FAILED=dict(status="failed", error_step="provisioning_db", db_mode="create")


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_session_end_stops_failed_row_whose_instance_is_available(client, monkeypatch, dry_run):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **FAILED)
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, dry_run=dry_run)

    assert report["failed"] == [] and len(report["databases"]) == 1
    writes=[m for m in names_of(aws) if m.startswith(("create_", "delete_", "restore_", "modify_"))]
    row=await get_row(d_id)
    if dry_run:
        # 보기만 - AWS 에 쓰지 않는다
        assert writes == [] and row.state == "failed"
    else:
        assert names_of(aws).index("create_db_snapshot") < names_of(aws).index("delete_db_instance")
        assert row.state == "snapshotted" and row.snapshot_id in aws.snapshots and row.snapshot_id.startswith(f"dw-stop-{d_id}-")


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_session_end_reports_failed_row_whose_instance_is_not_available_and_never_deletes_it(client, monkeypatch, dry_run):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    aws.instance={"DBInstanceStatus": "creating", "restoring": 5}
    d_id=await make(client, **FAILED)
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, dry_run=dry_run)

    assert report["databases"] == [] and len(report["failed"]) == 1
    assert "DB(creating)가 살아 있어 요금이 나가요" in report["failed"][0]
    assert [m for m in names_of(aws) if m.startswith(("delete_", "create_", "restore_"))] == []
    assert (await get_row(d_id)).state == "failed"


@pytest.mark.asyncio
async def test_session_end_says_nothing_when_failed_row_has_no_instance(client, monkeypatch):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, **FAILED)
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert report["failed"] == [] and report["databases"] == []


@pytest.mark.asyncio
async def test_session_end_failed_row_snapshot_failure_is_reported_and_row_stays_failed(client, monkeypatch):
    aws=Life_Aws(snapshot_final="failed")
    wire(monkeypatch, aws)
    d_id=await make(client, **FAILED)
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db)

    assert len(report["failed"]) == 1 and "DB 멈춤" in report["failed"][0] and report["databases"] == []
    assert "delete_db_instance" not in names_of(aws)
    row=await get_row(d_id)
    assert row.state == "failed" and row.snapshot_id is None


@pytest.mark.asyncio
async def test_stop_for_deploy_ignores_failed_row_unless_explicitly_allowed(client):
    aws=Life_Aws()
    d_id=await make(client, **FAILED)
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        assert await Database_Service.services_database_stop_for_deploy(db, aws, deploy) is None
        assert aws.calls == []
        snapshot_id=await Database_Service.services_database_stop_for_deploy(db, aws, deploy, allow_failed=True)

    assert snapshot_id.startswith(f"dw-stop-{d_id}-") and (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_stop_database_retry_accepts_failed_row_only_when_instance_is_available(client, monkeypatch):
    aws=Life_Aws(instance=None)
    wire(monkeypatch, aws)
    d_id=await make(client, status="stopped", db_mode="create")
    await make_db(d_id, state="failed", endpoint=None, port=None)

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as refused:
            await Deploy_Service.services_deploy_stop_database(db, d_id)
    assert refused.value.status_code == 409 and not deploys_module.DB_JOBS

    aws.instance={"DBInstanceStatus": "available", "Endpoint": {"Address": "old.rds", "Port": 5432}}
    await stop_db(d_id)

    assert (await get_row(d_id)).state == "snapshotted"


# ---------- 서비스를 지울 때 DB 접속 허용 규칙 회수 ----------
# 규칙이 남으면 AWS 가 작업 보안그룹을 지우지 못해 서비스 정리가 끝나지 않는다 (2026-12-08 실제 확인)

TASK_RULE={"GroupId": "sg-old", "IpPermissions": [{"IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432,
                                                   "UserIdGroupPairs": [{"GroupId": "sg-task"}]}]}


async def log_messages(d_id:int, level:str|None=None) -> list[str]:
    return [log.message for log in await get_logs(d_id) if level is None or log.level == level]


@pytest.mark.asyncio
async def test_keep_delete_revokes_task_rule_after_service_delete(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id, delete_policy="keep")

    await delete_and_wait(d_id)

    order=names_of(aws)
    assert order.index("describe_express_gateway_service") < order.index("delete_express_gateway_service") < order.index("revoke_security_group_ingress")
    assert calls_of(aws, "revoke_security_group_ingress") == [TASK_RULE]
    assert "delete_db_instance" not in order
    messages=await log_messages(d_id)
    assert any("DB는 그대로" in m for m in messages)
    assert not any("DB 삭제를 마쳤어요" in m for m in messages)


# 스냅샷이 실패하면 DB 와 보안그룹이 남는다 - 그때도 규칙은 이미 거둬져 있어야 한다
@pytest.mark.asyncio
async def test_stop_revokes_task_rule_even_when_snapshot_fails(client, monkeypatch):
    aws=Life_Aws(fail={"create_db_snapshot": client_error("AccessDenied")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    assert calls_of(aws, "revoke_security_group_ingress") == [TASK_RULE]
    assert (await get_row(d_id)).state == "available"


@pytest.mark.asyncio
async def test_session_end_revokes_task_rule(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        await Deploy_Service.services_deploy_session_end(db)

    order=names_of(aws)
    assert calls_of(aws, "revoke_security_group_ingress") == [TASK_RULE]
    assert order.index("delete_express_gateway_service") < order.index("revoke_security_group_ingress")


# 옛 템플릿(권한 없음)이어도 멈춤은 끝나고, 무엇을 해야 하는지 로그에 남는다
@pytest.mark.asyncio
async def test_revoke_denied_warns_and_stop_still_succeeds(client, monkeypatch):
    aws=Life_Aws(fail={"revoke_security_group_ingress": client_error("UnauthorizedOperation")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    assert response.status_code == 200 and response.json()["status"] == "stopped"
    assert any("스택 업데이트" in m for m in await log_messages(d_id, "warn"))


@pytest.mark.asyncio
async def test_revoke_missing_rule_is_not_a_warning(client, monkeypatch):
    aws=Life_Aws(fail={"revoke_security_group_ingress": client_error("InvalidPermission.NotFound")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    assert await log_messages(d_id, "warn") == []


# 작업 보안그룹을 못 읽으면 거둘 대상을 모른다 - 서비스는 지우고 확인할 곳을 알린다
@pytest.mark.asyncio
async def test_unreadable_task_group_warns(client, monkeypatch):
    aws=Life_Aws(fail={"describe_express_gateway_service": client_error("AccessDenied")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")
    await drain()

    assert response.status_code == 200
    assert "delete_express_gateway_service" in names_of(aws)
    assert calls_of(aws, "revoke_security_group_ingress") == []
    assert any("보안그룹" in m for m in await log_messages(d_id, "warn"))


@pytest.mark.asyncio
async def test_stop_without_db_does_not_touch_security_groups(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **{**RUNNING, "db_mode": "none"})

    await client.post(f"/api/deploys/{d_id}/stop")

    order=names_of(aws)
    assert "describe_express_gateway_service" not in order and "revoke_security_group_ingress" not in order
