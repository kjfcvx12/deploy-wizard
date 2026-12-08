import botocore.session
import pytest
from botocore import xform_name


# 계획(M7 RDS) 전체가 쓰는 호출별 인자 이름 - docs/aws-notes.md "M7 RDS·보안그룹·Secrets Manager 호출" 표와 같다
INPUT_MEMBERS={
    ("rds", "create_db_instance"): ["DBInstanceIdentifier", "DBInstanceClass", "Engine", "DBName", "MasterUsername", "MasterUserPassword", "AllocatedStorage", "VpcSecurityGroupIds", "DBSubnetGroupName", "PubliclyAccessible", "StorageEncrypted", "CopyTagsToSnapshot", "Tags"],
    ("rds", "create_db_snapshot"): ["DBSnapshotIdentifier", "DBInstanceIdentifier", "Tags"],
    ("rds", "restore_db_instance_from_db_snapshot"): ["DBInstanceIdentifier", "DBSnapshotIdentifier", "DBInstanceClass", "VpcSecurityGroupIds", "DBSubnetGroupName", "PubliclyAccessible", "CopyTagsToSnapshot", "Tags"],
    ("rds", "delete_db_instance"): ["DBInstanceIdentifier", "SkipFinalSnapshot", "FinalDBSnapshotIdentifier", "DeleteAutomatedBackups"],
    ("rds", "describe_db_instances"): ["DBInstanceIdentifier"],
    ("rds", "describe_db_snapshots"): ["DBInstanceIdentifier", "DBSnapshotIdentifier", "SnapshotType", "Marker"],
    ("rds", "delete_db_snapshot"): ["DBSnapshotIdentifier"],
    ("rds", "create_db_subnet_group"): ["DBSubnetGroupName", "DBSubnetGroupDescription", "SubnetIds", "Tags"],
    ("rds", "delete_db_subnet_group"): ["DBSubnetGroupName"],
    ("rds", "describe_db_subnet_groups"): ["DBSubnetGroupName"],
    ("ec2", "create_security_group"): ["GroupName", "Description", "VpcId", "TagSpecifications"],
    ("ec2", "authorize_security_group_ingress"): ["GroupId", "IpPermissions", "IpPermissions.IpProtocol", "IpPermissions.FromPort", "IpPermissions.ToPort", "IpPermissions.UserIdGroupPairs.GroupId"],
    ("ec2", "revoke_security_group_ingress"): ["GroupId", "IpPermissions", "IpPermissions.IpProtocol", "IpPermissions.FromPort", "IpPermissions.ToPort", "IpPermissions.UserIdGroupPairs.GroupId"],
    ("ec2", "delete_security_group"): ["GroupId"],
    ("ec2", "describe_security_groups"): ["GroupIds", "Filters"],
    ("ec2", "describe_vpcs"): ["Filters"],
    ("ec2", "describe_subnets"): ["Filters"],
    ("secretsmanager", "create_secret"): ["Name", "SecretString", "Tags"],
    ("secretsmanager", "delete_secret"): ["SecretId", "ForceDeleteWithoutRecovery"],
    ("secretsmanager", "describe_secret"): ["SecretId"],
    ("secretsmanager", "put_secret_value"): ["SecretId", "SecretString"],
    ("secretsmanager", "get_secret_value"): ["SecretId"],
    ("ecs", "create_express_gateway_service"): ["networkConfiguration", "networkConfiguration.securityGroups", "networkConfiguration.subnets", "primaryContainer.secrets", "primaryContainer.secrets.name", "primaryContainer.secrets.valueFrom"],
    ("ecs", "update_express_gateway_service"): ["networkConfiguration", "primaryContainer.secrets"],
    ("ecs", "describe_services"): ["cluster", "services"],
}

# 응답에서 읽는 이름
OUTPUT_MEMBERS={
    ("rds", "describe_db_instances"): ["DBInstances.DBInstanceStatus", "DBInstances.Endpoint.Address", "DBInstances.Endpoint.Port", "DBInstances.DBInstanceArn"],
    ("rds", "create_db_instance"): ["DBInstance.DBInstanceArn"],
    ("rds", "describe_db_snapshots"): ["DBSnapshots.DBSnapshotIdentifier", "DBSnapshots.Status", "Marker"],
    ("ec2", "create_security_group"): ["GroupId"],
    ("ec2", "describe_security_groups"): ["SecurityGroups.GroupId", "SecurityGroups.GroupName"],
    ("ec2", "describe_subnets"): ["Subnets.SubnetId", "Subnets.VpcId", "Subnets.AvailabilityZone"],
    ("ec2", "describe_vpcs"): ["Vpcs.VpcId", "Vpcs.IsDefault"],
    ("secretsmanager", "create_secret"): ["ARN"],
    ("secretsmanager", "get_secret_value"): ["SecretString"],
    ("ecs", "describe_express_gateway_service"): ["service.activeConfigurations.networkConfiguration.securityGroups", "service.activeConfigurations.networkConfiguration.subnets"],
}

# 기다리기에 쓰는 waiter
WAITERS={
    "rds": ["db_instance_available", "db_instance_deleted", "db_snapshot_available"],
}

SESSION=botocore.session.get_session()


# 서비스 모델에서 파이썬 메서드 이름에 맞는 작업 모델을 찾는다
def find_operation(service:str, method:str):
    model=SESSION.get_service_model(service)
    for name in model.operation_names:
        if xform_name(name) == method:
            return model.operation_model(name)
    raise AssertionError(f"{service}.{method}: 서비스 모델에 없는 호출")


# 점으로 이어진 경로가 구조체/목록 안쪽까지 있는지 본다
def has_path(shape, path:str) -> bool:
    for part in path.split("."):
        while shape.type_name == "list":
            shape=shape.member
        if shape.type_name != "structure" or part not in shape.members:
            return False
        shape=shape.members[part]
    return True


@pytest.mark.parametrize("service,method", sorted(INPUT_MEMBERS))
def test_signature_members_exist(service, method):
    op=find_operation(service, method)
    missing=[name for name in INPUT_MEMBERS[(service, method)] if not has_path(op.input_shape, name)]
    assert not missing, f"{service}.{method} 입력에 없는 이름: {missing}"


@pytest.mark.parametrize("service,method", sorted(OUTPUT_MEMBERS))
def test_response_members_exist(service, method):
    op=find_operation(service, method)
    missing=[name for name in OUTPUT_MEMBERS[(service, method)] if not has_path(op.output_shape, name)]
    assert not missing, f"{service}.{method} 응답에 없는 이름: {missing}"


@pytest.mark.parametrize("service", sorted(WAITERS))
def test_waiters_exist(service):
    model=SESSION.get_waiter_model(service)
    missing=[name for name in WAITERS[service] if name not in [xform_name(n) for n in model.waiter_names]]
    assert not missing, f"{service} waiter 없음: {missing}"


# 시험 자체가 틀린 이름을 잡는지 확인한다
def test_signature_check_rejects_wrong_names():
    op=find_operation("rds", "create_db_instance")
    assert has_path(op.input_shape, "DBInstanceIdentifier")
    assert not has_path(op.input_shape, "DbInstanceIdentifier")
    assert not has_path(op.input_shape, "VpcSecurityGroups")
    with pytest.raises(AssertionError):
        find_operation("rds", "create_database")
