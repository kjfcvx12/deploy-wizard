import json
import re
from datetime import datetime, timezone

import pytest

from databases_helpers import Fake_Aws, Life_Aws, Life_Client, Fake_Time, client_error, calls_of, collector

from features.databases import services as db_module
from features.databases.scheme import Database_Need, Database_Record
from features.databases.services import Database_Service, Database_Error

# 멈춤·복원·스냅샷 정리·삭제 - 상태를 가진 가짜 세션 (실제 AWS 호출 없음)

NAMES=Database_Service.services_database_names(7)
NOW=datetime(2026, 12, 7, 10, 30, 0, tzinfo=timezone.utc)
SECRET_ARN="arn:aws:secretsmanager:ap-northeast-2:1:secret:deploy-wizard/db-7-AbCdEf"


@pytest.fixture(autouse=True)
def fake_time(monkeypatch):
    fake=Fake_Time()
    monkeypatch.setattr(db_module, "time", fake)
    return fake


# 기본 기록 - 실행 중인 DB
def make_record(**over) -> Database_Record:
    base=dict(d_db_id=1, d_id=7, engine="postgres", env_style="url", env_names=["DATABASE_URL"], identifier=NAMES.identifier,
              state="running", delete_policy="snapshot", security_group_id="sg-old", subnet_group_name=NAMES.subnet_group,
              secret_arn=SECRET_ARN, endpoint="old.rds", port=5432, snapshot_id=None)
    base.update(over)
    return Database_Record(**base)


def method_index(aws:Fake_Aws, method:str) -> int:
    return [m for _, m, _ in aws.calls].index(method)


# ---------- 멈춤 ----------

def test_stop_snapshots_then_deletes_db_then_groups():
    aws=Life_Aws()
    messages, progress=collector()

    snapshot_id=Database_Service.services_database_stop(aws, make_record(), progress, now=NOW)

    assert snapshot_id == "dw-stop-7-20261207103000"
    create=calls_of(aws, "create_db_snapshot")[0]
    assert create["DBSnapshotIdentifier"] == snapshot_id and create["DBInstanceIdentifier"] == "dw-db-7"
    assert {"Key": "managed-by", "Value": "deploy-wizard"} in create["Tags"]
    delete=calls_of(aws, "delete_db_instance")[0]
    assert delete == {"DBInstanceIdentifier": "dw-db-7", "SkipFinalSnapshot": True, "DeleteAutomatedBackups": True}
    # 지우는 순간 스냅샷은 이미 available
    assert aws.status_at_delete == {snapshot_id: "available"}
    assert method_index(aws, "create_db_snapshot") < method_index(aws, "delete_db_instance") < method_index(aws, "delete_security_group")
    assert method_index(aws, "delete_db_instance") < method_index(aws, "delete_db_subnet_group")
    assert calls_of(aws, "delete_security_group") == [{"GroupId": "sg-old"}]
    assert calls_of(aws, "delete_db_subnet_group") == [{"DBSubnetGroupName": NAMES.subnet_group}]
    assert aws.instance is None and messages


def test_stop_polls_snapshot_until_available_before_deleting():
    aws=Life_Aws(snapshot_polls=3)

    Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    kinds=[m for _, m, kw in aws.calls if m in ("describe_db_snapshots", "delete_db_instance")]
    assert kinds.index("delete_db_instance") == 4
    assert kinds[:4] == ["describe_db_snapshots"] * 4


@pytest.mark.parametrize("final", ["failed", "incompatible-restore"])
def test_stop_aborts_when_snapshot_fails_and_keeps_db(final):
    aws=Life_Aws(snapshot_final=final)

    with pytest.raises(Database_Error, match="DB는 그대로"):
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []
    assert aws.instance is not None
    assert calls_of(aws, "delete_security_group") == [] and calls_of(aws, "delete_db_subnet_group") == []


def test_stop_aborts_when_snapshot_times_out(fake_time):
    aws=Life_Aws(snapshot_polls=10**9)

    with pytest.raises(Database_Error, match="DB는 그대로"):
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert fake_time.now >= db_module.DB_SNAPSHOT_TIMEOUT_SECONDS
    assert calls_of(aws, "delete_db_instance") == []


def test_stop_aborts_when_create_snapshot_call_fails():
    aws=Life_Aws(fail={"create_db_snapshot": client_error("InvalidDBInstanceState")})

    with pytest.raises(Database_Error):
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []


def test_stop_without_db_says_nothing_to_stop():
    aws=Life_Aws(instance=None)

    with pytest.raises(Database_Error, match="멈출 DB가 이미 없어요"):
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []


