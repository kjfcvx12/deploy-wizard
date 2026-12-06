import pytest
import pytest_asyncio
from pydantic import ValidationError

from shared.database import Base, async_engine, AsyncSessionLocal

from features.deploys.models import Deploy
from features.databases import models as database_models  # noqa: F401 - Base.metadata 가 deploy_databases 를 알게 한다
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Record, Database_Read, Database_Choice
from features.deploys.pipeline import PROGRESS_STATUSES, STEP_ORDER, STEP_LABELS, Deploy_Pipeline
from features.deploys.crud import Deploy_Crud


@pytest_asyncio.fixture
async def db():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        yield session


# 배포 한 줄을 만들고 d_id 를 돌려준다
async def make_deploy(db) -> int:
    deploy=Deploy(repo_url="https://github.com/o/r")
    db.add(deploy)
    await db.commit()
    return deploy.d_id


@pytest.mark.asyncio
async def test_deploy_database_roundtrip(db):
    d_id=await make_deploy(db)

    assert await Database_Crud.crud_database_get_by_d_id(db, d_id) is None

    created=await Database_Crud.crud_database_create(db, {"d_id": d_id, "engine": "postgres", "env_style": "url",
                                                         "env_names": '["DATABASE_URL"]', "identifier": f"dw-{d_id}-db", "state": "detected"})
    await db.commit()

    found=await Database_Crud.crud_database_get_by_d_id(db, d_id)
    assert found.d_db_id == created.d_db_id
    assert found.state == "detected" and found.delete_policy == "snapshot"
    assert found.endpoint is None and found.port is None and found.secret_arn is None

    updated=await Database_Crud.crud_database_update(db, d_id, {"state": "available", "endpoint": "x.rds.amazonaws.com", "port": 5432})
    await db.commit()
    assert updated.state == "available" and updated.port == 5432
    assert (await Database_Crud.crud_database_get_by_d_id(db, d_id)).endpoint == "x.rds.amazonaws.com"

    # 없는 배포는 None
    assert await Database_Crud.crud_database_update(db, d_id + 99, {"state": "failed"}) is None


@pytest.mark.asyncio
async def test_deploy_database_d_id_is_unique(db):
    from sqlalchemy.exc import IntegrityError

    d_id=await make_deploy(db)
    data={"d_id": d_id, "engine": "postgres", "env_style": "url", "env_names": "[]", "identifier": "a", "state": "detected"}
    await Database_Crud.crud_database_create(db, data)
    await db.commit()

    with pytest.raises(IntegrityError):
        await Database_Crud.crud_database_create(db, {**data, "identifier": "b"})
    await db.rollback()


@pytest.mark.asyncio
async def test_database_record_parses_env_names_and_read_hides_internals(db):
    d_id=await make_deploy(db)
    row=await Database_Crud.crud_database_create(db, {
        "d_id": d_id, "engine": "postgres", "env_style": "parts", "env_names": '["DB_HOST", "DB_PORT"]', "identifier": "dw-1-db",
        "state": "available", "security_group_id": "sg-1", "subnet_group_name": "sn-1", "secret_arn": "arn:aws:secretsmanager:x",
        "endpoint": "e.example", "port": 5432, "snapshot_id": "snap-1"})
    await db.commit()

    record=Database_Record.model_validate(row)
    assert record.env_names == ["DB_HOST", "DB_PORT"]
    assert record.secret_arn == "arn:aws:secretsmanager:x" and record.security_group_id == "sg-1" and record.subnet_group_name == "sn-1"

    read=Database_Read.model_validate(row).model_dump()
    assert set(read) == {"d_id", "engine", "state", "endpoint", "port", "delete_policy", "snapshot_id", "env_names"}
    assert read["endpoint"] == "e.example" and read["snapshot_id"] == "snap-1" and read["env_names"] == ["DB_HOST", "DB_PORT"]


def test_database_choice_values():
    assert Database_Choice(mode="create").delete_policy is None
    assert Database_Choice(mode="none").mode == "none"
    assert Database_Choice(mode="cancel", delete_policy="drop").delete_policy == "drop"

    with pytest.raises(ValidationError):
        Database_Choice(mode="nope")

    with pytest.raises(ValidationError):
        Database_Choice(mode="create", delete_policy="forever")


def test_progress_statuses_include_provisioning_db():
    assert "provisioning_db" in PROGRESS_STATUSES
    assert "provisioning_db" in STEP_ORDER
    assert STEP_LABELS["provisioning_db"] == "DB 준비"
    assert STEP_ORDER == ["cloning", "analyzing", "generating", "building", "pushing", "provisioning_db", "deploying"]
    # 앞 단계 번호는 그대로 (resume_index <= N 비교가 그대로 맞는다)
    assert STEP_ORDER.index("building") == 3 and STEP_ORDER.index("pushing") == 4


# 이미지까지 올린 뒤 DB 준비에서 실패한 배포는 DB 준비부터 이어 한다 (배포 단계로 건너뛰면 DB 가 빠진다)
@pytest.mark.asyncio
async def test_pipeline_resume_from_provisioning_db_failure_resumes_there(db):
    d_id=await make_deploy(db)
    await Deploy_Crud.crud_deploy_update(db, d_id, {
        "status": "failed", "error_step": "provisioning_db", "commit_sha": "a" * 40, "language": "node", "support_level": "official",
        "dockerfile": "FROM node:18\n", "image_uri": "111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:aaaaaaa"})
    await db.commit()

    deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
    assert await Deploy_Pipeline.pipeline_resume_from(d_id, deploy) == "provisioning_db"

    # 배포 단계 실패는 그대로 배포부터
    await Deploy_Crud.crud_deploy_update(db, d_id, {"error_step": "deploying"})
    await db.commit()
    deploy=await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)
    assert await Deploy_Pipeline.pipeline_resume_from(d_id, deploy) == "deploying"
