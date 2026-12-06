from botocore.exceptions import ClientError, BotoCoreError

from features.express.services import Express_Service

# Express 인자 - 비밀(secrets)·네트워크 설정, 작업 보안그룹 읽기 (가짜 세션, 실제 AWS 호출 없음)

IMAGE_URI="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234"
ROLES=("arn:aws:iam::1:role/exec", "arn:aws:iam::1:role/infra")


class Fake_Ecs:

    def __init__(self, described=None, describe_error=None):
        self.create_kwargs=[]
        self.update_kwargs=[]
        self.described=described
        self.describe_error=describe_error

    def create_express_gateway_service(self, **kwargs):
        self.create_kwargs.append(kwargs)
        return {"service": {"serviceArn": "arn:svc", "serviceName": kwargs["serviceName"]}}

    def update_express_gateway_service(self, **kwargs):
        self.update_kwargs.append(kwargs)

    def describe_express_gateway_service(self, **kwargs):
        if self.describe_error is not None:
            raise self.describe_error
        return self.described


class Fake_Session:

    def __init__(self, ecs):
        self.ecs=ecs

    def client(self, name):
        return self.ecs


def test_express_create_passes_secrets_and_network():
    ecs=Fake_Ecs()
    network={"securityGroups": ["sg-1"]}

    Express_Service.services_express_create(Fake_Session(ecs), "dw-r-1", IMAGE_URI, 8000, "/", environment={"A": "1"},
                                            role_arns=ROLES, secrets={"DATABASE_URL": "arn:secret:x:url::"}, network=network)

    sent=ecs.create_kwargs[0]
    assert sent["primaryContainer"]["secrets"] == [{"name": "DATABASE_URL", "valueFrom": "arn:secret:x:url::"}]
    assert sent["primaryContainer"]["environment"] == [{"name": "A", "value": "1"}]
    assert sent["networkConfiguration"] == {"securityGroups": ["sg-1"]}


def test_express_create_omits_secrets_and_network_when_none_or_empty():
    ecs=Fake_Ecs()

    Express_Service.services_express_create(Fake_Session(ecs), "dw-r-1", IMAGE_URI, 8000, "/", role_arns=ROLES)
    Express_Service.services_express_create(Fake_Session(ecs), "dw-r-2", IMAGE_URI, 8000, "/", role_arns=ROLES, secrets={}, network={})

    for sent in ecs.create_kwargs:
        assert "secrets" not in sent["primaryContainer"]
        assert "networkConfiguration" not in sent


def test_express_update_resends_environment_and_secrets_together():
    ecs=Fake_Ecs()

    Express_Service.services_express_update(Fake_Session(ecs), "arn:svc", IMAGE_URI, 8000, "/",
                                            environment={"A": "1"}, secrets={"DB_PASSWORD": "arn:secret:x:password::"})
    Express_Service.services_express_update(Fake_Session(ecs), "arn:svc", IMAGE_URI, 8000, "/")

    with_both, without=ecs.update_kwargs
    assert with_both["primaryContainer"]["environment"] == [{"name": "A", "value": "1"}]
    assert with_both["primaryContainer"]["secrets"] == [{"name": "DB_PASSWORD", "valueFrom": "arn:secret:x:password::"}]
    assert "secrets" not in without["primaryContainer"] and "networkConfiguration" not in without


def described(*group_lists):
    return {"service": {"serviceArn": "arn:svc", "activeConfigurations": [
        {"networkConfiguration": {"securityGroups": groups}} if groups is not None else {} for groups in group_lists]}}


def test_task_security_groups_union_keeps_order_without_duplicates():
    ecs=Fake_Ecs(described=described(["sg-b", "sg-a"], ["sg-a", "sg-c"]))

    assert Express_Service.services_express_task_security_groups(Fake_Session(ecs), "arn:svc") == ["sg-b", "sg-a", "sg-c"]


def test_task_security_groups_empty_when_absent():
    assert Express_Service.services_express_task_security_groups(Fake_Session(Fake_Ecs(described={"service": {}})), "arn:svc") == []
    assert Express_Service.services_express_task_security_groups(Fake_Session(Fake_Ecs(described=described(None))), "arn:svc") == []
    assert Express_Service.services_express_task_security_groups(
        Fake_Session(Fake_Ecs(described={"service": {"activeConfigurations": [{"networkConfiguration": {}}]}})), "arn:svc") == []


def test_task_security_groups_empty_on_aws_errors():
    client_error=ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "DescribeExpressGatewayService")

    assert Express_Service.services_express_task_security_groups(Fake_Session(Fake_Ecs(describe_error=client_error)), "arn:svc") == []
    assert Express_Service.services_express_task_security_groups(Fake_Session(Fake_Ecs(describe_error=BotoCoreError())), "arn:svc") == []