def test_stop_retries_group_deletion_then_succeeds(fake_time):
    aws=Life_Aws()
    aws.sg_failures=[client_error("DependencyViolation"), client_error("DependencyViolation")]
    aws.sng_failures=[client_error("InvalidDBSubnetGroupStateFault")]

    snapshot_id=Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert snapshot_id
    assert len(calls_of(aws, "delete_security_group")) == 3
    assert len(calls_of(aws, "delete_db_subnet_group")) == 2
    assert db_module.DB_CLEANUP_RETRY_SECONDS in fake_time.sleeps


def test_stop_does_not_fail_when_groups_cannot_be_deleted():
    aws=Life_Aws()
    aws.sg_failures=[client_error("DependencyViolation")] * 10
    aws.sng_failures=[client_error("InvalidDBSubnetGroupStateFault")] * 10
    messages, progress=collector()

    snapshot_id=Database_Service.services_database_stop(aws, make_record(), progress, now=NOW)

    assert snapshot_id.startswith("dw-stop-7-")
    assert len(calls_of(aws, "delete_security_group")) == db_module.DB_CLEANUP_RETRIES
    assert any(m.startswith("경고") and "DB 보안그룹" in m for m in messages)
    assert any(m.startswith("경고") and "서브넷 그룹" in m for m in messages)


def test_stop_does_not_fail_on_other_group_errors():
    aws=Life_Aws(fail={"delete_security_group": client_error("UnauthorizedOperation")})
    messages, progress=collector()

    Database_Service.services_database_stop(aws, make_record(), progress, now=NOW)

    assert len(calls_of(aws, "delete_security_group")) == 1
    assert any(m.startswith("경고") for m in messages)


def test_stop_waits_until_db_is_gone(fake_time):
    aws=Life_Aws(delete_polls=3)

    Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert method_index(aws, "delete_db_instance") < method_index(aws, "delete_security_group")
    assert aws.instance is None


def test_stop_without_group_ids_looks_up_security_group_by_name():
    aws=Life_Aws()

    Database_Service.services_database_stop(aws, make_record(security_group_id=None, subnet_group_name=None), lambda m: None, now=NOW)

    assert calls_of(aws, "describe_security_groups")[0]["Filters"] == [{"Name": "group-name", "Values": [NAMES.sg_name]},
                                                                      {"Name": "tag:managed-by", "Values": ["deploy-wizard"]}]
    assert calls_of(aws, "delete_security_group") == [{"GroupId": "sg-existing"}]
    assert calls_of(aws, "delete_db_subnet_group") == [{"DBSubnetGroupName": NAMES.subnet_group}]


# ---------- 복원 ----------

def test_restore_reuses_identifier_and_snapshot_and_recreates_groups():
    aws=Life_Aws(instance=None)
    record=make_record(state="snapshotted", snapshot_id="dw-stop-7-20261207103000", security_group_id=None)
    messages, progress=collector()

    handles, endpoint=Database_Service.services_database_restore(aws, record, NAMES, progress)

    restore=calls_of(aws, "restore_db_instance_from_db_snapshot")[0]
    assert restore["DBInstanceIdentifier"] == "dw-db-7"
    assert restore["DBSnapshotIdentifier"] == "dw-stop-7-20261207103000"
    assert restore["DBInstanceClass"] == db_module.DB_INSTANCE_CLASS
    assert restore["VpcSecurityGroupIds"] == ["sg-new"]
    assert restore["DBSubnetGroupName"] == NAMES.subnet_group
    assert restore["PubliclyAccessible"] is False
    assert restore["CopyTagsToSnapshot"] is True
    assert {"Key": "managed-by", "Value": "deploy-wizard"} in restore["Tags"]
    assert len(calls_of(aws, "create_db_subnet_group")) == 1 and len(calls_of(aws, "create_security_group")) == 1
    assert method_index(aws, "create_security_group") < method_index(aws, "restore_db_instance_from_db_snapshot")
    assert (handles.identifier, handles.security_group_id, handles.subnet_group_name, handles.secret_arn) == ("dw-db-7", "sg-new", NAMES.subnet_group, SECRET_ARN)
    assert (endpoint.host, endpoint.port) == ("new.rds", 5432)
    assert messages


