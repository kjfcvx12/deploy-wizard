import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from shared.database import Base, async_engine

from features.deploys.pipeline import Deploy_Pipeline
from features.deploys import pipeline as pipeline_module
from features.deploys.crud import Deploy_Crud
from features.express.scheme import Express_Status

# 이어하기(M5) - 실패 지점 앞 단계는 저장된 값으로 건너뛴다


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id: True))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 실패했던 지점까지의 값을 DB에 채워 넣는다 (실제로는 이전 실행이 남긴 것)
async def stub_progress(d_id, **fields):
    async with pipeline_module.AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, fields)
        await db.commit()


def fail(*_a, **_kw):
    raise AssertionError("이 단계는 건너뛰었어야 한다")


# 계정 연결 없이 개발 세션을 쓰는 것처럼 - AWS를 실제로 부르지 않는다
async def fake_build_session(db, aws_account_id, cleanup=False):
    return object()


def boom(*_a, **_kw):
    raise RuntimeError("push 실패")


@pytest.mark.asyncio
async def test_pipeline_resume_skips_earlier_steps(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="pushing",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/")

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_detect", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_generate", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image_exists", staticmethod(lambda tag: True))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push",
                        staticmethod(lambda *a, **kw: "111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234"))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running"
    assert body["endpoint"] == "https://x.example"


@pytest.mark.asyncio
async def test_pipeline_resume_from_generating_redetects(client, monkeypatch, tmp_path):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="generating",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile=None)

    # 이전 실행이 클론해 둔 폴더 - Dockerfile 은 매니페스트를 읽어 실제로 만든다
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))
    repo_path=pipeline_module.settings.work_path / f"deploy_{d_id}"
    repo_path.mkdir(parents=True)
    (repo_path / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push",
                        staticmethod(lambda *a, **kw: "111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234"))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running", body["error_msg"]


@pytest.mark.asyncio
async def test_pipeline_resume_rebuilds_when_local_image_gone(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="pushing",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/")

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_detect", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_generate", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image_exists", staticmethod(lambda tag: False))

    built=[]
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image",
                        staticmethod(lambda *a, **kw: built.append(True)))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(boom))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert built == [True]
    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed"
    assert body["error_step"] == "pushing"


@pytest.mark.asyncio
async def test_pipeline_resume_from_deploying_skips_build_and_push(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="deploying",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234",
                        repository_name="deploy-wizard/r-1")

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running"
    assert body["endpoint"] == "https://x.example"


# M6 - 연결된 AWS 계정이 있으면 그 계정 id로 세션을 만든다 (없으면 None 그대로, M1~M5 동작 유지)
@pytest.mark.asyncio
async def test_pipeline_passes_connected_aws_account_id(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="deploying", aws_account_id=42,
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234",
                        repository_name="deploy-wizard/r-1")

    seen=[]
    async def spy_build_session(db, aws_account_id, cleanup=False):
        seen.append(aws_account_id)
        return object()

    # 연결된 계정이면 ECS 역할도 그 계정 것을 넘겨야 한다 (.env 의 개발 계정 역할은 남의 계정에서 못 쓴다)
    user_roles=("arn:aws:iam::222222222222:role/ecsTaskExecutionRole",
                "arn:aws:iam::222222222222:role/ecsInfrastructureRoleForExpressServices")
    async def fake_role_arns(db, aws_account_id):
        return user_roles if aws_account_id == 42 else None

    created_with=[]
    def spy_create(*a, **kw):
        created_with.append(kw.get("role_arns"))
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(spy_build_session))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_role_arns", staticmethod(fake_role_arns))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(spy_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen == [42]
    assert created_with == [user_roles]
    assert (await client.get(f"/api/deploys/{d_id}")).json()["status"] == "running"


# M6 - GitHub 설치가 연결돼 있으면 클론 전에 설치 토큰을 받아서 그대로 넘긴다
@pytest.mark.asyncio
async def test_pipeline_clone_uses_github_installation_token(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    # 만들 때는 있는 설치여야 하므로(로그인 계획 Task 5) 연결은 나중에 채운다 - 시험 대상은 파이프라인이 설치 토큰을 쓰는가
    await stub_progress(d_id, github_installation_id=9)

    seen_installation_ids=[]
    async def fake_token(db, g_id):
        seen_installation_ids.append(g_id)
        return "ghs_faketoken"

    seen_clone_tokens=[]
    def fake_clone(repo_url, branch, dest, on_line=None, token=None):
        seen_clone_tokens.append(token)
        raise RuntimeError("stop-here-test")

    monkeypatch.setattr(pipeline_module.Github_Service, "services_github_token_by_g_id", staticmethod(fake_token))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fake_clone))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen_installation_ids == [9]
    assert seen_clone_tokens == ["ghs_faketoken"]

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed"
    assert body["error_step"] == "cloning"


