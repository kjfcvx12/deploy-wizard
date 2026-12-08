import json
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from databases_helpers import Fake_Aws

from shared.database import Base, async_engine, AsyncSessionLocal

# create_all 이 모든 표를 알도록 모델을 불러 둔다
from features.accounts import models as account_models  # noqa: F401
from features.envvars import models as envvar_models  # noqa: F401
from features.databases import models as database_models  # noqa: F401
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need
from features.databases.services import Database_Service, DB_SSL_ENVIRONMENT
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys import pipeline as pipeline_module
from features.deploys.crud import Deploy_Crud
from features.envvars.scheme import Env_Found
from features.express.services import Express_Service
from features.express.scheme import Express_Status
from features.repos.scheme import Repo_Detect
from features.dockerfiles.scheme import Dockerfile_Result

# 파이프라인의 provisioning_db 단계 - pushing 과 deploying 사이, 입력 대기, 건너뛰기, 이어하기, 로그에 비밀 없음 (가짜 경계, 실제 AWS·Docker 없음)

IMAGE_URI="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234"
SECRET_ARN="arn:aws:secretsmanager:ap-northeast-2:1:secret:new"
URL_NEED=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
AVAILABLE={"DBInstanceStatus": "available", "Endpoint": {"Address": "db.example.rds.amazonaws.com", "Port": 5432}}


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: True))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def make_deploy(client) -> int:
    return (await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]


# 배포의 열을 직접 바꾼다
async def set_deploy(d_id:int, **fields):
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, fields)
        await db.commit()


# 이전 실행이 남긴 값을 채운다 - 이미지를 올린 뒤부터 이어서 돌릴 수 있는 상태
async def set_built(d_id:int, **fields):
    values=dict(commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                dockerfile="FROM python:3.12\n", dockerfile_source="template_rule", port=8000,
                health_check_path="/", image_uri=IMAGE_URI, repository_name="deploy-wizard/r-1")
    values.update(fields)
    await set_deploy(d_id, **values)


# 감지된 DB 줄을 직접 넣는다
async def make_row(d_id:int, need:Database_Need=URL_NEED, **fields):
    data={"d_id": d_id, "engine": need.engine, "env_style": need.env_style, "env_names": json.dumps(need.env_names),
          "need_json": need.model_dump_json(), "identifier": f"dw-db-{d_id}", "state": "detected"}
    data.update(fields)
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_create(db, data)
        await db.commit()


async def get_logs(d_id:int) -> list:
    async with AsyncSessionLocal() as db:
        return await Deploy_Crud.crud_deploy_log_get_after(db, d_id, 0)


async def get_status(client, d_id:int) -> dict:
    return (await client.get(f"/api/deploys/{d_id}")).json()


async def fake_build_session(db, aws_account_id, cleanup=False):
    return object()


async def _async_result(value):
    return value


# AWS·Docker·git 경계를 막는다. 호출 순서와 인자를 모아 돌려준다
def stub_boundaries(monkeypatch, found:list[Env_Found]|None=None, hints:list[str]|None=None, session=None) -> dict:
    calls={"order": [], "create": [], "update": [], "remove_local": []}

    def fake_create(*a, **kw):
        calls["order"].append("create")
        calls["create"].append(kw)
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    def fake_update(*a, **kw):
        calls["order"].append("update")
        calls["update"].append(kw)

    def fake_push(*a, **kw):
        calls["order"].append("push")
        return IMAGE_URI

    def fake_wait(*a, **kw):
        calls["order"].append("wait")
        return Express_Status(service_arn="arn:svc", endpoint="https://x.example")

    async def fake_analyze(app_path):
        return list(found or [])

    async def fake_build_session_for_test(db, aws_account_id, cleanup=False):
        return session if session is not None else object()

    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(lambda *a, **kw: "a" * 40))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_detect",
                        staticmethod(lambda p: Repo_Detect(language="python", support_level="official", app_dir=".", manifest="requirements.txt")))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_normalize", staticmethod(lambda p: []))
    monkeypatch.setattr(pipeline_module.Env_Service, "services_env_analyze", staticmethod(fake_analyze))
    monkeypatch.setattr(pipeline_module.Database_Service, "services_database_hints", staticmethod(lambda p: list(hints or [])))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_generate",
                        staticmethod(lambda *a, **kw: _async_result(Dockerfile_Result(dockerfile="FROM python:3.12\n", port=8000, source="template_rule"))))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_push", staticmethod(fake_push))
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_remove_local",
                        staticmethod(lambda *a, **kw: calls["remove_local"].append(True)))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session_for_test))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(fake_create))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update", staticmethod(fake_update))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait", staticmethod(fake_wait))
    return calls