def test_restore_does_not_touch_the_secret_when_host_unchanged_or_parts_style():
    aws=Life_Aws(instance=None)
    aws.restore_host="old.rds"
    need=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
    record=make_record(state="snapshotted", snapshot_id="snap-1")

    Database_Service.services_database_restore(aws, record, NAMES, lambda m: None, url_style_need=need)
    Database_Service.services_database_restore(Life_Aws(instance=None), record, NAMES, lambda m: None)

    for method in ("create_secret", "put_secret_value", "delete_secret", "get_secret_value"):
        assert calls_of(aws, method) == []


def test_restore_republishes_url_only_when_host_changed_and_url_style():
    aws=Life_Aws(instance=None)
    aws.secret_value=json.dumps({"username": "appuser", "password": "pw-abc_123"})
    need=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
    record=make_record(state="snapshotted", snapshot_id="snap-1")
    messages, progress=collector()

    Database_Service.services_database_restore(aws, record, NAMES, progress, url_style_need=need)

    put=calls_of(aws, "put_secret_value")
    assert len(put) == 1 and put[0]["SecretId"] == SECRET_ARN
    assert json.loads(put[0]["SecretString"])["url"] == "postgresql://appuser:pw-abc_123@new.rds:5432/appdb"
    assert "pw-abc_123" not in " ".join(messages)


def test_restore_without_url_need_never_republishes():
    aws=Life_Aws(instance=None)

    Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert calls_of(aws, "put_secret_value") == []


def test_restore_reuses_existing_security_group_and_instance():
    aws=Life_Aws(instance=None, fail={"create_security_group": client_error("InvalidGroup.Duplicate"),
                                      "create_db_subnet_group": client_error("DBSubnetGroupAlreadyExists"),
                                      "restore_db_instance_from_db_snapshot": client_error("DBInstanceAlreadyExists")})
    aws.instance={"DBInstanceStatus": "creating", "restoring": 0}

    handles, endpoint=Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert handles.security_group_id == "sg-existing" and endpoint.host == "new.rds"


def test_restore_aws_failure_raises_database_error():
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": client_error("InternalFailure", "boom")})

    with pytest.raises(Database_Error, match="DB 준비 중 AWS 오류"):
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)


def test_restore_bad_status_raises_database_error():
    aws=Life_Aws(instance=None)
    original=Life_Client.do_restore_db_instance_from_db_snapshot

    def failing(self, **kw):
        self.aws.instance={"DBInstanceStatus": "failed"}
        return {}
    Life_Client.do_restore_db_instance_from_db_snapshot=failing
    try:
        with pytest.raises(Database_Error, match="failed"):
            Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)
    finally:
        Life_Client.do_restore_db_instance_from_db_snapshot=original


def test_restore_without_snapshot_id_raises_before_any_call():
    aws=Life_Aws(instance=None)

    with pytest.raises(Database_Error, match="스냅샷 기록이 없어요"):
        Database_Service.services_database_restore(aws, make_record(snapshot_id=None), NAMES, lambda m: None)

    assert aws.calls == []


# ---------- 스냅샷 정리 ----------

def test_prune_never_touches_other_prefix_or_keep_id():
    aws=Life_Aws(instance=None)
    keep="dw-stop-7-20261207103000"
    aws.add_snapshot("dw-stop-7-20261101000000", "dw-stop-7-20261201000000", keep, "dw-final-7-20261205000000",
                     "my-own-snapshot", "dw-stop-70-20261101000000", "dw-stop-8-20261101000000", "dw-stop-7")
    messages, progress=collector()

    count=Database_Service.services_database_prune_stop_snapshots(aws, NAMES, keep, progress)

    assert count == 2
    assert sorted(aws.snapshots) == sorted([keep, "dw-final-7-20261205000000", "my-own-snapshot", "dw-stop-70-20261101000000",
                                            "dw-stop-8-20261101000000", "dw-stop-7"])
    assert sorted(kw["DBSnapshotIdentifier"] for kw in calls_of(aws, "delete_db_snapshot")) == ["dw-stop-7-20261101000000", "dw-stop-7-20261201000000"]
    assert all(kw["SnapshotType"] == "manual" for kw in calls_of(aws, "describe_db_snapshots"))
    # 쪽수 나누기(Marker)로 끝까지 읽는다
    assert len(calls_of(aws, "describe_db_snapshots")) > 1


def test_prune_warns_and_continues_when_one_delete_fails():
    aws=Life_Aws(instance=None)
    aws.add_snapshot("dw-stop-7-1", "dw-stop-7-2", "dw-stop-7-3", "dw-stop-7-4")
    aws.snapshot_delete_fail={"dw-stop-7-1"}
    messages, progress=collector()

    count=Database_Service.services_database_prune_stop_snapshots(aws, NAMES, "dw-stop-7-4", progress)

    assert count == 2
    assert sorted(aws.snapshots) == ["dw-stop-7-1", "dw-stop-7-4"]
    assert any(m.startswith("경고") and "dw-stop-7-1" in m for m in messages)