# 연결 안 했으면 지금까지처럼 토큰 없이 (public 클론, M1~M5 동작 유지)
@pytest.mark.asyncio
async def test_pipeline_clone_without_github_installation_passes_no_token(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    seen_clone_tokens=[]
    def fake_clone(repo_url, branch, dest, on_line=None, token=None):
        seen_clone_tokens.append(token)
        raise RuntimeError("stop-here-test")

    monkeypatch.setattr(pipeline_module.Github_Service, "services_github_token_by_g_id", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fake_clone))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen_clone_tokens == [None]


@pytest.mark.asyncio
async def test_pipeline_resume_from_restarts_when_missing_step(client):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    async with pipeline_module.AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        assert await Deploy_Pipeline.pipeline_resume_from(d_id, deploy) == "cloning"

    await stub_progress(d_id, error_step="building")
    async with pipeline_module.AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        # commit_sha가 없으면 building이라고 적혀 있어도 처음부터 다시 한다
        assert await Deploy_Pipeline.pipeline_resume_from(d_id, deploy) == "cloning"


# 클론에서 실패한 배포는 예전 커밋·이미지가 남아 있어도 클론부터 다시 한다 - 아니면 새 커밋 대신 옛 이미지로 "배포 완료"가 된다
@pytest.mark.asyncio
async def test_pipeline_resume_from_cloning_failure_reclones(client):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, status="failed", error_step="cloning", commit_sha="a" * 40, language="node", support_level="official",
                        app_dir=".", dockerfile="FROM node:18\n", dockerfile_source="template_rule", port=3000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:aaaaaaa", repository_name="deploy-wizard/r-1")

    async with pipeline_module.AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        assert await Deploy_Pipeline.pipeline_resume_from(d_id, deploy) == "cloning"


# 배포의 사양·증설이 Express 생성에 그대로 넘어가고, 처음 running 이 되면(running_since 가 비어 있을 때) running_since 가 채워지며 알림 기록은 비워진다
@pytest.mark.asyncio
async def test_pipeline_passes_spec_and_sets_running_since(client, monkeypatch):
    from datetime import datetime

    d_id=(await client.post("/api/deploys", json={
        "repo_url": "https://github.com/o/r", "cpu": "512", "memory": "1024", "planned_hours": 4,
        "min_tasks": 1, "max_tasks": 3, "scale_metric": "AVERAGE_CPU", "scale_target": 60,
    })).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="deploying", commit_sha="a" * 40, language="python", support_level="official",
                        app_dir=".", dockerfile="FROM python:3.12\n", dockerfile_source="template_rule", port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234", repository_name="deploy-wizard/r-1",
                        plan_notified_at=datetime(2026, 11, 16, 9, 0, 0))

    seen={}

    def fake_create(*args, **kwargs):
        seen["kwargs"]=kwargs
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen["kwargs"]["cpu"] == "512" and seen["kwargs"]["memory"] == "1024"
    assert seen["kwargs"]["scaling"] == {"minTaskCount": 1, "maxTaskCount": 3, "autoScalingMetric": "AVERAGE_CPU", "autoScalingTargetValue": 60}

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running"
    assert body["running_since"] is not None
    assert body["plan_notified_at"] is None


# 사양·증설이 없는 배포는 예전처럼 값을 넘기지 않는다 (증설은 4개가 다 있을 때만)
@pytest.mark.asyncio
async def test_pipeline_without_spec_passes_none(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="deploying", commit_sha="a" * 40, language="python", support_level="official",
                        app_dir=".", dockerfile="FROM python:3.12\n", dockerfile_source="template_rule", port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234", repository_name="deploy-wizard/r-1",
                        min_tasks=1, max_tasks=3)

    seen={}

    def fake_create(*args, **kwargs):
        seen["kwargs"]=kwargs
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen["kwargs"]["cpu"] is None and seen["kwargs"]["memory"] is None and seen["kwargs"]["scaling"] is None