DB_FOUND=[Env_Found(name="DATABASE_URL", required=True, has_default=False, kind="database", source="code", source_hint="app.py:1")]


@pytest.mark.asyncio
async def test_pipeline_pauses_needs_input_when_db_mode_unset(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await get_status(client, d_id)
    assert body["status"] == "needs_input"
    assert body["error_msg"] is None and body["error_step"] is None
    # 이미지는 푸시했고, 서비스는 만들지 않았고, 이미지는 그대로 남긴다
    assert calls["order"] == ["push"] and calls["remove_local"] == []

    logs=await get_logs(d_id)
    assert any(l.level == "info" and "PostgreSQL을 쓰는 앱으로 보여요" in l.message for l in logs)
    waiting=[l for l in logs if l.level == "warn" and l.message.startswith("DB를 만들까요?")]
    assert waiting and waiting[0].step == "provisioning_db"
    async with AsyncSessionLocal() as db:
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
    assert row.state == "detected" and row.endpoint is None


@pytest.mark.asyncio
async def test_pipeline_runs_provisioning_db_between_pushing_and_deploying(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])
    await set_deploy(d_id, db_mode="create")
    seen_network=[]

    async def fake_step(db, session, deploy, buffer_add, info=None):
        calls["order"].append("db_step")
        return {"DB_HOST": "h.example"}, {"DATABASE_URL": f"{SECRET_ARN}:url::"}, {"securityGroups": ["sg-1"]}

    async def fake_allow(db, session, deploy, service_arn, buffer_add):
        calls["order"].append(f"allow:{service_arn}")
        seen_network.append(service_arn)
        return 1

    monkeypatch.setattr(Database_Service, "services_database_step", staticmethod(fake_step))
    monkeypatch.setattr(Database_Service, "services_database_allow_task_sg", staticmethod(fake_allow))

    await Deploy_Pipeline.pipeline_run(d_id)

    # 푸시 -> DB 준비 -> 서비스 만들기 -> 작업 보안그룹 허용 -> 대기 (허용은 대기보다 앞 - 롤아웃 중에도 앱이 DB 에 닿게)
    assert calls["order"] == ["push", "db_step", "create", "allow:arn:svc", "wait"]
    sent=calls["create"][0]
    assert sent["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    assert sent["network"] == {"securityGroups": ["sg-1"]}
    assert sent["environment"]["DB_HOST"] == "h.example" and sent["environment"]["PGSSLMODE"] == "verify-full"
    body=await get_status(client, d_id)
    assert body["status"] == "running" and body["endpoint"] == "https://x.example"

    logs=await get_logs(d_id)
    assert any(l.step == "provisioning_db" and l.level == "cmd" and l.message == "DB를 준비합니다" for l in logs)


@pytest.mark.asyncio
async def test_pipeline_db_values_replace_user_env_of_same_name_and_merge_the_rest(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch)
    await set_built(d_id, status="queued", db_mode="create")
    await make_row(d_id)
    from features.envvars.scheme import Env_Update
    from features.envvars.services import Env_Service

    # 사용자가 DB 변수와 같은 이름에도 값을 넣어 두었다
    async with AsyncSessionLocal() as db:
        await Env_Service.services_env_save_found(db, d_id, [
            Env_Found(name="LOG_LEVEL", required=False, has_default=True, kind="config", source="code"),
            Env_Found(name="DATABASE_URL", required=True, has_default=False, kind="config", source="code")])
    async with AsyncSessionLocal() as db:
        await Env_Service.services_env_update(db, d_id, "LOG_LEVEL", Env_Update(value="info"))
        await Env_Service.services_env_update(db, d_id, "DATABASE_URL", Env_Update(value="postgres://manual"))

    async def fake_step(db, session, deploy, buffer_add, info=None):
        return {"DB_HOST": "h.example"}, {"DATABASE_URL": f"{SECRET_ARN}:url::"}, None

    monkeypatch.setattr(Database_Service, "services_database_step", staticmethod(fake_step))
    monkeypatch.setattr(Database_Service, "services_database_allow_task_sg", staticmethod(lambda *a, **kw: _async_result(0)))

    await Deploy_Pipeline.pipeline_run(d_id, "provisioning_db")

    # 같은 이름을 environment 와 secrets 에 같이 보내면 안 된다 - DB 비밀 참조가 이긴다. 버린 값은 이름만 로그에 남긴다
    logs=await get_logs(d_id)
    assert any(l.level == "info" and l.message == "DATABASE_URL은 DB 값으로 채웁니다 (입력한 값은 쓰지 않아요)" for l in logs)
    assert not any("postgres://manual" in l.message for l in logs)
    sent=calls["create"][0]
    assert sent["environment"] == {**DB_SSL_ENVIRONMENT, "LOG_LEVEL": "info", "DB_HOST": "h.example"}
    assert sent["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    assert (await get_status(client, d_id))["status"] == "running"


@pytest.mark.asyncio
async def test_pipeline_db_names_do_not_block_on_pending_env(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])
    await set_deploy(d_id, db_mode="create")

    async def fake_step(db, session, deploy, buffer_add, info=None):
        return {}, {"DATABASE_URL": f"{SECRET_ARN}:url::"}, None

    monkeypatch.setattr(Database_Service, "services_database_step", staticmethod(fake_step))
    monkeypatch.setattr(Database_Service, "services_database_allow_task_sg", staticmethod(lambda *a, **kw: _async_result(0)))

    await Deploy_Pipeline.pipeline_run(d_id)

    # DATABASE_URL 은 필수인데 값이 비어 있지만 DB 가 채우므로 입력 대기로 멈추지 않는다
    assert (await get_status(client, d_id))["status"] == "running"
    assert len(calls["create"]) == 1


@pytest.mark.asyncio
async def test_pipeline_skips_db_when_mode_none(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, [Env_Found(name="DATABASE_URL", required=False, has_default=True, kind="database", source="code")], ["psycopg"])
    await set_deploy(d_id, db_mode="none")

    await Deploy_Pipeline.pipeline_run(d_id)

    # AWS 세션이 object() 라 DB 호출이 있었다면 여기서 실패한다
    body=await get_status(client, d_id)
    assert body["status"] == "running"
    sent=calls["create"][0]
    assert sent.get("secrets") is None and sent.get("network") is None and sent["environment"] is None
    assert calls["order"] == ["push", "create", "wait"]
    logs=await get_logs(d_id)
    assert not any(l.step == "provisioning_db" for l in logs)


@pytest.mark.asyncio
@pytest.mark.parametrize("start", ["provisioning_db", "deploying"])
async def test_resume_skips_provisioning_when_available(client, monkeypatch, start):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch)
    await set_built(d_id, status="queued", db_mode="create")
    await make_row(d_id, state="available", endpoint="db.example.rds.amazonaws.com", port=5432, security_group_id="sg-db",
                   subnet_group_name="sng", secret_arn=SECRET_ARN)
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))
    allowed=[]
    monkeypatch.setattr(Database_Service, "services_database_allow_from", staticmethod(lambda session, db_sg, src, port=5432: allowed.append((db_sg, src))))
    monkeypatch.setattr(Database_Service, "services_database_provision", staticmethod(lambda *a, **kw: pytest.fail("이미 만든 DB 를 다시 만들면 안 된다")))

    await Deploy_Pipeline.pipeline_run(d_id, start)

    assert calls["create"][0]["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    assert allowed == [("sg-db", "sg-t")]
    assert (await get_status(client, d_id))["status"] == "running"
    logs=await get_logs(d_id)
    assert any("이미 만든 DB를 그대로 씁니다" in l.message for l in logs)
    # DB 준비부터 이어 하면 단계를 알리고, 배포부터 이어 하면 알리지 않는다 (둘 다 만들기는 건너뛴다)
    assert any(l.message == "DB를 준비합니다" for l in logs) == (start == "provisioning_db")


@pytest.mark.asyncio
async def test_redeploy_resends_secrets_with_environment(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch)
    await set_built(d_id, status="queued", db_mode="create", service_arn="arn:svc")
    await make_row(d_id, state="available", endpoint="db.example.rds.amazonaws.com", port=5432, security_group_id="sg-db", secret_arn=SECRET_ARN)
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))
    allowed=[]
    monkeypatch.setattr(Database_Service, "services_database_allow_from", staticmethod(lambda session, db_sg, src, port=5432: allowed.append((db_sg, src))))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    assert calls["create"] == [] and len(calls["update"]) == 1
    assert calls["update"][0]["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    # 갱신 경로에서도 작업 보안그룹 허용을 다시 건다 (이전 시도가 서비스만 만들고 멈췄을 수 있다)
    assert allowed == [("sg-db", "sg-t")]
    assert (await get_status(client, d_id))["status"] == "running"


@pytest.mark.asyncio
async def test_pipeline_unsupported_engine_logs_warn_and_continues(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, [Env_Found(name="DATABASE_URL", required=False, has_default=True, kind="database", source="code")], ["pymysql"])

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await get_status(client, d_id)
    assert body["status"] == "running"
    assert calls["order"] == ["push", "create", "wait"]
    logs=await get_logs(d_id)
    assert any(l.level == "warn" and "MySQL" in l.message and l.step == "analyzing" for l in logs)
    async with AsyncSessionLocal() as db:
        assert await Database_Crud.crud_database_get_by_d_id(db, d_id) is None


@pytest.mark.asyncio
async def test_pipeline_db_failure_fails_step_with_korean_message_and_keeps_resources(client, monkeypatch):
    d_id=await make_deploy(client)
    from databases_helpers import client_error

    aws=Fake_Aws(fail={"create_db_instance": client_error("AccessDeniedException", "denied")})
    stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"], session=aws)
    await set_deploy(d_id, db_mode="create")

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await get_status(client, d_id)
    assert body["status"] == "failed" and body["error_step"] == "provisioning_db"
    assert "스택 업데이트" in body["error_msg"]
    assert "스택 업데이트" in json.dumps(body["explain"], ensure_ascii=False)
    assert not [c for c in aws.calls if c[1].startswith("delete_")]
    async with AsyncSessionLocal() as db:
        assert (await Database_Crud.crud_database_get_by_d_id(db, d_id)).state == "failed"


@pytest.mark.asyncio
async def test_deploy_log_has_no_secret_values(client, monkeypatch):
    d_id=await make_deploy(client)
    aws=Fake_Aws()
    aws.statuses=[AVAILABLE]
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"], session=aws)
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))
    await set_deploy(d_id, db_mode="create")

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await get_status(client, d_id))["status"] == "running"
    stored=json.loads(aws.secret_value)
    password=stored["password"]
    assert len(password) >= 24 and stored["url"].startswith("postgresql://appuser:")
    # 서비스에는 값이 아니라 비밀 참조만 간다
    assert calls["create"][0]["secrets"] == {"DATABASE_URL": f"{SECRET_ARN}:url::"}
    assert password not in json.dumps(calls["create"][0], default=str)

    logs=await get_logs(d_id)
    assert logs
    assert not any(password in l.message or stored["url"] in l.message for l in logs)

    async with AsyncSessionLocal() as db:
        deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
    haystack=json.dumps({k: str(v) for k, v in {**deploy.__dict__, **row.__dict__}.items() if not k.startswith("_")}, ensure_ascii=False)
    assert password not in haystack