def test_prune_does_not_fail_when_listing_fails():
    aws=Life_Aws(instance=None, fail={"describe_db_snapshots": client_error("InternalFailure")})
    messages, progress=collector()

    assert Database_Service.services_database_prune_stop_snapshots(aws, NAMES, "x", progress) == 0
    assert any(m.startswith("경고") for m in messages)


# ---------- 삭제 ----------

def seeded(**kw) -> Life_Aws:
    aws=Life_Aws(**kw)
    aws.add_snapshot("dw-stop-7-20261101000000", "dw-stop-7-20261201000000", "dw-final-7-20261001000000", "my-own-snapshot", "dw-stop-8-20261201000000")
    return aws


def test_delete_policy_snapshot_makes_final_snapshot_and_keeps_all_snapshots_and_secret():
    aws=seeded()

    result=Database_Service.services_database_delete(aws, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)

    delete=calls_of(aws, "delete_db_instance")[0]
    assert delete["SkipFinalSnapshot"] is False
    assert delete["FinalDBSnapshotIdentifier"] == "dw-final-7-20261207103000"
    assert calls_of(aws, "delete_db_snapshot") == [] and calls_of(aws, "delete_secret") == []
    assert result["policy"] == "snapshot" and result["snapshot_id"] == "dw-final-7-20261207103000"
    assert "dw-final-7-20261207103000" in result["kept"] and "dw-stop-7-20261201000000" in result["kept"]
    assert NAMES.secret_name in result["kept"]
    assert NAMES.identifier in result["deleted"] and NAMES.sg_name in result["deleted"] and NAMES.subnet_group in result["deleted"]
    assert method_index(aws, "delete_db_instance") < method_index(aws, "delete_security_group")
    assert aws.instance is None


def test_delete_policy_keep_leaves_db_and_secret():
    aws=seeded()

    result=Database_Service.services_database_delete(aws, make_record(snapshot_id="dw-stop-7-20261201000000"), NAMES, "keep", lambda m: None, now=NOW)

    for method in ("delete_db_instance", "delete_db_snapshot", "delete_secret", "delete_security_group", "delete_db_subnet_group"):
        assert calls_of(aws, method) == []
    assert aws.instance is not None
    assert result["deleted"] == []
    assert NAMES.identifier in result["kept"] and NAMES.secret_name in result["kept"] and "dw-stop-7-20261201000000" in result["kept"]
    assert result["snapshot_id"] == "dw-stop-7-20261201000000"