LIVE_FIELDS=dict(status="running", service_arn="arn:svc", service_name="dw-r-1", commit_sha="a" * 40, language="python", support_level="official",
                 app_dir=".", dockerfile="FROM python:3.12\n", dockerfile_source="template_rule", port=8000, health_check_path="/",
                 image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234", repository_name="deploy-wizard/r-1")


# 살아 있는 서비스의 재배포는 running_since·plan_notified_at 을 그대로 둔다 (시간을 이어서 센다)
@pytest.mark.asyncio
async def test_pipeline_redeploy_of_live_service_keeps_running_since(client, monkeypatch):
    from datetime import datetime

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", "planned_hours": 2})).json()["d_id"]
    since, notified=datetime(2026, 11, 16, 9, 0, 0), datetime(2026, 11, 16, 11, 0, 0)
    await stub_progress(d_id, **{**LIVE_FIELDS, "status": "queued"}, running_since=since, plan_notified_at=notified)

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running"
    assert body["running_since"] == since.isoformat() and body["plan_notified_at"] == notified.isoformat()


# 대기는 갱신·생성을 보내기 직전 시각(since)을 받는다 - 직전 배포의 성공을 보고 바로 끝나지 않게
@pytest.mark.asyncio
@pytest.mark.parametrize("service_arn", ["arn:svc", None])
async def test_pipeline_wait_gets_since_taken_before_update_or_create(client, monkeypatch, service_arn):
    from datetime import datetime, timezone

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": service_arn, "status": "queued"})
    sent, waited=[], {}

    def fake_send(*_a, **_kw):
        sent.append(datetime.now(timezone.utc))
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    def fake_wait(session, arn, on_progress=None, since=None):
        waited.update(on_progress=on_progress, since=since)
        return Express_Status(service_arn="arn:svc", endpoint="https://x.example")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(fake_send))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_send))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait", staticmethod(fake_wait))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    assert (await client.get(f"/api/deploys/{d_id}")).json()["status"] == "running"
    assert len(sent) == 1 and waited["on_progress"] is not None
    assert waited["since"] is not None and waited["since"].tzinfo is not None and waited["since"] <= sent[0]


# 멈춘 뒤 다시 켜면(running_since 가 비어 있음) 처음부터 다시 센다 - 시각이 채워지고 알림 기록이 비워진다
@pytest.mark.asyncio
async def test_pipeline_restart_after_stop_resets_running_since(client, monkeypatch):
    from datetime import datetime

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": None, "status": "queued"}, running_since=None,
                        plan_notified_at=datetime(2026, 11, 16, 11, 0, 0))

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc2", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc2", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running" and body["running_since"] is not None and body["plan_notified_at"] is None


# 살아 있는 서비스를 다시 배포하다 실패해도 running_since 를 지우지 않는다
@pytest.mark.asyncio
async def test_pipeline_failed_redeploy_with_service_keeps_running_since(client, monkeypatch):
    from datetime import datetime

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    since=datetime(2026, 11, 16, 9, 0, 0)
    await stub_progress(d_id, **{**LIVE_FIELDS, "status": "queued"}, running_since=since)

    def boom_update(*_a, **_kw):
        raise RuntimeError("update 실패")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(boom_update))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed" and body["running_since"] == since.isoformat()


# 서비스가 없는 실패(떠 있던 적 없음)는 running_since 를 비운다
@pytest.mark.asyncio
async def test_pipeline_failure_without_service_clears_running_since_on_create(client, monkeypatch):
    from datetime import datetime

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": None, "status": "queued"}, running_since=datetime(2026, 11, 16, 9, 0, 0))

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(boom))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed" and body["running_since"] is None


# 멈춘 배포를 다시 켜면(서비스 없음, 이어하기 deploying) 저장된 사양·증설이 그대로 새 서비스 생성에 넘어간다
@pytest.mark.asyncio
async def test_pipeline_start_after_stop_passes_stored_spec_and_scaling(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={
        "repo_url": "https://github.com/o/r", "cpu": "1024", "memory": "2048",
        "min_tasks": 2, "max_tasks": 4, "scale_metric": "REQUEST_COUNT_PER_TARGET", "scale_target": 500,
    })).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": None, "status": "queued"}, running_since=None)

    seen={}

    def fake_create(*args, **kwargs):
        seen["kwargs"]=kwargs
        return Express_Status(service_arn="arn:svc2", service_name="dw-r-1")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc2", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    assert seen["kwargs"]["cpu"] == "1024" and seen["kwargs"]["memory"] == "2048"
    assert seen["kwargs"]["scaling"] == {"minTaskCount": 2, "maxTaskCount": 4, "autoScalingMetric": "REQUEST_COUNT_PER_TARGET", "autoScalingTargetValue": 500}


