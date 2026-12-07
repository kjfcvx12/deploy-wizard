import importlib.util
from pathlib import Path

import pytest

from shared.settings import settings
from features.databases import services as db_module

from databases_helpers import World_Aws, client_error

# 정리 스크립트(scripts/cleanup.py)의 DB 자원 정리 시험 - 가짜 AWS 만 쓴다 (실제 AWS·실제 DB 파일을 건드리지 않는다)

ROOT=Path(__file__).resolve().parent.parent
ACCOUNT="123456789012"
TAG={"managed-by": "deploy-wizard"}

INSTANCE=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:db:dw-db-7"
SNAPSHOT=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:snapshot:dw-stop-7-20261207010101"
# 최종 스냅샷(dw-final-*)은 DeleteDBInstance 가 태그를 줄 수 없어 DB 의 태그를 물려받는다고 가정한다 (create_db_instance 의 CopyTagsToSnapshot=True. 실제 확인은 Task 13)
SNAPSHOT_2=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:snapshot:dw-final-7-20261207020202"
SUBNET_GROUP=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:subgrp:dw-db-sng-7"
GROUP=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-0abc123"
SECRET=f"arn:aws:secretsmanager:ap-northeast-2:{ACCOUNT}:secret:deploy-wizard/db-7-AbCdEf"
# 우리 태그가 없거나 다른 태그인 자원 - 절대 건드리면 안 된다
# 태그는 있지만 이름이 우리 DB 보안그룹(dw-db-sg-*)이 아닌 보안그룹 - 마법사가 지우지 않는다
FOREIGN_GROUP=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-0express"
UNTAGGED_INSTANCE=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:db:someone-elses-db"
OTHER_TAG_SECRET=f"arn:aws:secretsmanager:ap-northeast-2:{ACCOUNT}:secret:other-app/key-ZzZzZz"
UNTAGGED_GROUP=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-9999999"
OTHER_VALUE_SNAPSHOT=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:snapshot:their-snapshot"


def load_script(name:str):
    spec=importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 우리 자원 여섯 개 + 우리 것이 아닌 자원 넷
def make_items() -> list[dict]:
    ours=[{"arn": arn, "tags": dict(TAG)} for arn in (SECRET, GROUP, SNAPSHOT, SUBNET_GROUP, INSTANCE, SNAPSHOT_2, FOREIGN_GROUP)]
    theirs=[{"arn": UNTAGGED_INSTANCE, "tags": {}}, {"arn": OTHER_TAG_SECRET, "tags": {"managed-by": "someone-else"}},
            {"arn": UNTAGGED_GROUP, "tags": {"Name": "default"}}, {"arn": OTHER_VALUE_SNAPSHOT, "tags": {"managed-by": "not-us"}}]
    return ours + theirs


GROUP_NAMES={"sg-0abc123": "dw-db-sg-7", "sg-0express": "ecs-express-gateway-abc", "sg-9999999": "default"}


# 스크립트를 가짜 세계에 물려서 한 번 돌린다 - (종료 코드, 출력)
def run_cleanup(monkeypatch, capsys, world:World_Aws, yes:bool):
    script=load_script("cleanup")
    monkeypatch.setattr(script, "get_aws_session", lambda: world)
    # 이전(암호화) 검사는 이 시험의 관심사가 아니다 - 실제 DB 파일을 읽지 않는다
    monkeypatch.setattr(script, "accounts_plaintext_count", lambda: 0)
    # 기다림·다시 시도 사이의 잠을 건너뛴다 (time 모듈은 하나라 어디서 부르든 같다)
    monkeypatch.setattr(db_module.time, "sleep", lambda seconds: None)
    code=script.run(yes)
    return code, capsys.readouterr().out


# 지울 때 호출한 삭제 호출들
def deleted_names(world:World_Aws) -> list[str]:
    return [method for method, _ in world.deletes()]


@pytest.mark.parametrize("yes", [False, True])
def test_cleanup_lists_only_our_tag(monkeypatch, capsys, yes):
    world=World_Aws(make_items(), group_names=GROUP_NAMES)

    code, out=run_cleanup(monkeypatch, capsys, world, yes)

    assert code == 0
    for arn in (INSTANCE, SNAPSHOT, SNAPSHOT_2, SUBNET_GROUP, GROUP):
        assert arn in out
    # 비밀은 ARN 대신 이름만 출력한다 (ARN 은 비밀 이름과 접미어를 그대로 담고 있다)
    assert "[secret] deploy-wizard/db-7" in out
    assert SECRET not in out and "AbCdEf" not in out
    for arn in (UNTAGGED_INSTANCE, OTHER_TAG_SECRET, UNTAGGED_GROUP, OTHER_VALUE_SNAPSHOT):
        assert arn not in out


# 이름이 접두어(dw-db-sg-)로 시작하기만 하고 번호가 아닌 보안그룹은 태그가 있어도 지우지 않는다 (이름 전체가 dw-db-sg-<번호> 여야 한다)
@pytest.mark.parametrize("bad_name", ["dw-db-sg-foo", "dw-db-sg-7-extra", "dw-db-sg-", "xdw-db-sg-7"])
def test_cleanup_skips_tagged_group_whose_name_is_not_exactly_ours(monkeypatch, capsys, bad_name):
    world=World_Aws(make_items(), group_names={**GROUP_NAMES, "sg-0express": bad_name})

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code == 0, out
    assert ("delete_security_group", "sg-0express") not in world.deletes()
    assert ("delete_security_group", "sg-0abc123") in world.deletes()
    assert "이름이 우리 DB 보안그룹이 아님" in out