def test_delete_policy_drop_removes_instance_and_all_own_snapshots_and_secret():
    aws=seeded()

    result=Database_Service.services_database_delete(aws, make_record(), NAMES, "drop", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance")[0]["SkipFinalSnapshot"] is True
    assert "FinalDBSnapshotIdentifier" not in calls_of(aws, "delete_db_instance")[0]
    assert sorted(aws.snapshots) == ["dw-stop-8-20261201000000", "my-own-snapshot"]
    assert calls_of(aws, "delete_secret") == [{"SecretId": NAMES.secret_name, "ForceDeleteWithoutRecovery": True}]
    assert result["snapshot_id"] is None and result["kept"] == []
    assert set(result["deleted"]) >= {NAMES.identifier, NAMES.secret_name, "dw-stop-7-20261101000000", "dw-stop-7-20261201000000", "dw-final-7-20261001000000"}
    assert method_index(aws, "delete_db_instance") < method_index(aws, "delete_db_snapshot")


@pytest.mark.parametrize("policy,expect_snapshots_left,secret_deleted", [
    ("drop", ["dw-stop-8-20261201000000", "my-own-snapshot"], True),
    ("snapshot", ["dw-final-7-20261001000000", "dw-stop-7-20261101000000", "dw-stop-7-20261201000000", "dw-stop-8-20261201000000", "my-own-snapshot"], False),
    ("keep", ["dw-final-7-20261001000000", "dw-stop-7-20261101000000", "dw-stop-7-20261201000000", "dw-stop-8-20261201000000", "my-own-snapshot"], False),
])
def test_delete_on_snapshotted_record_applies_policy_to_stop_snapshots(policy, expect_snapshots_left, secret_deleted):
    aws=seeded(instance=None)
    record=make_record(state="snapshotted", snapshot_id="dw-stop-7-20261201000000", security_group_id=None)

    result=Database_Service.services_database_delete(aws, record, NAMES, policy, lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []
    assert sorted(aws.snapshots) == expect_snapshots_left
    assert bool(calls_of(aws, "delete_secret")) is secret_deleted
    if policy == "snapshot":
        assert result["snapshot_id"] == "dw-stop-7-20261201000000" and "dw-stop-7-20261201000000" in result["kept"]
    if policy == "keep":
        assert result["deleted"] == [] and calls_of(aws, "delete_security_group") == []


def test_delete_result_never_contains_secret_values_or_arns():
    aws=seeded()
    aws.secret_value=json.dumps({"username": "appuser", "password": "pw-abc_123"})

    for policy in ("snapshot", "keep", "drop"):
        result=Database_Service.services_database_delete(seeded(), make_record(), NAMES, policy, lambda m: None, now=NOW)
        text=json.dumps(result)
        assert "pw-abc_123" not in text and "arn:aws" not in text


def test_delete_drop_warns_when_snapshot_or_secret_cannot_be_deleted():
    aws=seeded()
    aws.snapshot_delete_fail={"dw-stop-7-20261101000000"}
    aws.fail["delete_secret"]=client_error("InternalFailure")
    messages, progress=collector()

    result=Database_Service.services_database_delete(aws, make_record(), NAMES, "drop", progress, now=NOW)

    assert "dw-stop-7-20261101000000" in result["kept"] and NAMES.secret_name in result["kept"]
    assert sum(m.startswith("경고") for m in messages) >= 2


def test_delete_drop_missing_secret_is_fine():
    aws=seeded()
    aws.fail["delete_secret"]=client_error("ResourceNotFoundException")

    result=Database_Service.services_database_delete(aws, make_record(), NAMES, "drop", lambda m: None, now=NOW)

    assert NAMES.secret_name not in result["kept"]


def test_delete_rejects_unknown_policy_without_calls():
    aws=seeded()

    with pytest.raises(Database_Error):
        Database_Service.services_database_delete(aws, make_record(), NAMES, "nuke", lambda m: None, now=NOW)

    assert aws.calls == []


def test_delete_db_failure_raises_and_leaves_groups():
    aws=seeded(fail={"delete_db_instance": client_error("InvalidDBInstanceState")})

    with pytest.raises(Database_Error):
        Database_Service.services_database_delete(aws, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_security_group") == []


# ---------- 재시도·이름 규칙·keep 목록 실패 (리뷰 1회차) ----------

def test_delete_snapshot_retry_while_instance_deleting_keeps_track_of_final_snapshot():
    aws=seeded(instance="deleting")
    aws.add_snapshot("dw-final-7-20261206090000")

    result=Database_Service.services_database_delete(aws, make_record(snapshot_id=None), NAMES, "snapshot", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []
    assert "dw-final-7-20261206090000" in result["kept"] and "dw-stop-7-20261201000000" in result["kept"]
    assert result["snapshot_id"] == "dw-final-7-20261206090000"
    assert NAMES.identifier in result["deleted"] and aws.instance is None


def test_delete_snapshot_after_instance_gone_reports_final_snapshot_even_without_record_snapshot():
    aws=seeded(instance=None)
    aws.add_snapshot("dw-final-7-20261206090000")

    result=Database_Service.services_database_delete(aws, make_record(state="deleting", snapshot_id=None), NAMES, "snapshot", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == []
    assert result["snapshot_id"] == "dw-final-7-20261206090000"
    assert "dw-final-7-20261206090000" in result["kept"]


def test_delete_keep_lists_final_snapshots_too_and_does_not_call_delete_on_deleting_instance():
    aws=seeded(instance="deleting")
    aws.add_snapshot("dw-final-7-20261206090000")

    result=Database_Service.services_database_delete(aws, make_record(snapshot_id=None), NAMES, "keep", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_db_instance") == [] and calls_of(aws, "delete_db_snapshot") == []
    assert "dw-final-7-20261206090000" in result["kept"] and "dw-final-7-20261001000000" in result["kept"]
    assert result["snapshot_id"] == "dw-final-7-20261206090000"
    assert result["deleted"] == []


def test_delete_keep_with_gone_instance_still_reports_final_snapshot():
    aws=seeded(instance=None)
    aws.add_snapshot("dw-final-7-20261206090000")

    result=Database_Service.services_database_delete(aws, make_record(snapshot_id=None), NAMES, "keep", lambda m: None, now=NOW)

    assert "dw-final-7-20261206090000" in result["kept"]
    assert result["snapshot_id"] == "dw-final-7-20261206090000"


def test_delete_keep_warns_and_returns_when_snapshot_listing_fails():
    aws=seeded(fail={"describe_db_snapshots": client_error("InternalFailure")})
    messages, progress=collector()

    result=Database_Service.services_database_delete(aws, make_record(snapshot_id="dw-stop-7-1"), NAMES, "keep", progress, now=NOW)

    assert any(m.startswith("경고") for m in messages)
    assert result["snapshot_id"] == "dw-stop-7-1" and NAMES.secret_name in result["kept"] and NAMES.identifier in result["kept"]
    for method in ("delete_db_instance", "delete_db_snapshot", "delete_secret", "delete_security_group"):
        assert calls_of(aws, method) == []


def test_delete_drop_stays_strict_when_snapshot_listing_fails():
    aws=seeded(instance=None, fail={"describe_db_snapshots": client_error("InternalFailure")})

    with pytest.raises(Database_Error):
        Database_Service.services_database_delete(aws, make_record(state="snapshotted"), NAMES, "drop", lambda m: None, now=NOW)

    assert calls_of(aws, "delete_secret") == [] and calls_of(aws, "delete_db_snapshot") == []


FOREIGN=[dict(identifier="prod-db"), dict(subnet_group_name="prod-subnets")]


@pytest.mark.parametrize("over", FOREIGN)
def test_stop_refuses_foreign_names_without_any_call(over):
    aws=Life_Aws()

    with pytest.raises(Database_Error, match="이름 규칙이 아니라 건드리지 않아요"):
        Database_Service.services_database_stop(aws, make_record(**over), lambda m: None, now=NOW)

    assert aws.calls == []


@pytest.mark.parametrize("over", FOREIGN)
@pytest.mark.parametrize("policy", ["snapshot", "keep", "drop"])
def test_delete_refuses_foreign_names_without_any_call(over, policy):
    aws=seeded()

    with pytest.raises(Database_Error, match="이름 규칙이 아니라 건드리지 않아요"):
        Database_Service.services_database_delete(aws, make_record(**over), NAMES, policy, lambda m: None, now=NOW)

    assert aws.calls == []


def test_restore_refuses_foreign_identifier_without_any_call():
    aws=Life_Aws(instance=None)

    with pytest.raises(Database_Error, match="이름 규칙이 아니라 건드리지 않아요"):
        Database_Service.services_database_restore(aws, make_record(identifier="prod-db", snapshot_id="snap-1"), NAMES, lambda m: None)

    assert aws.calls == []


# ---------- 끊긴 멈춤·복원 이어가기 (실패 시점 표시) ----------

def test_stop_uses_given_snapshot_id():
    aws=Life_Aws()

    snapshot_id=Database_Service.services_database_stop(aws, make_record(), lambda m: None, snapshot_id="dw-stop-7-custom")

    assert snapshot_id == "dw-stop-7-custom"
    assert calls_of(aws, "create_db_snapshot")[0]["DBSnapshotIdentifier"] == "dw-stop-7-custom"
    assert "dw-stop-7-custom" in aws.snapshots


@pytest.mark.parametrize("instance", [None, "deleting"])
def test_stop_resumes_without_new_snapshot_when_db_is_gone_and_snapshot_available(instance):
    aws=Life_Aws(instance=instance)
    aws.add_snapshot("dw-stop-7-custom")

    snapshot_id=Database_Service.services_database_stop(aws, make_record(), lambda m: None, snapshot_id="dw-stop-7-custom")

    assert snapshot_id == "dw-stop-7-custom"
    assert calls_of(aws, "create_db_snapshot") == [] and calls_of(aws, "delete_db_instance") == []
    assert aws.instance is None and calls_of(aws, "delete_security_group")


def test_stop_resume_refuses_when_db_is_gone_and_snapshot_missing():
    aws=Life_Aws(instance=None)

    with pytest.raises(Database_Error, match="멈출 DB가 이미 없어요") as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, snapshot_id="dw-stop-7-custom")

    assert not e.value.delete_requested


def test_stop_error_before_delete_is_not_marked_delete_requested():
    aws=Life_Aws(snapshot_final="failed")

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is False and calls_of(aws, "delete_db_instance") == []


def test_stop_error_after_delete_request_carries_snapshot_id(fake_time):
    aws=Life_Aws(delete_polls=10**6)

    with pytest.raises(Database_Error, match="삭제가") as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is True and e.value.snapshot_id.startswith("dw-stop-7-")
    assert e.value.snapshot_id in aws.snapshots


def test_stop_delete_call_rejected_is_not_marked_delete_requested():
    aws=Life_Aws(fail={"delete_db_instance": client_error("InvalidDBInstanceState")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is False


def test_restore_error_after_request_is_marked_restore_requested(fake_time):
    aws=Life_Aws(instance=None, restore_polls=10**6)

    with pytest.raises(Database_Error, match="준비 시간이") as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is True and calls_of(aws, "restore_db_instance_from_db_snapshot")


def test_restore_error_before_request_is_not_marked_restore_requested():
    aws=Life_Aws(instance=None, fail={"create_security_group": client_error("InternalFailure", "boom")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is False and calls_of(aws, "restore_db_instance_from_db_snapshot") == []


from botocore.exceptions import ReadTimeoutError, EndpointConnectionError, ClientError


def server_error(code="ServiceUnavailable", status=503) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "x"}, "ResponseMetadata": {"HTTPStatusCode": status}}, "DeleteDBInstance")


# 모호한 실패 뒤 DB 가 지우는 중으로 보이면 삭제 요청으로 본다
@pytest.mark.parametrize("error", [ReadTimeoutError(endpoint_url="https://rds.example"), server_error()])
def test_stop_ambiguous_delete_failure_with_db_deleting_is_delete_requested(error):
    aws=Life_Aws()

    def fail():
        aws.instance={"DBInstanceStatus": "deleting"}
        return error
    aws.fail["delete_db_instance"]=fail

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is True and e.value.snapshot_id.startswith("dw-stop-7-") and e.value.resumable is False


def test_stop_ambiguous_delete_failure_with_db_gone_is_delete_requested():
    aws=Life_Aws()

    def fail():
        aws.instance=None
        return ReadTimeoutError(endpoint_url="https://rds.example")
    aws.fail["delete_db_instance"]=fail

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is True


# 연결도 못 했거나 서버 오류인데 DB 가 살아 있으면 삭제 요청으로 보지 않고 이어서 할 수 있게 표시한다
@pytest.mark.parametrize("error", [EndpointConnectionError(endpoint_url="https://rds.example"), server_error(), server_error("InternalFailure", 500)])
def test_stop_ambiguous_delete_failure_with_db_alive_is_resumable_not_delete_requested(error):
    aws=Life_Aws(fail={"delete_db_instance": error})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is False and e.value.resumable is True and e.value.snapshot_id.startswith("dw-stop-7-")


def test_stop_ambiguous_delete_failure_with_failing_status_check_is_resumable():
    # 1번째 describe(멈추기 전 확인)는 되고 2번째(실패 뒤 확인)가 실패한다
    aws=Life_Aws(fail={"delete_db_instance": ReadTimeoutError(endpoint_url="https://rds.example"),
                       "describe_db_instances": [None, client_error("ThrottlingException")]})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is False and e.value.resumable is True


def test_stop_clean_rejection_is_neither_delete_requested_nor_resumable():
    aws=Life_Aws(fail={"delete_db_instance": client_error("InvalidDBInstanceState")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_stop(aws, make_record(), lambda m: None, now=NOW)

    assert e.value.delete_requested is False and e.value.resumable is False


# 복원 호출의 모호한 실패 - DB 를 한 번 확인해 없으면 요청이 안 간 것
def test_restore_ambiguous_failure_with_db_missing_is_not_requested():
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": ReadTimeoutError(endpoint_url="https://rds.example")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is False


@pytest.mark.parametrize("error", [ReadTimeoutError(endpoint_url="https://rds.example"), server_error("InternalFailure", 500)])
def test_restore_ambiguous_failure_with_db_alive_is_requested(error):
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": error})
    aws.instance={"DBInstanceStatus": "creating", "restoring": 5}

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is True


def test_restore_ambiguous_failure_with_failing_status_check_is_requested():
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": ReadTimeoutError(endpoint_url="https://rds.example"),
                                      "describe_db_instances": client_error("ThrottlingException")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is True


def test_restore_clean_rejection_is_not_requested():
    aws=Life_Aws(instance=None, fail={"restore_db_instance_from_db_snapshot": client_error("InvalidDBSnapshotState")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_restore(aws, make_record(snapshot_id="snap-1"), NAMES, lambda m: None)

    assert e.value.restore_requested is False


# ---------- 최종 검토 3차 - 기다림 도중 끊김 견디기, DB 삭제를 받아들인 뒤의 실패 표시 ----------

BOTO_ERROR=EndpointConnectionError(endpoint_url="https://rds.example")


# 기다리는 중 botocore 오류가 한두 번 나와도 기다림을 이어 간다 (세 번 연달아 나오면 그때 멈춘다)
def test_wait_snapshot_tolerates_two_consecutive_botocore_errors(fake_time):
    aws=Life_Aws(snapshot_polls=0, fail={"describe_db_snapshots": [BOTO_ERROR, BOTO_ERROR, None]})
    aws.add_snapshot("snap-1")

    Database_Service.services_database_wait_snapshot(aws, "snap-1", lambda m: None)

    assert len(calls_of(aws, "describe_db_snapshots")) == 3


def test_wait_snapshot_raises_after_three_consecutive_botocore_errors(fake_time):
    aws=Life_Aws(snapshot_polls=0, fail={"describe_db_snapshots": [BOTO_ERROR, BOTO_ERROR, BOTO_ERROR, None]})
    aws.add_snapshot("snap-1")

    with pytest.raises(Database_Error, match="AWS 오류"):
        Database_Service.services_database_wait_snapshot(aws, "snap-1", lambda m: None)

    assert len(calls_of(aws, "describe_db_snapshots")) == 3


def test_wait_snapshot_error_count_resets_after_a_good_answer(fake_time):
    aws=Life_Aws(snapshot_polls=2, fail={"describe_db_snapshots": [BOTO_ERROR, BOTO_ERROR, None, BOTO_ERROR, BOTO_ERROR, None]})
    aws.add_snapshot("snap-1")
    aws.snapshots["snap-1"]["polls"]=2

    Database_Service.services_database_wait_snapshot(aws, "snap-1", lambda m: None)


def test_wait_gone_tolerates_two_consecutive_botocore_errors_then_raises_on_third(fake_time):
    aws=Life_Aws(instance="deleting", delete_polls=1, fail={"describe_db_instances": [BOTO_ERROR, BOTO_ERROR, None]})

    Database_Service.services_database_wait_gone(aws, NAMES.identifier, lambda m: None)

    aws=Life_Aws(instance="deleting", delete_polls=1, fail={"describe_db_instances": [BOTO_ERROR, BOTO_ERROR, BOTO_ERROR, None]})
    with pytest.raises(Database_Error, match="AWS 오류"):
        Database_Service.services_database_wait_gone(aws, NAMES.identifier, lambda m: None)


# 삭제 호출이 받아들여진 뒤의 실패는 delete_requested 를 달고 올라간다 - 부른 쪽이 기록을 예전 상태로 되돌리지 않는다
def test_delete_failure_after_request_accepted_is_marked_delete_requested_with_final_snapshot():
    aws=seeded(delete_polls=10**6)

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)

    assert e.value.delete_requested is True and e.value.snapshot_id.startswith("dw-final-7-")


def test_delete_listing_failure_with_instance_already_gone_is_marked_delete_requested():
    aws=seeded(instance=None, fail={"describe_db_snapshots": client_error("ThrottlingException")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(state="available"), NAMES, "snapshot", lambda m: None, now=NOW)

    assert e.value.delete_requested is True and calls_of(aws, "delete_db_instance") == []


def test_delete_drop_failing_after_instance_gone_is_marked_delete_requested():
    aws=seeded(fail={"describe_db_snapshots": [None, client_error("InternalFailure")]})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(), NAMES, "drop", lambda m: None, now=NOW)

    assert e.value.delete_requested is True and calls_of(aws, "delete_db_instance")


def test_delete_clean_rejection_before_request_is_not_delete_requested():
    aws=seeded(fail={"delete_db_instance": client_error("InvalidDBInstanceState")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)

    assert e.value.delete_requested is False


def test_delete_ambiguous_failure_with_db_deleting_is_delete_requested_and_alive_is_not():
    aws=seeded()

    def fail():
        aws.instance={"DBInstanceStatus": "deleting"}
        return ReadTimeoutError(endpoint_url="https://rds.example")
    aws.fail["delete_db_instance"]=fail
    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)
    assert e.value.delete_requested is True

    alive=seeded(fail={"delete_db_instance": ReadTimeoutError(endpoint_url="https://rds.example")})
    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(alive, make_record(), NAMES, "snapshot", lambda m: None, now=NOW)
    assert e.value.delete_requested is False


def test_delete_on_snapshotted_record_failing_is_not_delete_requested():
    aws=seeded(instance=None, fail={"describe_db_snapshots": client_error("ThrottlingException")})

    with pytest.raises(Database_Error) as e:
        Database_Service.services_database_delete(aws, make_record(state="snapshotted"), NAMES, "snapshot", lambda m: None, now=NOW)

    assert e.value.delete_requested is False
