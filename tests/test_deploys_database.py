import json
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

    assert body["status"] == "stopped"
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

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert result["snapshot_id"].startswith(f"dw-stop-{d_id}-")
    assert (await get_row(d_id)).state == "snapshotted"
    logs=await get_logs(d_id)
    assert any(l.level == "info" and "DB를 멈췄어요" in l.message and result["snapshot_id"] in l.message for l in logs)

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

    database=result["database"]
    assert database["policy"] == policy
    deletes=calls_of(aws, "delete_db_instance")
    row=await get_row(d_id)
    assert (await client.get(f"/api/deploys/{d_id}")).status_code == 404
    if policy == "snapshot":
        assert deletes[0]["SkipFinalSnapshot"] is False and database["snapshot_id"].startswith(f"dw-final-{d_id}-")
        assert row.state == "deleted" and row.delete_policy == "snapshot"
    elif policy == "keep":
        assert deletes == [] and database["deleted"] == []
        assert row.state == "available" and row.delete_policy == "keep"
    else:
        assert deletes[0]["SkipFinalSnapshot"] is True and calls_of(aws, "delete_secret")
        assert row.state == "deleted" and row.delete_policy == "drop" and database["snapshot_id"] is None


@pytest.mark.asyncio
async def test_delete_uses_row_policy_when_argument_missing(client, monkeypatch):
    aws=Life_Aws()
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id, delete_policy="drop")

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, confirm_drop=True)

    assert result["database"]["policy"] == "drop"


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

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, db_policy=policy, confirm_drop=True)

    assert result["database"]["policy"] == policy and calls_of(aws, "delete_db_instance") == []
    if policy == "drop":
        assert aws.snapshots == {}
    else:
        assert stop_id in aws.snapshots and stop_id in result["database"]["kept"]
    assert (await get_row(d_id)).state == ("snapshotted" if policy == "keep" else "deleted")


@pytest.mark.asyncio
async def test_delete_retry_after_db_error_succeeds(client, monkeypatch):
    aws=Life_Aws(fail={"delete_db_instance": client_error("AccessDeniedException", "denied")})
    calls=wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as e:
            await Deploy_Service.services_deploy_delete(db, d_id, db_policy="snapshot", confirm_drop=True)

    # 서비스·이미지는 이미 지웠으니 그대로 기록하고, 배포는 삭제로 표시하지 않는다 (다시 눌러 이어 간다)
    assert e.value.status_code == 500 and "스택 업데이트" in e.value.detail
    body=await get_status(client, d_id)
    assert body["status"] == "stopped" and body["service_arn"] is None and body["image_uri"] is None
    assert (await get_row(d_id)).state == "available"

    aws.fail={}
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_delete(db, d_id, db_policy="snapshot", confirm_drop=True)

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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException):
            await Deploy_Service.services_deploy_stop_database(db, d_id)

    # AWS 호출 전에 이름을 기록했고, 넓은 except 가 없어 snapshotting 으로 남는다
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id.startswith(f"dw-stop-{d_id}-")
    first_id=row.snapshot_id
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and "DB를 멈추지 못했어요" in l.message for l in logs)

    aws.fail={}
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert result["snapshot_id"] == first_id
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

    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert result["snapshot_id"] == stop_id and calls_of(aws, "create_db_snapshot") == []
    row=await get_row(d_id)
    assert row.state == "snapshotted" and row.snapshot_id == stop_id


@pytest.mark.asyncio
async def test_stop_delete_sent_then_fail_marks_snapshotted_with_id(client, monkeypatch):
    aws=Life_Aws(delete_polls=10**6)
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    response=await client.post(f"/api/deploys/{d_id}/stop")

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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException):
            await Deploy_Service.services_deploy_stop_database(db, d_id)

    row=await get_row(d_id)
    assert row.state == "available" and row.snapshot_id is None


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
    assert aws.calls == [] and (await get_row(d_id)).state == "available"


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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException) as failure:
            await Deploy_Service.services_deploy_stop_database(db, d_id)

    # 실패 뒤 기록 갱신이 세션 롤백 때문에 깨지면 안 된다 (원인은 AWS 오류 그대로 보인다)
    assert "greenlet" not in failure.value.detail and "AWS 오류" in failure.value.detail
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id == stop_id

    aws.fail={}
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert result["snapshot_id"] == stop_id and calls_of(aws, "create_db_snapshot") == []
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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException):
            await Deploy_Service.services_deploy_stop_database(db, d_id)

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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException):
            await Deploy_Service.services_deploy_stop_database(db, d_id)

    # 첫 시도라도 살아 있는 DB 를 snapshotted 로 두지 않는다 - 이름을 가진 snapshotting 으로 남아 이어서 끝낼 수 있다
    row=await get_row(d_id)
    assert row.state == "snapshotting" and row.snapshot_id in aws.snapshots
    first_id=row.snapshot_id

    aws.fail={}
    async with AsyncSessionLocal() as db:
        result=await Deploy_Service.services_deploy_stop_database(db, d_id)

    assert result["snapshot_id"] == first_id and set(aws.snapshots) == {first_id}
    assert (await get_row(d_id)).state == "snapshotted"


@pytest.mark.asyncio
async def test_session_end_finishes_first_run_row_left_snapshotting(client, monkeypatch):
    aws=Life_Aws(fail={"delete_db_instance": EndpointConnectionError(endpoint_url="https://rds.example")})
    wire(monkeypatch, aws)
    d_id=await make(client, **RUNNING)
    await make_db(d_id)

    # 멈춤 요청: 서비스는 내렸지만 DB 삭제 호출이 연결 오류로 실패 -> snapshotting 으로 남는다
    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code == 200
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

    async with AsyncSessionLocal() as db:
        with pytest.raises(HTTPException):
            await Deploy_Service.services_deploy_stop_database(db, d_id)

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