# 태그 있는 DB 자원만 지운다 - 태그가 없거나 다른 값인 자원은 호출 기록에도 없다. 차례는 DB -> 스냅샷·서브넷 그룹·보안그룹 -> 비밀
def test_cleanup_deletes_only_tagged_database_resources(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES)

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code == 0, out
    deletes=world.deletes()
    assert sorted(deletes) == sorted([
        ("delete_db_instance", "dw-db-7"), ("delete_db_snapshot", "dw-stop-7-20261207010101"), ("delete_db_snapshot", "dw-final-7-20261207020202"),
        ("delete_db_subnet_group", "dw-db-sng-7"), ("delete_security_group", "sg-0abc123"), ("delete_secret", SECRET)])

    touched=repr(world.calls)
    for name in ("someone-elses-db", "other-app/key", "sg-9999999", "their-snapshot"):
        assert name not in touched

    order=[method for method, _ in deletes]
    assert order[0] == "delete_db_instance"
    assert order[-1] == "delete_secret"
    assert set(order[1:-1]) == {"delete_db_snapshot", "delete_db_subnet_group", "delete_security_group"}

    # DB 가 사라진 것을 확인한 뒤에야 스냅샷·그룹을 지운다
    methods=[method for _, method, _ in world.calls]
    assert methods.index("describe_db_instances") < methods.index("delete_db_snapshot")
    assert methods.index("describe_db_instances") < methods.index("delete_security_group")

    kwargs=[kw for _, method, kw in world.calls if method == "delete_db_instance"][0]
    assert kwargs == {"DBInstanceIdentifier": "dw-db-7", "SkipFinalSnapshot": True, "DeleteAutomatedBackups": True}
    kwargs=[kw for _, method, kw in world.calls if method == "delete_secret"][0]
    assert kwargs == {"SecretId": SECRET, "ForceDeleteWithoutRecovery": True}
    # 확인 문구 - 이 정리는 DB 데이터도 지운다
    assert "DB" in out and "되돌릴 수 없" in out
    assert SECRET not in out
    # 태그는 있지만 이름이 우리 DB 보안그룹이 아니면 건드리지 않고 알린다 (실패로 세지 않는다)
    assert ("delete_security_group", "sg-0express") not in deletes
    assert "건너뜀" in out and "이름이 우리 DB 보안그룹이 아님" in out and "sg-0express" in out


# 한 곳이 실패해도 나머지는 계속 지우고, 실패는 끝에 알리고 0 이 아닌 값으로 끝낸다
def test_cleanup_continues_after_one_failure(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES, fail={("delete_db_snapshot", "dw-stop-7-20261207010101"): client_error("InvalidDBSnapshotState"),
                                       ("delete_db_instance", "dw-db-7"): client_error("AccessDenied")})

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code != 0
    done=world.deletes()
    for call in (("delete_db_snapshot", "dw-final-7-20261207020202"), ("delete_db_subnet_group", "dw-db-sng-7"),
                 ("delete_security_group", "sg-0abc123")):
        assert call in done
    assert "삭제 실패" in out and "dw-db-7" in out and "dw-stop-7-20261207010101" in out
    assert "AccessDenied" in out and "InvalidDBSnapshotState" in out
    # DB 를 지우지 못했으니 그 DB 의 비밀번호 비밀은 지우지 않는다 (지우면 살아 있는 DB 의 비밀번호를 잃는다)
    assert ("delete_secret", SECRET) not in done
    assert "[secret] deploy-wizard/db-7" in out and "건너뜀" in out


# 만드는 중인 스냅샷은 InvalidDBSnapshotState 로 거절된다 - 기다렸다 다시 시도한다
def test_cleanup_retries_snapshot_still_creating(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES,
                    fail={("delete_db_snapshot", "dw-stop-7-20261207010101"): [client_error("InvalidDBSnapshotState"), client_error("InvalidDBSnapshotState")]})

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code == 0, out
    assert [name for method, name in world.deletes() if method == "delete_db_snapshot"].count("dw-stop-7-20261207010101") == 3


# 보안그룹은 DB 가 사라진 직후 잠깐 못 지운다 (DependencyViolation) - 몇 번 다시 시도한다
def test_cleanup_retries_security_group_dependency(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES, fail={("delete_security_group", "sg-0abc123"): [client_error("DependencyViolation"), client_error("DependencyViolation")]})

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code == 0, out
    assert [method for _, method, _ in world.calls].count("delete_security_group") == 3


# 목록만 보기(--yes 없음) - 아무것도 지우지 않고, 지우면 DB 데이터도 사라진다고 먼저 알린다
def test_cleanup_dry_run_deletes_nothing(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES)

    code, out=run_cleanup(monkeypatch, capsys, world, False)

    assert code == 0
    assert world.deletes() == []
    assert [method for _, method, _ in world.calls] == ["get_resources"]
    assert "목록만 표시했습니다" in out
    assert "DB" in out and "스냅샷" in out and "비밀" in out and "되돌릴 수 없" in out


# 이미 사라진 자원(목록과 삭제 사이에 지워짐)은 실패로 세지 않는다
def test_cleanup_treats_already_gone_as_done(monkeypatch, capsys):
    world=World_Aws(make_items(), group_names=GROUP_NAMES, fail={("delete_secret", SECRET): client_error("ResourceNotFoundException"),
                                       ("delete_db_snapshot", "dw-stop-7-20261207010101"): client_error("DBSnapshotNotFound")})

    code, out=run_cleanup(monkeypatch, capsys, world, True)

    assert code == 0, out
    assert "삭제 실패" not in out
