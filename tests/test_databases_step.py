import json
import pytest
import pytest_asyncio
from types import SimpleNamespace

from databases_helpers import Fake_Aws, client_error, calls_of, collector

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.accounts import models as account_models  # noqa: F401 - deploys 의 FK 가 가리키는 표를 create_all 이 알게 한다
from features.deploys.models import Deploy
from features.databases import models as database_models  # noqa: F401 - Base.metadata 가 deploy_databases 를 알게 한다
from features.databases import services as db_module
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need, Database_Unsupported
from features.databases.services import Database_Service, Database_Error, Database_Pending
from features.envvars.scheme import Env_Found
from features.express.services import Express_Service

# DB 준비 단계 - prepare(감지 기록), step(만들기·이어하기), allow_task_sg (가짜 세션, 실제 AWS 호출 없음)

AVAILABLE={"DBInstanceStatus": "available", "Endpoint": {"Address": "db.example.rds.amazonaws.com", "Port": 5432}}


@pytest_asyncio.fixture
async def db():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        yield session


# 배포 한 줄을 만들고 돌려준다
async def make_deploy(db, db_mode=None) -> Deploy:
    deploy=Deploy(repo_url="https://github.com/o/r", db_mode=db_mode)
    db.add(deploy)
    await db.commit()
    return deploy


def found(*names) -> list[Env_Found]:
    return [Env_Found(name=n, required=True, has_default=False, kind="database", source="code", source_hint="a.py:1") for n in names]


URL_NEED=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
PARTS_NEED=Database_Need(engine="postgres", env_style="parts", env_names=["DB_HOST", "DB_USER", "DB_NAME", "DB_PASSWORD"],
                         parts={"host": "DB_HOST", "user": "DB_USER", "name": "DB_NAME", "password": "DB_PASSWORD"})


# 감지된 DB 줄을 직접 넣는다
async def make_row(db, d_id:int, need:Database_Need=URL_NEED, **fields):
    data={"d_id": d_id, "engine": need.engine, "env_style": need.env_style, "env_names": json.dumps(need.env_names),
          "need_json": need.model_dump_json(), "identifier": f"dw-db-{d_id}", "state": "detected"}
    data.update(fields)
    await Database_Crud.crud_database_create(db, data)
    await db.commit()


@pytest.mark.asyncio
async def test_prepare_saves_detected_need_row(db):
    deploy=await make_deploy(db)

    need=await Database_Service.services_database_prepare(db, deploy.d_id, found("DATABASE_URL"), ["psycopg"])

    assert need == URL_NEED
    row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
    assert row.state == "detected" and row.engine == "postgres" and row.env_style == "url"
    assert json.loads(row.env_names) == ["DATABASE_URL"]
    assert Database_Need.model_validate_json(row.need_json) == URL_NEED
    assert row.identifier == f"dw-db-{deploy.d_id}"
    assert row.delete_policy == "snapshot" and row.u_id is None
    assert row.secret_arn is None and row.endpoint is None


@pytest.mark.asyncio
async def test_prepare_keeps_parts_mapping_and_owner(db):
    deploy=await make_deploy(db)
    # 주인은 호출한 쪽이 넘기지 않고 배포 기록에서 읽는다
    deploy.u_id=5
    await db.commit()

    need=await Database_Service.services_database_prepare(
        db, deploy.d_id, found("DB_HOST", "DB_USER", "DB_NAME", "DB_PASSWORD"), ["psycopg2"])

    assert need.env_style == "parts"
    row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
    assert Database_Need.model_validate_json(row.need_json).parts == PARTS_NEED.parts
    assert row.u_id == 5


@pytest.mark.asyncio
async def test_prepare_unsupported_or_none_saves_nothing(db):
    deploy=await make_deploy(db)

    unsupported=await Database_Service.services_database_prepare(db, deploy.d_id, found("DATABASE_URL"), ["pymysql"])
    nothing=await Database_Service.services_database_prepare(db, deploy.d_id, [], ["psycopg"])

    assert isinstance(unsupported, Database_Unsupported) and "MySQL" in unsupported.reason
    assert nothing is None
    assert await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id) is None