# 만들 DB 가 있는데(available 아님) 배포부터 이어 해도 DB 단계를 알리고 만든다 - 'deploying' 아래서 몰래 만들지 않는다
@pytest.mark.asyncio
async def test_resume_at_deploying_announces_step_when_db_is_not_available(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch)
    await set_built(d_id, status="queued", db_mode="create")
    await make_row(d_id, state="failed")

    async def fake_step(db, session, deploy, buffer_add, info=None):
        calls["order"].append("db_step")
        return {}, {"DATABASE_URL": f"{SECRET_ARN}:url::"}, None

    monkeypatch.setattr(Database_Service, "services_database_step", staticmethod(fake_step))
    monkeypatch.setattr(Database_Service, "services_database_allow_task_sg", staticmethod(lambda *a, **kw: _async_result(0)))

    await Deploy_Pipeline.pipeline_run(d_id, "deploying")

    logs=await get_logs(d_id)
    assert any(l.step == "provisioning_db" and l.level == "cmd" and l.message == "DB를 준비합니다" for l in logs)
    assert calls["order"][:2] == ["db_step", "create"]
    assert (await get_status(client, d_id))["status"] == "running"



# ---- 템플릿 v6 관문 - 연결된 계정의 스택이 옛 버전이면 DB 를 만들기 전에 provisioning_db 에서 한국어로 멈춘다 ----

