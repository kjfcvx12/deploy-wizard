import importlib.util
from pathlib import Path

import pytest
import pytest_asyncio

from shared.database import Base, async_engine, AsyncSessionLocal

# 모델을 import 해야 create_all 이 모든 표(외래 키가 가리키는 표 포함)를 안다
from features.accounts import models as account_models
from features.auth import models as auth_models
from features.envvars import models as envvar_models
from features.health import models as health_models
from features.incidents import models as incident_models
from features.notifications import models as notification_models
from features.deploys.models import Deploy
from features.databases.models import Deploy_Database

from databases_helpers import World_Aws

# 작업 종료 스크립트(scripts/session_end.py)의 DB 자원 점검 시험 - 가짜 AWS 만 쓴다. 지우지 않고 알리기만 하는지 본다

ROOT=Path(__file__).resolve().parent.parent
ACCOUNT="123456789012"
TAG={"managed-by": "deploy-wizard"}


def arn(kind:str, name:str) -> str:
    if kind == "secret":
        return f"arn:aws:secretsmanager:ap-northeast-2:{ACCOUNT}:secret:{name}-AbCdEf"
    if kind == "security-group":
        return f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/{name}"
    return f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:{kind}:{name}"


# 멈춘 배포 #5 (기록된 스냅샷과 비밀을 일부러 남김 - 알리지 않는다)
KEPT_SNAPSHOT=arn("snapshot", "dw-stop-5-20261207010101")
KEPT_SECRET=arn("secret", "deploy-wizard/db-5")
# 기록이 없는 배포 #9 의 것, 그리고 멈췄다는 기록인데 아직 살아 있는 #5 의 DB - 확인이 필요하다
ORPHAN_INSTANCE=arn("db", "dw-db-9")
ORPHAN_SNAPSHOT=arn("snapshot", "dw-final-9-20261207020202")
ORPHAN_SUBNET_GROUP=arn("subgrp", "dw-db-sng-9")
ORPHAN_GROUP=arn("security-group", "sg-0orphan")
# 태그는 있지만 이름이 우리 DB 보안그룹이 아닌 것 - 알리되 마법사가 지우지 않는다고 적는다
FOREIGN_GROUP=arn("security-group", "sg-0express")
# #5 가 예전에 멈추면서 남긴, 이제 기록에는 없는 스냅샷 - 알린다
OLD_SNAPSHOT=arn("snapshot", "dw-stop-5-20261101000000")
ORPHAN_SECRET=arn("secret", "deploy-wizard/db-9")
LEAKING_INSTANCE=arn("db", "dw-db-5")
# 우리 태그가 아닌 것 - 어디에도 나오면 안 된다
OTHER=arn("db", "someone-elses-db")


def load_script(name:str):
    spec=importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest_asyncio.fixture
async def stopped_deploy():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        # 번호를 5 로 맞춘다 (자원 이름이 dw-db-5 꼴이라)
        db.add(Deploy(d_id=5, repo_url="https://github.com/o/five", status="stopped"))
        await db.flush()
        db.add(Deploy_Database(d_id=5, identifier="dw-db-5", state="snapshotted", snapshot_id="dw-stop-5-20261207010101",
                               secret_arn=KEPT_SECRET))
        await db.commit()


# 가짜 세계에 물려 한 번 돌린다 - (종료 코드, 출력, 세계)
async def run_session_end(monkeypatch, capsys, items:list[dict], dry_run:bool, foreign_name:str="ecs-express-gateway-abc"):
    script=load_script("session_end")
    world=World_Aws(items, group_names={"sg-0orphan": "dw-db-sg-9", "sg-0express": foreign_name})

    async def fake_bootstrap():
        return []

    async def fake_build_session(db, a_id):
        return world

    monkeypatch.setattr(script, "bootstrap_schema", fake_bootstrap)
    monkeypatch.setattr(script, "accounts_plaintext_count", lambda: 0)
    monkeypatch.setattr(script.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))

    code=await script.run(dry_run=dry_run, keep_images=False)
    return code, capsys.readouterr().out, world


def items_of(*arns) -> list[dict]:
    return [{"arn": value, "tags": dict(TAG)} for value in arns]