@pytest.mark.asyncio
async def test_prepare_again_updates_need_but_keeps_state_and_ids(db):
    deploy=await make_deploy(db)
    await make_row(db, deploy.d_id, PARTS_NEED, state="available", endpoint="e.example", secret_arn="arn:x", delete_policy="keep")

    await Database_Service.services_database_prepare(db, deploy.d_id, found("DATABASE_URL"), ["psycopg"])

    row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
    assert row.env_style == "url" and json.loads(row.env_names) == ["DATABASE_URL"]
    assert row.state == "available" and row.endpoint == "e.example" and row.secret_arn == "arn:x" and row.delete_policy == "keep"


@pytest.mark.asyncio
async def test_step_without_row_or_with_mode_none_returns_empty_without_aws(db):
    plain=await make_deploy(db, db_mode="create")
    none_mode=await make_deploy(db, db_mode="none")
    await make_row(db, none_mode.d_id)
    aws=Fake_Aws()

    assert await Database_Service.services_database_step(db, aws, plain, lambda m: None) == ({}, {}, None)
    assert await Database_Service.services_database_step(db, aws, none_mode, lambda m: None) == ({}, {}, None)
    assert aws.calls == []


@pytest.mark.asyncio
async def test_step_raises_pending_when_mode_unset(db):
    deploy=await make_deploy(db, db_mode=None)
    await make_row(db, deploy.d_id)
    aws=Fake_Aws()

    with pytest.raises(Database_Pending):
        await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    assert aws.calls == []


@pytest.mark.asyncio
async def test_step_creates_url_style_db_and_records_everything(db):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id)
    aws=Fake_Aws()
    aws.statuses=[AVAILABLE]
    messages, progress=collector()

    environment, secrets, network=await Database_Service.services_database_step(db, aws, deploy, progress)

    arn="arn:aws:secretsmanager:ap-northeast-2:1:secret:new"
    assert environment == {} and secrets == {"DATABASE_URL": f"{arn}:url::"} and network is None
    row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
    assert row.state == "available" and row.endpoint == "db.example.rds.amazonaws.com" and row.port == 5432
    assert row.security_group_id == "sg-new" and row.subnet_group_name == f"dw-db-sng-{deploy.d_id}" and row.secret_arn == arn
    # 접속 주소가 비밀에 기록됐다 (비밀번호는 로그에 없다)
    assert "postgresql://appuser:" in json.loads(aws.secret_value)["url"]
    password=json.loads(aws.secret_value)["password"]
    assert messages and not any(password in m for m in messages)
    # read_service_sg 전략은 서비스가 생긴 뒤에 허용한다
    assert calls_of(aws, "authorize_security_group_ingress") == []


@pytest.mark.asyncio
async def test_step_parts_style_puts_password_only_in_secrets(db):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, PARTS_NEED)
    aws=Fake_Aws()
    aws.statuses=[AVAILABLE]

    environment, secrets, _ = await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    assert environment == {"DB_HOST": "db.example.rds.amazonaws.com", "DB_USER": "appuser", "DB_NAME": "appdb"}
    assert secrets == {"DB_PASSWORD": "arn:aws:secretsmanager:ap-northeast-2:1:secret:new:password::"}
    password=json.loads(aws.secret_value)["password"]
    assert password not in json.dumps(environment)


@pytest.mark.asyncio
async def test_step_custom_sg_strategy_returns_network_and_self_allows(db, monkeypatch):
    monkeypatch.setattr(db_module, "DB_NETWORK_STRATEGY", "custom_sg")
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id)
    aws=Fake_Aws()
    aws.statuses=[AVAILABLE]

    _, _, network=await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    assert network == {"securityGroups": ["sg-new"]}
    rule=calls_of(aws, "authorize_security_group_ingress")[0]
    assert rule["GroupId"] == "sg-new" and rule["IpPermissions"][0]["UserIdGroupPairs"] == [{"GroupId": "sg-new"}]