OUTDATED_MESSAGE="이 계정은 DB 권한이 없는 옛 템플릿(v5)이에요. [스택 업데이트] 후 다시 시도하세요 (설정 > 계정 연결 > 스택 업데이트)"


# 관문을 가짜로 바꾼다 - 호출 기록을 돌려준다. outdated 면 옛 템플릿 오류를 낸다
def stub_template_gate(monkeypatch, outdated:bool) -> list:
    from features.accounts.services import Aws_Template_Outdated

    asked=[]

    async def fake_gate(db, session, aws_account_id):
        asked.append(aws_account_id)
        if outdated:
            raise Aws_Template_Outdated(OUTDATED_MESSAGE)

    async def fake_role_arns(db, aws_account_id):
        return None

    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_assert_db_template", staticmethod(fake_gate))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_role_arns", staticmethod(fake_role_arns))
    return asked


@pytest.mark.asyncio
async def test_db_feature_blocked_with_korean_message_on_v5_account(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])
    await set_deploy(d_id, db_mode="create", aws_account_id=77)
    asked=stub_template_gate(monkeypatch, outdated=True)
    stepped=[]

    async def fake_step(db, session, deploy, buffer_add, info=None):
        stepped.append(True)
        return {}, {}, None

    monkeypatch.setattr(Database_Service, "services_database_step", staticmethod(fake_step))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await get_status(client, d_id)
    assert body["status"] == "failed" and body["error_step"] == "provisioning_db"
    assert body["error_msg"] == OUTDATED_MESSAGE
    assert asked == [77] and stepped == []
    # 이미지는 올렸고 서비스는 만들지 않았다 - [스택 업데이트] 뒤 [다시 배포]가 DB 준비 단계부터 이어서 한다
    assert calls["order"] == ["push"]
    # 해설은 고칠 곳(스택 업데이트)을 알려 준다
    assert "스택 업데이트" in json.dumps(body["explain"], ensure_ascii=False)