# 증설 값이 일부만 저장돼 있으면 다시 켤 때도 증설을 보내지 않는다 (사양은 그대로)
@pytest.mark.asyncio
async def test_pipeline_start_after_stop_with_partial_scaling_sends_none(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", "cpu": "512", "memory": "1024"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": None, "status": "queued"}, running_since=None,
                        min_tasks=1, max_tasks=3, scale_metric="AVERAGE_CPU")

    seen={}

    def fake_create(*args, **kwargs):
        seen["kwargs"]=kwargs
        return Express_Status(service_arn="arn:svc2", service_name="dw-r-1")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc2", endpoint="https://x.example")))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local", staticmethod(lambda *a, **kw: None))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    assert seen["kwargs"]["scaling"] is None
    assert seen["kwargs"]["cpu"] == "512" and seen["kwargs"]["memory"] == "1024"


# 배포 행을 새 세션으로 읽는다 (켬 모드에서는 API 조회에 토큰이 필요하다)
async def deploy_row(d_id):
    async with pipeline_module.AsyncSessionLocal() as db:
        return await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)


# 보안 관문 Task 5 - 켬 모드에서 연결이 끊긴 배포는 AWS 를 한 번도 부르지 않고 안내와 함께 failed 가 된다 (클론도 하지 않는다)
@pytest.mark.asyncio
async def test_pipeline_unlinked_fails_without_aws(client, monkeypatch):
    from features.accounts import services as accounts_module
    from features.accounts.services import MESSAGE_AWS_UNLINKED, MESSAGE_SERVER_AWS_DENIED
    from shared.settings import settings

    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="queued", aws_binding="account", aws_account_id=None,
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234",
                        repository_name="deploy-wizard/r-1")

    server_calls=[]
    monkeypatch.setattr(accounts_module, "get_aws_session", lambda: server_calls.append("server") or object())
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda *a, **kw: server_calls.append("assume") or object())
    monkeypatch.setattr(settings, "auth_enabled", True)

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait", staticmethod(fail))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await deploy_row(d_id)
    assert body.status == "failed"
    assert body.error_msg == MESSAGE_AWS_UNLINKED
    assert "연결이 해제됐습니다" in body.error_msg
    assert server_calls == []

    # 서버 계정 배포도 허락이 없는 사용자(여기서는 주인 없음)면 같은 식으로 닫힌다 - 이어서 배포(deploying 부터)여도
    await stub_progress(d_id, status="queued", aws_binding="server", aws_account_id=None)
    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=await deploy_row(d_id)
    assert body.status == "failed" and body.error_msg == MESSAGE_SERVER_AWS_DENIED
    assert server_calls == []


# 빌드 단계에서 실패한 상태를 DB에 채우고, 자가수정 서비스를 감시용으로 바꿔 둔다
async def stub_build_failure(client, monkeypatch, build_error:str):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="failed", error_step="building",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))

    def build(*_a, **_kw):
        raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build", build_error)

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    return d_id


@pytest.mark.asyncio
async def test_pipeline_docker_unreachable_skips_dockerfile_self_fix(client, monkeypatch):
    d_id=await stub_build_failure(client, monkeypatch, "ERROR: failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.")

    fixed=[]

    async def fake_fix(result, output, detect):
        fixed.append(output)
        return result

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_fix", staticmethod(fake_fix))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert fixed == []
    assert body["status"] == "failed"
    assert body["error_step"] == "building"
    assert body["fix_count"] == 0

    logs=(await client.get(f"/api/deploys/{d_id}/logs")).json()
    assert any(log["level"] == "warn" and "Docker 엔진에 연결할 수 없어" in log["message"] for log in logs)
    assert body["explain"]["summary"] == "Docker가 실행 중이 아닙니다."


@pytest.mark.asyncio
async def test_pipeline_ordinary_build_error_still_self_fixes(client, monkeypatch):
    d_id=await stub_build_failure(client, monkeypatch, "ERROR: failed to solve: npm ci did not complete successfully")

    fixed=[]

    async def fake_fix(result, output, detect):
        fixed.append(output)
        return result.model_copy(update={"dockerfile": "FROM python:3.12-slim\n", "source": "llm_fix", "reason": "고침"})

    builds=[]

    def build(*_a, **_kw):
        builds.append(True)
        if len(builds) == 1:
            raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build", "ERROR: failed to solve: npm ci did not complete successfully")
        return ""

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_fix", staticmethod(fake_fix))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(boom))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert len(fixed) == 1
    assert builds == [True, True]
    assert body["fix_count"] == 1
    assert body["error_step"] == "pushing"