@pytest.mark.asyncio
async def test_step_resume_when_available_skips_aws_and_rebuilds_values(db, monkeypatch):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, PARTS_NEED, state="available", endpoint="h.example", port=5433, security_group_id="sg-9",
                   subnet_group_name="sng", secret_arn="arn:s")
    aws=Fake_Aws()

    environment, secrets, network=await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    assert aws.calls == []
    assert environment == {"DB_HOST": "h.example", "DB_USER": "appuser", "DB_NAME": "appdb"}
    assert secrets == {"DB_PASSWORD": "arn:s:password::"} and network is None

    monkeypatch.setattr(db_module, "DB_NETWORK_STRATEGY", "custom_sg")
    assert (await Database_Service.services_database_step(db, aws, deploy, lambda m: None))[2] == {"securityGroups": ["sg-9"]}
    assert aws.calls == []


@pytest.mark.asyncio
async def test_step_failure_marks_failed_keeps_ids_and_reraises(db):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id)
    aws=Fake_Aws(fail={"create_db_instance": client_error("InternalFailure", "boom")})

    with pytest.raises(Database_Error):
        await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
    assert row.state == "failed"
    assert row.security_group_id == "sg-new" and row.subnet_group_name == f"dw-db-sng-{deploy.d_id}"
    assert row.secret_arn == "arn:aws:secretsmanager:ap-northeast-2:1:secret:new"
    # 아무것도 지우지 않는다
    assert not [c for c in aws.calls if c[1].startswith("delete_")]

    # 다시 하면 이어서 만든다
    aws2=Fake_Aws()
    aws2.statuses=[AVAILABLE]
    await Database_Service.services_database_step(db, aws2, deploy, lambda m: None)
    assert (await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)).state == "available"


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["snapshotted", "restoring", "deleting", "deleted"])
async def test_step_refuses_to_create_over_other_states(db, state):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, state=state)
    aws=Fake_Aws()

    with pytest.raises(Database_Error):
        await Database_Service.services_database_step(db, aws, deploy, lambda m: None)

    assert aws.calls == []


@pytest.mark.asyncio
async def test_allow_task_sg_authorizes_each_task_group(db, monkeypatch):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, state="available", security_group_id="sg-db", port=5432)
    aws=Fake_Aws()
    monkeypatch.setattr(Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t1", "sg-t2"]))

    count=await Database_Service.services_database_allow_task_sg(db, aws, deploy, "arn:svc", lambda m: None)

    assert count == 2
    rules=calls_of(aws, "authorize_security_group_ingress")
    assert [(r["GroupId"], r["IpPermissions"][0]["UserIdGroupPairs"][0]["GroupId"]) for r in rules] == [("sg-db", "sg-t1"), ("sg-db", "sg-t2")]


@pytest.mark.asyncio
async def test_allow_task_sg_warns_when_none_readable_and_does_not_fail(db, monkeypatch):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, state="available", security_group_id="sg-db")
    aws=Fake_Aws()
    monkeypatch.setattr(Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: []))
    lines=[]
    sleeps=[]

    async def sleeper(seconds):
        sleeps.append(seconds)

    assert await Database_Service.services_database_allow_task_sg(
        db, aws, deploy, "arn:svc", lambda m, level="info": lines.append((level, m)), sleeper) == 0

    # 여섯 번 읽어 보고(사이에 다섯 번 쉼) 그래도 없으면 경고만 남긴다
    assert len(sleeps) == db_module.DB_TASK_SG_TRIES - 1 and set(sleeps) == {settings.deploy_poll_seconds}
    assert aws.calls == []
    assert any(level == "warn" and "작업 보안그룹을 읽지 못해 DB 접속 허용을 못 했어요" in m for level, m in lines)
    assert (await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)).state == "available"


