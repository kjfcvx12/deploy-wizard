import json
import pytest

from shared.database import AsyncSessionLocal

from features.databases import models as database_models  # noqa: F401 - Base.metadata 가 deploy_databases 를 알게 한다
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need
from features.databases.services import DB_SSL_ENVIRONMENT
from features.deploys.crud import Deploy_Crud
from features.envvars.scheme import Env_Found, Env_Update
from features.envvars.services import Env_Service
from features.incidents.recovery import Recovery_Service

from recovery_helpers import (db, notified, aws_session, Fakes, make_deploy, make_incident, fresh_incident, actions_of,
                              CUR_IMAGE, PREV_IMAGE)

pytestmark=pytest.mark.usefixtures("aws_session")

# 자동 복구(재시작·되돌리기)의 갱신도 DB 환경변수·비밀 참조를 다시 보낸다 - 갱신이 primaryContainer 를 통째로 바꾸기 때문 (가짜 갱신기, 실제 AWS 호출 없음)

SECRET_ARN="arn:aws:secretsmanager:ap-northeast-2:1:secret:new"
URL_NEED=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
PARTS_NEED=Database_Need(engine="postgres", env_style="parts", env_names=["DB_HOST", "DB_USER", "DB_NAME", "DB_PASSWORD"],
                         parts={"host": "DB_HOST", "user": "DB_USER", "name": "DB_NAME", "password": "DB_PASSWORD"})


# DB 줄과 db_mode 를 붙인다
async def attach_db(db, d_id:int, need:Database_Need=URL_NEED, db_mode="create", **fields):
    await Deploy_Crud.crud_deploy_update(db, d_id, {"db_mode": db_mode})
    data={"d_id": d_id, "engine": "postgres", "env_style": need.env_style, "env_names": json.dumps(need.env_names),
          "need_json": need.model_dump_json(), "identifier": f"dw-db-{d_id}", "state": "available",
          "endpoint": "db.example.rds.amazonaws.com", "port": 5432, "secret_arn": SECRET_ARN}
    data.update(fields)
    await Database_Crud.crud_database_create(db, data)
    await db.commit()


# 사용자가 넣은 일반 환경변수 하나
async def set_user_env(d_id:int, name:str, value:str):
    async with AsyncSessionLocal() as session:
        await Env_Service.services_env_save_found(session, d_id, [Env_Found(name=name, required=False, has_default=True, kind="config", source="code")])
    async with AsyncSessionLocal() as session:
        await Env_Service.services_env_update(session, d_id, name, Env_Update(value=value))


@pytest.mark.asyncio
async def test_recovery_restart_resends_db_secrets_and_environment_url_style(db, notified):
    d_id=await make_deploy(db)
    await attach_db(db, d_id)
    await set_user_env(d_id, "LOG_LEVEL", "info")
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))

    await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert (await fresh_incident(i_id)).status == 'resolved'
    assert fakes.updates[0][2] == CUR_IMAGE and fakes.updates[0][5] == {**DB_SSL_ENVIRONMENT, "LOG_LEVEL": "info"}
    assert fakes.update_secrets == [{"DATABASE_URL": f"{SECRET_ARN}:url::"}]


@pytest.mark.asyncio
async def test_recovery_restart_resends_db_parts_environment_and_password_reference(db, notified):
    d_id=await make_deploy(db)
    await attach_db(db, d_id, PARTS_NEED)
    # 사용자가 DB 변수와 같은 이름에 넣은 값은 DB 값이 이긴다
    await set_user_env(d_id, "DB_HOST", "stale.example")
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))

    await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert fakes.updates[0][5] == {**DB_SSL_ENVIRONMENT, "DB_HOST": "db.example.rds.amazonaws.com", "DB_USER": "appuser", "DB_NAME": "appdb"}
    assert fakes.update_secrets == [{"DB_PASSWORD": f"{SECRET_ARN}:password::"}]


@pytest.mark.asyncio
async def test_recovery_rollback_resends_db_secrets_too(db, notified):
    d_id=await make_deploy(db)
    await attach_db(db, d_id)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(PREV_IMAGE,))

    await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert await actions_of(i_id) == [('restart', 'failed'), ('rollback', 'ok')]
    assert [update[2] for update in fakes.updates] == [CUR_IMAGE, PREV_IMAGE]
    assert fakes.update_secrets == [{"DATABASE_URL": f"{SECRET_ARN}:url::"}] * 2


@pytest.mark.asyncio
async def test_recovery_without_db_row_sends_exactly_what_it_sent_before(db, notified):
    d_id=await make_deploy(db)
    await set_user_env(d_id, "LOG_LEVEL", "info")
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))

    await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert fakes.updates[0][5] == {"LOG_LEVEL": "info"}
    assert fakes.update_secrets == [None]


@pytest.mark.asyncio
@pytest.mark.parametrize("db_mode,state", [(None, "available"), ("none", "available"), ("create", "failed"), ("create", "snapshotted")])
async def test_recovery_sends_no_db_values_unless_available_and_chosen(db, notified, db_mode, state):
    d_id=await make_deploy(db)
    await attach_db(db, d_id, db_mode=db_mode, state=state)
    i_id=await make_incident(db, d_id)
    fakes=Fakes(healthy_images=(CUR_IMAGE,))

    await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert fakes.updates[0][5] is None
    assert fakes.update_secrets == [None]