# 배포 단계에서 실패하면 앱 컨테이너 로그 꼬리를 읽어 배포 로그와 해설 입력에 붙인다 - 토큰은 가린다 (M5, 2026-12-06 장애 시험 D2·D4)
APP_CRASH_ERROR="배포 실패 (ROLLBACK_FAILED) :No rollback candidate was found to run the rollback."
FAKE_TOKEN="ghp_" + "A1b2C3d4E5" * 4


def stub_deploying_failure(monkeypatch, tail:list[str]):
    seen={"tail_calls": [], "explain": []}

    def fake_wait(*_a, **_kw):
        raise pipeline_module.Express_Error(APP_CRASH_ERROR)

    def fake_tail(session, service_arn, limit=30):
        seen["tail_calls"].append(service_arn)
        return list(tail)

    real_explain=pipeline_module.Explain_Service.services_explain_error

    async def spy_explain(step, error_msg, log_tail=""):
        seen["explain"].append(log_tail)
        return await real_explain(step, error_msg, log_tail)

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait", staticmethod(fake_wait))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_app_log_tail", staticmethod(fake_tail))
    monkeypatch.setattr(pipeline_module.Explain_Service, "services_explain_error", staticmethod(spy_explain))
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("service_arn", ["arn:svc", None])
async def test_pipeline_deploying_failure_attaches_masked_app_log(client, monkeypatch, service_arn):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "service_arn": service_arn, "status": "queued"})
    seen=stub_deploying_failure(monkeypatch, [
        f"token {FAKE_TOKEN}",
        "Error: boom",
        "    at Object.<anonymous> (/app/server.js:2:7)",
    ])

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    logs=(await client.get(f"/api/deploys/{d_id}/logs")).json()
    messages=[log["message"] for log in logs]

    assert seen["tail_calls"] == ["arn:svc"]
    assert body["status"] == "failed" and body["error_step"] == "deploying"
    assert any(log["level"] == "warn" and log["message"] == "앱 로그 (마지막 3줄)" for log in logs)
    assert any(log["level"] == "info" and "/app/server.js:2:7" in log["message"] for log in logs)
    assert "token ****" in messages
    assert all(FAKE_TOKEN not in message for message in messages)

    explain_input=seen["explain"][0]
    assert "/app/server.js:2:7" in explain_input and "token ****" in explain_input
    assert FAKE_TOKEN not in explain_input
    assert body["explain"]["summary"] == "앱이 켜지자마자 종료되어 배포하지 못했습니다."


# 로그 꼬리가 비면(설정 없음·권한 없음) 머리 줄을 남기지 않고 예전처럼 실패만 처리한다
@pytest.mark.asyncio
async def test_pipeline_deploying_failure_without_app_log_adds_no_header(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "status": "queued"})
    seen=stub_deploying_failure(monkeypatch, [])

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    logs=(await client.get(f"/api/deploys/{d_id}/logs")).json()

    assert body["status"] == "failed"
    assert not any(log["message"].startswith("앱 로그") for log in logs)
    assert seen["explain"] == [""]


# 로그 읽기가 예상 밖 오류로 죽어도 원래 배포 오류가 그대로 남는다
@pytest.mark.asyncio
async def test_pipeline_deploying_failure_keeps_error_when_app_log_breaks(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, **{**LIVE_FIELDS, "status": "queued"})
    stub_deploying_failure(monkeypatch, [])

    def broken_tail(*_a, **_kw):
        raise KeyError("logStreamName")

    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_app_log_tail", staticmethod(broken_tail))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed" and body["error_msg"] == APP_CRASH_ERROR


# 멈췄다 다시 켤 때(배포 단계부터) 올려 둔 이미지가 ECR 에서 사라졌으면 레포부터 다시 만든다 (2026-12-06 O4)
@pytest.mark.asyncio
async def test_pipeline_start_from_deploying_reclones_when_ecr_image_gone(client, monkeypatch):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]

    await stub_progress(d_id, status="stopped", commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/",
                        image_uri="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234",
                        repository_name="deploy-wizard/r-1")

    class Cloned(Exception):
        pass

    def clone(*_a, **_kw):
        raise Cloned()

    checked=[]
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(clone))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_registry_has_image",
                        staticmethod(lambda session, repo, tag: checked.append((repo, tag)) or False))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))

    await Deploy_Pipeline.pipeline_run(d_id, 'deploying')

    assert checked == [("deploy-wizard/r-1", "abc1234")]
    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed"
    assert body["error_step"] == "cloning"
