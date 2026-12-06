import json
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from features.databases import services as db_module
from features.databases.scheme import Database_Need, Database_Handles, Database_Endpoint
from features.databases.services import Database_Service, Database_Error

# RDS 만들기 - 가짜 세션이 호출 인자를 모두 기록한다 (실제 AWS 호출 없음)

TAG_KEY="managed-by"
TAG_VALUE="deploy-wizard"
NAMES=Database_Service.services_database_names(7)


# 오류 응답을 가진 ClientError
def client_error(code:str, message:str="") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}}, "Op")


# 호출을 기록하고 정해 둔 오류를 던지는 가짜 AWS 세션 - 서비스 클라이언트 셋을 한 객체가 겸한다
class Fake_Aws:

    def __init__(self, subnets=None, vpcs=None, fail=None, existing_secret_password="old-secret-pw"):
        self.calls=[]
        self.fail=fail or {}
        self.vpcs=[{"VpcId": "vpc-1", "IsDefault": True}] if vpcs is None else vpcs
        self.subnets=[{"SubnetId": "subnet-a", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2a"},
                      {"SubnetId": "subnet-b", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2b"},
                      {"SubnetId": "subnet-c", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2b"}] if subnets is None else subnets
        self.existing_secret_password=existing_secret_password
        self.secret_value=None
        self.statuses=[]

    # 세션처럼 서비스 이름으로 클라이언트를 돌려준다
    def client(self, name):
        return Fake_Client(self, name)


class Fake_Client:

    def __init__(self, aws:Fake_Aws, service:str):
        self.aws=aws
        self.service=service

    def __getattr__(self, method):
        def call(**kwargs):
            self.aws.calls.append((self.service, method, kwargs))
            error=self.aws.fail.get(method)
            if error is not None:
                raise error
            return getattr(self, f"do_{method}")(**kwargs)
        return call

    def do_describe_vpcs(self, **kw):
        return {"Vpcs": self.aws.vpcs}

    def do_describe_subnets(self, **kw):
        return {"Subnets": self.aws.subnets}

    def do_create_db_subnet_group(self, **kw):
        return {}

    def do_create_security_group(self, **kw):
        return {"GroupId": "sg-new"}

    def do_describe_security_groups(self, **kw):
        return {"SecurityGroups": [{"GroupId": "sg-existing", "GroupName": NAMES.sg_name}]}

    def do_authorize_security_group_ingress(self, **kw):
        return {}

    def do_create_secret(self, **kw):
        self.aws.secret_value=kw["SecretString"]
        return {"ARN": "arn:aws:secretsmanager:ap-northeast-2:1:secret:new"}

    def do_describe_secret(self, **kw):
        return {"ARN": "arn:aws:secretsmanager:ap-northeast-2:1:secret:existing"}

    def do_get_secret_value(self, **kw):
        if self.aws.secret_value is None:
            self.aws.secret_value=json.dumps({"username": "appuser", "password": self.aws.existing_secret_password})
        return {"SecretString": self.aws.secret_value}

    def do_put_secret_value(self, **kw):
        self.aws.secret_value=kw["SecretString"]
        return {}

    def do_create_db_instance(self, **kw):
        return {"DBInstance": {"DBInstanceIdentifier": kw["DBInstanceIdentifier"]}}

    def do_describe_db_instances(self, **kw):
        item=self.aws.statuses.pop(0) if len(self.aws.statuses) > 1 else self.aws.statuses[0]
        if isinstance(item, Exception):
            raise item
        return {"DBInstances": [item]}


# 호출 이름으로 기록을 찾는다
def calls_of(aws:Fake_Aws, method:str) -> list[dict]:
    return [kw for _, m, kw in aws.calls if m == method]


# 진행 문구 수집
def collector() -> tuple[list[str], object]:
    messages=[]
    return messages, messages.append


# 시계를 흉내 내는 가짜 time - sleep 이 시계를 앞으로 보낸다
class Fake_Time:

    def __init__(self):
        self.now=0.0
        self.sleeps=[]

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now+=seconds


@pytest.fixture
def fake_time(monkeypatch):
    fake=Fake_Time()
    monkeypatch.setattr(db_module, "time", fake)
    return fake


def has_managed_tag(tags) -> bool:
    return {"Key": TAG_KEY, "Value": TAG_VALUE} in tags


def test_provision_creates_tagged_private_encrypted_instance():
    aws=Fake_Aws()
    messages, progress=collector()

    handles=Database_Service.services_database_provision(aws, NAMES, progress)

    assert handles == Database_Handles(security_group_id="sg-new", subnet_group_name=NAMES.subnet_group,
                                       secret_arn="arn:aws:secretsmanager:ap-northeast-2:1:secret:new", identifier=NAMES.identifier)
    instance=calls_of(aws, "create_db_instance")[0]
    assert instance["PubliclyAccessible"] is False
    assert instance["StorageEncrypted"] is True
    assert instance["Engine"] == "postgres"
    assert instance["DBName"] == db_module.DB_NAME
    assert instance["DBInstanceClass"] == db_module.DB_INSTANCE_CLASS
    assert instance["AllocatedStorage"] == db_module.DB_STORAGE_GB
    assert instance["MasterUsername"] == "appuser"
    assert instance["VpcSecurityGroupIds"] == ["sg-new"]
    assert instance["DBSubnetGroupName"] == NAMES.subnet_group
    assert has_managed_tag(instance["Tags"])
    # 모든 만들기 호출에 태그가 붙는다 (서비스마다 모양이 다르다)
    assert has_managed_tag(calls_of(aws, "create_db_subnet_group")[0]["Tags"])
    assert has_managed_tag(calls_of(aws, "create_secret")[0]["Tags"])
    sg_spec=calls_of(aws, "create_security_group")[0]["TagSpecifications"]
    assert sg_spec[0]["ResourceType"] == "security-group" and has_managed_tag(sg_spec[0]["Tags"])
    # 보안그룹에는 만들 때 들어오는 규칙이 없다
    assert calls_of(aws, "authorize_security_group_ingress") == []
    assert messages


def test_provision_uses_default_vpc_subnets_in_distinct_azs():
    aws=Fake_Aws()

    Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert calls_of(aws, "describe_vpcs")[0]["Filters"] == [{"Name": "isDefault", "Values": ["true"]}]
    assert calls_of(aws, "describe_subnets")[0]["Filters"] == [{"Name": "vpc-id", "Values": ["vpc-1"]}]
    group=calls_of(aws, "create_db_subnet_group")[0]
    assert sorted(group["SubnetIds"]) == ["subnet-a", "subnet-b"]
    assert calls_of(aws, "create_security_group")[0]["VpcId"] == "vpc-1"


def test_provision_password_only_in_secret_and_instance_never_in_messages():
    aws=Fake_Aws(fail={"create_db_instance": client_error("InternalFailure", "boom")})
    messages, progress=collector()

    with pytest.raises(Database_Error) as caught:
        Database_Service.services_database_provision(aws, NAMES, progress)

    secret=json.loads(calls_of(aws, "create_secret")[0]["SecretString"])
    password=secret["password"]
    assert secret["username"] == "appuser" and len(password) >= 24
    assert calls_of(aws, "create_db_instance")[0]["MasterUserPassword"] == password
    assert password not in " ".join(messages)
    assert password not in str(caught.value)
    assert any(password in str(kw) for kw in calls_of(aws, "create_secret"))


def test_provision_error_message_hides_password_echoed_by_aws():
    aws=Fake_Aws()
    messages, progress=collector()
    original=Fake_Client.do_create_db_instance

    def leaky(self, **kw):
        raise client_error("InvalidParameterValue", f"bad password {kw['MasterUserPassword']} here")
    Fake_Client.do_create_db_instance=leaky
    try:
        with pytest.raises(Database_Error) as caught:
            Database_Service.services_database_provision(aws, NAMES, progress)
    finally:
        Fake_Client.do_create_db_instance=original

    password=json.loads(calls_of(aws, "create_secret")[0]["SecretString"])["password"]
    assert password not in str(caught.value)
    assert password not in " ".join(messages)


@pytest.mark.parametrize("code", ["AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnauthorizedAccess"])
def test_provision_access_denied_maps_to_update_stack_message(code):
    aws=Fake_Aws(fail={"create_db_subnet_group": client_error(code, "not allowed")})

    with pytest.raises(Database_Error) as caught:
        Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert "스택 업데이트" in str(caught.value)
    assert "권한" in str(caught.value)


@pytest.mark.parametrize("code", ["InstanceQuotaExceeded", "StorageQuotaExceeded", "SecurityGroupLimitExceeded", "SubnetGroupQuotaExceeded"])
def test_aws_error_quota_codes_map_to_quota_sentence(code):
    error=Database_Service.services_database_aws_error(client_error(code))

    assert isinstance(error, Database_Error)
    assert "한도" in str(error)


def test_aws_error_other_codes_keep_masked_short_message():
    error=Database_Service.services_database_aws_error(client_error("Weird", "something broke token=abc123def"))

    assert str(error).startswith("DB 준비 중 AWS 오류")
    assert "abc123def" not in str(error)


def test_provision_without_two_azs_raises_korean_error():
    aws=Fake_Aws(subnets=[{"SubnetId": "subnet-a", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2a"},
                          {"SubnetId": "subnet-b", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2a"}])

    with pytest.raises(Database_Error, match="서로 다른 가용 영역의 서브넷이 2개 이상"):
        Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert calls_of(aws, "create_db_instance") == []


def test_provision_without_default_vpc_raises_korean_error():
    aws=Fake_Aws(vpcs=[])

    with pytest.raises(Database_Error, match="기본 VPC"):
        Database_Service.services_database_provision(aws, NAMES, lambda m: None)


def test_provision_reuses_existing_security_group_subnet_group_and_instance():
    aws=Fake_Aws(fail={"create_security_group": client_error("InvalidGroup.Duplicate"),
                       "create_db_subnet_group": client_error("DBSubnetGroupAlreadyExists"),
                       "create_db_instance": client_error("DBInstanceAlreadyExists")})

    handles=Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert handles.security_group_id == "sg-existing"
    assert handles.subnet_group_name == NAMES.subnet_group
    assert handles.identifier == NAMES.identifier
    lookup=calls_of(aws, "describe_security_groups")[0]
    assert {"Name": "group-name", "Values": [NAMES.sg_name]} in lookup["Filters"]
    assert {"Name": "vpc-id", "Values": ["vpc-1"]} in lookup["Filters"]


def test_provision_reuses_existing_secret_and_its_password():
    aws=Fake_Aws(fail={"create_secret": client_error("ResourceExistsException")})

    handles=Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert handles.secret_arn.endswith(":existing")
    assert calls_of(aws, "create_db_instance")[0]["MasterUserPassword"] == "old-secret-pw"


def test_allow_from_adds_group_reference_ingress_on_5432():
    aws=Fake_Aws()

    Database_Service.services_database_allow_from(aws, "sg-db", "sg-svc")

    kw=calls_of(aws, "authorize_security_group_ingress")[0]
    assert kw["GroupId"] == "sg-db"
    assert kw["IpPermissions"] == [{"IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432, "UserIdGroupPairs": [{"GroupId": "sg-svc"}]}]


def test_allow_from_self_reference_and_duplicate_is_ignored():
    aws=Fake_Aws(fail={"authorize_security_group_ingress": client_error("InvalidPermission.Duplicate")})

    Database_Service.services_database_allow_from(aws, "sg-db", "sg-db", port=5433)

    kw=calls_of(aws, "authorize_security_group_ingress")[0]
    assert kw["IpPermissions"][0]["UserIdGroupPairs"] == [{"GroupId": "sg-db"}]
    assert kw["IpPermissions"][0]["FromPort"] == 5433


def test_allow_from_other_errors_become_database_error():
    aws=Fake_Aws(fail={"authorize_security_group_ingress": client_error("UnauthorizedOperation")})

    with pytest.raises(Database_Error, match="스택 업데이트"):
        Database_Service.services_database_allow_from(aws, "sg-db", "sg-svc")


def test_task_sg_params_returns_express_network_configuration():
    handles=Database_Handles(security_group_id="sg-db", subnet_group_name="sng", secret_arn="arn", identifier="dw-db-7")

    assert Database_Service.services_database_task_sg_params(handles) == {"securityGroups": ["sg-db"]}


def test_network_strategy_default_is_read_service_sg():
    assert db_module.DB_NETWORK_STRATEGY == "read_service_sg"


def test_wait_available_returns_endpoint(fake_time):
    aws=Fake_Aws()
    aws.statuses=[{"DBInstanceStatus": "creating"}, {"DBInstanceStatus": "backing-up"},
                  {"DBInstanceStatus": "available", "Endpoint": {"Address": "db.example.rds.amazonaws.com", "Port": 5432}}]
    messages, progress=collector()

    endpoint=Database_Service.services_database_wait_available(aws, NAMES.identifier, progress)

    assert endpoint == Database_Endpoint(host="db.example.rds.amazonaws.com", port=5432)
    assert calls_of(aws, "describe_db_instances")[0]["DBInstanceIdentifier"] == NAMES.identifier
    assert len(fake_time.sleeps) == 2
    assert all(s == db_module.settings.deploy_poll_seconds for s in fake_time.sleeps)
    assert messages


def test_wait_available_keeps_polling_until_endpoint_present_and_tolerates_not_found(fake_time):
    aws=Fake_Aws()
    aws.statuses=[client_error("DBInstanceNotFound"), {"DBInstanceStatus": "available"},
                  {"DBInstanceStatus": "available", "Endpoint": {"Address": "h", "Port": 5432}}]

    endpoint=Database_Service.services_database_wait_available(aws, NAMES.identifier, lambda m: None)

    assert endpoint.host == "h"


def test_wait_available_times_out_in_korean(fake_time):
    aws=Fake_Aws()
    aws.statuses=[{"DBInstanceStatus": "creating"}]

    with pytest.raises(Database_Error, match="시간"):
        Database_Service.services_database_wait_available(aws, NAMES.identifier, lambda m: None, timeout_seconds=60)

    assert fake_time.now >= 60


@pytest.mark.parametrize("status", ["failed", "incompatible-network", "incompatible-parameters", "deleting", "stopped", "stopping"])
def test_wait_available_bad_status_raises(fake_time, status):
    aws=Fake_Aws()
    aws.statuses=[{"DBInstanceStatus": status}]

    with pytest.raises(Database_Error, match=status):
        Database_Service.services_database_wait_available(aws, NAMES.identifier, lambda m: None)


def test_publish_url_rewrites_secret_with_url_only_for_url_style():
    aws=Fake_Aws()
    aws.secret_value=json.dumps({"username": "appuser", "password": "pw-abc_123"})
    need=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
    messages, progress=collector()

    Database_Service.services_database_publish_url(aws, "arn:secret", need, Database_Endpoint(host="h.example", port=5432), "appdb", on_progress=progress)

    put=calls_of(aws, "put_secret_value")
    assert len(put) == 1 and put[0]["SecretId"] == "arn:secret"
    stored=json.loads(put[0]["SecretString"])
    assert stored == {"username": "appuser", "password": "pw-abc_123", "url": "postgresql://appuser:pw-abc_123@h.example:5432/appdb"}
    assert "pw-abc_123" not in " ".join(messages)


def test_publish_url_skips_parts_style():
    aws=Fake_Aws()
    need=Database_Need(engine="postgres", env_style="parts", env_names=["DB_HOST"], parts={"host": "DB_HOST"})

    Database_Service.services_database_publish_url(aws, "arn:secret", need, Database_Endpoint(host="h", port=5432), "appdb")

    assert aws.calls == []


# 깨진 비밀 - 빈 값, JSON 아님, password 없음. 값 글자가 오류 문구에 나오면 안 된다
BROKEN_SECRETS=["", "not json at all LEAK-VALUE", json.dumps({"username": "appuser", "note": "LEAK-VALUE"}), json.dumps(["LEAK-VALUE"])]


@pytest.mark.parametrize("broken", BROKEN_SECRETS)
def test_provision_reused_secret_broken_raises_database_error(broken):
    aws=Fake_Aws(fail={"create_secret": client_error("ResourceExistsException")})
    aws.secret_value=broken

    with pytest.raises(Database_Error) as caught:
        Database_Service.services_database_provision(aws, NAMES, lambda m: None)

    assert NAMES.secret_name in str(caught.value)
    assert "LEAK-VALUE" not in str(caught.value)
    assert calls_of(aws, "create_db_instance") == []


@pytest.mark.parametrize("broken", BROKEN_SECRETS)
def test_publish_url_broken_secret_raises_database_error(broken):
    aws=Fake_Aws()
    aws.secret_value=broken
    need=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])

    with pytest.raises(Database_Error) as caught:
        Database_Service.services_database_publish_url(aws, "arn:secret", need, Database_Endpoint(host="h", port=5432), "appdb")

    assert "arn:secret" in str(caught.value)
    assert "LEAK-VALUE" not in str(caught.value)
    assert calls_of(aws, "put_secret_value") == []


@pytest.mark.parametrize("code", ["Throttling", "ThrottlingException", "RequestLimitExceeded"])
def test_wait_available_tolerates_throttling(fake_time, code):
    aws=Fake_Aws()
    aws.statuses=[client_error(code), {"DBInstanceStatus": "available", "Endpoint": {"Address": "h", "Port": 5432}}]

    endpoint=Database_Service.services_database_wait_available(aws, NAMES.identifier, lambda m: None)

    assert endpoint.host == "h"
    assert len(fake_time.sleeps) == 1


def test_wait_available_botocore_error_becomes_database_error(fake_time):
    from botocore.exceptions import EndpointConnectionError
    aws=Fake_Aws()
    aws.statuses=[EndpointConnectionError(endpoint_url="https://rds.example")]

    with pytest.raises(Database_Error, match="DB 준비 중 AWS 오류"):
        Database_Service.services_database_wait_available(aws, NAMES.identifier, lambda m: None)


def test_allow_from_botocore_error_becomes_database_error():
    from botocore.exceptions import EndpointConnectionError
    aws=Fake_Aws(fail={"authorize_security_group_ingress": EndpointConnectionError(endpoint_url="https://ec2.example")})

    with pytest.raises(Database_Error, match="DB 준비 중 AWS 오류"):
        Database_Service.services_database_allow_from(aws, "sg-db", "sg-svc")