@pytest.mark.asyncio
async def test_non_db_deploy_on_v5_account_still_runs(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch)
    await set_deploy(d_id, aws_account_id=77)
    asked=stub_template_gate(monkeypatch, outdated=True)

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await get_status(client, d_id))["status"] == "running"
    assert asked == [] and calls["order"] == ["push", "create", "wait"]


@pytest.mark.asyncio
async def test_db_mode_none_on_v5_account_skips_gate(client, monkeypatch):
    d_id=await make_deploy(client)
    stub_boundaries(monkeypatch, [Env_Found(name="DATABASE_URL", required=False, has_default=True, kind="database", source="code")], ["psycopg"])
    await set_deploy(d_id, db_mode="none", aws_account_id=77)
    asked=stub_template_gate(monkeypatch, outdated=True)

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await get_status(client, d_id))["status"] == "running"
    assert asked == []


# v5 계정에서 DB 가 감지됐고 아직 고르지 않았다 - "DB를 만들까요?" 로 묻지 않고 같은 한국어 문구로 provisioning_db 에서 실패한다
@pytest.mark.asyncio
async def test_v5_account_with_detected_db_fails_instead_of_asking(client, monkeypatch):
    d_id=await make_deploy(client)
    calls=stub_boundaries(monkeypatch, DB_FOUND, ["psycopg"])
    await set_deploy(d_id, aws_account_id=77)
    asked=stub_template_gate(monkeypatch, outdated=True)

    await Deploy_Pipeline.pipeline_run(d_id)

    body=await get_status(client, d_id)
    assert body["status"] == "failed" and body["error_step"] == "provisioning_db" and body["error_msg"] == OUTDATED_MESSAGE
    assert asked == [77] and calls["order"] == ["push"]
    assert not any(l.message.startswith("DB를 만들까요?") for l in await get_logs(d_id))


# DB 를 쓰는 앱의 이미지에는 인증서를 넣고, 만들지 않기를 골랐거나 DB 가 없으면 넣지 않는다
@pytest.mark.asyncio
@pytest.mark.parametrize("found, hints, db_mode, wants_cert", [
    (DB_FOUND, ["psycopg"], None, True),
    (DB_FOUND, ["psycopg"], "none", False),
    ([], [], None, False),
])
async def test_pipeline_build_adds_db_cert_only_for_db_apps(client, monkeypatch, found, hints, db_mode, wants_cert):
    d_id=await make_deploy(client)
    stub_boundaries(monkeypatch, found, hints)
    if db_mode:
        await set_deploy(d_id, db_mode=db_mode)
    built=[]
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image",
                        staticmethod(lambda *a, **kw: built.append(kw.get("extra_instruction"))))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert built == [Database_Service.services_database_ca_instruction() if wants_cert else None]