@pytest.mark.asyncio
async def test_allow_task_sg_is_noop_for_other_modes_and_strategies(db, monkeypatch):
    plain=await make_deploy(db, db_mode="none")
    await make_row(db, plain.d_id, state="available", security_group_id="sg-db")
    created=await make_deploy(db, db_mode="create")
    await make_row(db, created.d_id, state="available", security_group_id="sg-db2")
    aws=Fake_Aws()
    monkeypatch.setattr(Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: ["sg-t"]))

    assert await Database_Service.services_database_allow_task_sg(db, aws, plain, "arn:svc", lambda m: None) == 0
    monkeypatch.setattr(db_module, "DB_NETWORK_STRATEGY", "custom_sg")
    assert await Database_Service.services_database_allow_task_sg(db, aws, created, "arn:svc", lambda m: None) == 0
    assert aws.calls == []


@pytest.mark.asyncio
async def test_allow_task_sg_rereads_until_groups_appear(db, monkeypatch):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, state="available", security_group_id="sg-db")
    aws=Fake_Aws()
    answers=[[], [], ["sg-t1"]]
    monkeypatch.setattr(Express_Service, "services_express_task_security_groups", staticmethod(lambda s, arn: answers.pop(0)))
    sleeps=[]

    async def sleeper(seconds):
        sleeps.append(seconds)

    count=await Database_Service.services_database_allow_task_sg(db, aws, deploy, "arn:svc", lambda m, level="info": None, sleeper)

    assert count == 1 and len(sleeps) == 2
    assert [r["GroupId"] for r in calls_of(aws, "authorize_security_group_ingress")] == ["sg-db"]


@pytest.mark.asyncio
async def test_runtime_values_are_read_only_references_for_available_db(db):
    deploy=await make_deploy(db, db_mode="create")
    await make_row(db, deploy.d_id, PARTS_NEED, state="available", endpoint="h.example", port=5433, secret_arn="arn:s")

    environment, secrets=await Database_Service.services_database_runtime_values(db, deploy)

    assert environment == {"DB_HOST": "h.example", "DB_USER": "appuser", "DB_NAME": "appdb"}
    assert secrets == {"DB_PASSWORD": "arn:s:password::"}


@pytest.mark.asyncio
@pytest.mark.parametrize("db_mode,state", [("create", "creating"), ("create", "failed"), ("create", "snapshotted"), ("none", "available"), (None, "available")])
async def test_runtime_values_empty_unless_available_and_created(db, db_mode, state):
    deploy=await make_deploy(db, db_mode=db_mode)
    await make_row(db, deploy.d_id, state=state, endpoint="h.example", secret_arn="arn:s")

    assert await Database_Service.services_database_runtime_values(db, deploy) == ({}, {})


@pytest.mark.asyncio
async def test_runtime_values_empty_without_row(db):
    deploy=await make_deploy(db, db_mode="create")

    assert await Database_Service.services_database_runtime_values(db, deploy) == ({}, {})


def test_merge_environment_drops_user_values_the_db_fills():
    merged, dropped=Database_Service.services_database_merge_environment(
        {"LOG_LEVEL": "info", "DATABASE_URL": "postgres://manual", "DB_HOST": "old"}, {"DB_HOST": "new"}, {"DATABASE_URL": "arn:s:url::"})

    assert merged["LOG_LEVEL"] == "info" and merged["DB_HOST"] == "new" and "DATABASE_URL" not in merged
    assert sorted(dropped) == ["DATABASE_URL", "DB_HOST"]
    assert Database_Service.services_database_merge_environment({}, {}, {}) == (None, [])
    assert Database_Service.services_database_merge_environment({"A": "1"}, {}, {}) == ({"A": "1"}, [])