# 작업 종료는 스냅샷·비밀을 지우지 않는다 - 보기만 하는 모드에서도, --yes 에서도 삭제 호출이 0번이고, 기록에 없는 DB 자원만 "확인이 필요한 DB 리소스"로 알린다
@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_session_end_never_deletes_snapshots_or_secrets(stopped_deploy, monkeypatch, capsys, dry_run):
    world_items=items_of(KEPT_SNAPSHOT, KEPT_SECRET, ORPHAN_INSTANCE, ORPHAN_SNAPSHOT, ORPHAN_SUBNET_GROUP, ORPHAN_GROUP, ORPHAN_SECRET,
                         LEAKING_INSTANCE, FOREIGN_GROUP, OLD_SNAPSHOT) + [{"arn": OTHER, "tags": {}}]

    code, out, world=await run_session_end(monkeypatch, capsys, world_items, dry_run)

    assert world.deletes() == []
    heading=out.index("확인이 필요한 DB 리소스")
    listed=out[heading:]
    for value in (ORPHAN_INSTANCE, ORPHAN_SNAPSHOT, ORPHAN_SUBNET_GROUP, ORPHAN_GROUP, LEAKING_INSTANCE, FOREIGN_GROUP, OLD_SNAPSHOT):
        assert value in listed
    # 비밀은 ARN 이 아니라 이름만 보인다
    assert "[secret] deploy-wizard/db-9" in listed
    assert ORPHAN_SECRET not in out and KEPT_SECRET not in out and "AbCdEf" not in out
    foreign_line=[line for line in listed.splitlines() if FOREIGN_GROUP in line][0]
    assert "이름이 우리 DB 보안그룹이 아니라 마법사가 지우지 않아요" in foreign_line
    assert "이름이 우리" not in [line for line in listed.splitlines() if ORPHAN_GROUP in line][0]
    # 일부러 남긴 스냅샷·비밀(멈춘 배포의 기록)과 우리 것이 아닌 DB 는 알리지 않는다
    assert KEPT_SNAPSHOT not in out and OTHER not in out
    # 지우지 않았다고 분명히 말하고, 정리 방법을 알려 준다
    assert "지우지 않" in listed and "cleanup.py" in listed
    # "남아 있음"(서비스가 사라지길 기다리는 안내)과 섞이지 않는다
    assert "남아 있음" not in out
    assert "방금 내린 서비스" not in out
    assert code == 0


# 이름이 접두어로만 시작하는 태그 보안그룹(dw-db-sg-foo)도 우리 것이 아니라고 알린다
@pytest.mark.asyncio
async def test_session_end_flags_group_with_prefix_only_name(stopped_deploy, monkeypatch, capsys):
    code, out, world=await run_session_end(monkeypatch, capsys, items_of(FOREIGN_GROUP), False, foreign_name="dw-db-sg-foo")

    line=[line for line in out.splitlines() if FOREIGN_GROUP in line][0]
    assert "이름이 우리 DB 보안그룹이 아니라 마법사가 지우지 않아요" in line
    assert world.deletes() == []


# 알릴 것이 없으면 이 제목도 없다
@pytest.mark.asyncio
async def test_session_end_hides_database_heading_when_nothing_to_check(stopped_deploy, monkeypatch, capsys):
    code, out, world=await run_session_end(monkeypatch, capsys, items_of(KEPT_SNAPSHOT, KEPT_SECRET), False)

    assert "확인이 필요한 DB 리소스" not in out
    assert world.deletes() == []
    assert code == 0


# 기록 대조 규칙 - 인스턴스·그룹은 기록이 "DB 가 있다"고 할 때만 설명된다. 스냅샷은 기록된 이름과 같을 때만, 비밀은 그 번호의 줄이 있고 (지운 기록이면 스냅샷을 남겼을 때만) 설명된다
def test_unaccounted_rules_by_state():
    from types import SimpleNamespace
    from features.databases.services import Database_Service
    from features.express.services import Express_Service

    def row(d_id, state, security_group_id=None, snapshot_id=None):
        return SimpleNamespace(d_id=d_id, state=state, security_group_id=security_group_id, snapshot_id=snapshot_id)

    rows=[row(1, "available", "sg-live"), row(2, "snapshotted", snapshot_id="dw-stop-2-20261207000000"), row(3, "deleted", "sg-gone"),
          row(4, "failed"), row(6, "deleted", snapshot_id="dw-final-6-20261207000000")]
    resources=[Express_Service.services_express_resource_of(value) for value in (
        arn("db", "dw-db-1"), arn("db", "dw-db-2"), arn("db", "dw-db-3"), arn("db", "dw-db-4"), arn("db", "not-ours"),
        arn("security-group", "sg-live"), arn("security-group", "sg-gone"), arn("subgrp", "dw-db-sng-1"), arn("subgrp", "dw-db-sng-2"),
        arn("snapshot", "dw-stop-2-20261207000000"), arn("snapshot", "dw-stop-2-20261101000000"),
        arn("snapshot", "dw-final-3-20261207000000"), arn("snapshot", "dw-final-8-20261207000000"), arn("snapshot", "dw-final-6-20261207000000"),
        arn("secret", "deploy-wizard/db-2"), arn("secret", "deploy-wizard/db-3"), arn("secret", "deploy-wizard/db-6"), arn("secret", "deploy-wizard/db-8"))]

    left=[resource.name for resource in Database_Service.services_database_unaccounted(rows, resources)]

    assert left == ["dw-db-2", "dw-db-3", "dw-db-4", "not-ours", "sg-gone", "dw-db-sng-2", "dw-stop-2-20261101000000",
                    "dw-final-3-20261207000000", "dw-final-8-20261207000000", "deploy-wizard/db-3", "deploy-wizard/db-8"]
