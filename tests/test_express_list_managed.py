import pytest
from botocore.exceptions import ClientError

from features.express.services import Express_Service


ACCOUNT="123456789012"


# 서비스 ARN 만들기 - 클러스터가 없으면 옛 형식
def arn_service(name:str, cluster:str|None="default") -> str:
    path=f"{cluster}/{name}" if cluster else name
    return f"arn:aws:ecs:ap-northeast-2:{ACCOUNT}:service/{path}"


class Fake_Paginator:
    def __init__(self, arns, asked=None):
        self.arns=arns
        self.asked=asked if asked is not None else []

    def paginate(self, **kwargs):
        self.asked.append(kwargs)
        # 페이지를 둘로 쪼개 돌려준다 (arn 이 (arn, 태그) 쌍이면 태그도 붙인다)
        items=[{"ResourceARN": arn[0], "Tags": arn[1]} if isinstance(arn, tuple) else {"ResourceARN": arn} for arn in self.arns]
        half=len(items) // 2
        return [{"ResourceTagMappingList": items[:half]}, {"ResourceTagMappingList": items[half:]}]


class Fake_Tagging:
    def __init__(self, arns):
        self.arns=arns
        self.asked=[]

    def get_paginator(self, name):
        assert name == "get_resources"
        return Fake_Paginator(self.arns, self.asked)


class Fake_Ecs:
    def __init__(self, states:dict, raise_error:bool=False):
        # states: 서비스 ARN -> ACTIVE|DRAINING|INACTIVE|MISSING
        self.states=states
        self.raise_error=raise_error
        self.calls=[]

    def describe_services(self, cluster, services):
        self.calls.append({"cluster": cluster, "services": list(services)})
        assert len(services) <= 10
        if self.raise_error:
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "DescribeServices")

        found=[]
        failures=[]
        for arn in services:
            state=self.states.get(arn, "MISSING")
            if state == "MISSING":
                failures.append({"arn": arn, "reason": "MISSING"})
            else:
                found.append({"serviceArn": arn, "status": state})
        return {"services": found, "failures": failures}


class Fake_Session:
    def __init__(self, arns, ecs):
        self.tagging=Fake_Tagging(arns)
        self.ecs=ecs

    def client(self, name):
        if name == "resourcegroupstaggingapi":
            return self.tagging
        if name == "ecs":
            return self.ecs
        raise AssertionError(name)


# 삭제가 끝난(INACTIVE) 서비스는 정리 대상에서 뺀다
def test_express_list_managed_excludes_inactive():
    arn=arn_service("dw-gone")
    session=Fake_Session([arn], Fake_Ecs({arn: "INACTIVE"}))

    assert Express_Service.services_express_list_managed(session) == []


# ACTIVE 와 DRAINING 은 아직 끝나지 않았으니 그대로 보인다
def test_express_list_managed_keeps_active_and_draining():
    active=arn_service("dw-live")
    draining=arn_service("dw-draining")
    session=Fake_Session([active, draining], Fake_Ecs({active: "ACTIVE", draining: "DRAINING"}))

    result=Express_Service.services_express_list_managed(session)

    assert {item.arn for item in result} == {active, draining}
    assert all(item.kind == "ecs_service" for item in result)


# describe 가 MISSING 으로 돌려주면 서비스가 이미 없는 것이니 뺀다
def test_express_list_managed_excludes_missing():
    arn=arn_service("dw-vanished")
    session=Fake_Session([arn], Fake_Ecs({}))

    assert Express_Service.services_express_list_managed(session) == []


# 그 밖의 실패 사유는 확신할 수 없으니 남겨 둔다
def test_express_list_managed_keeps_unknown_failure():
    arn=arn_service("dw-odd")

    class Odd_Ecs(Fake_Ecs):
        def describe_services(self, cluster, services):
            return {"services": [], "failures": [{"arn": services[0], "reason": "SOMETHING_ELSE"}]}

    session=Fake_Session([arn], Odd_Ecs({}))

    assert [item.arn for item in Express_Service.services_express_list_managed(session)] == [arn]


# ECR 리포지토리는 describe_services 를 거치지 않고 그대로 나온다
def test_express_list_managed_ecr_unaffected():
    repo=f"arn:aws:ecr:ap-northeast-2:{ACCOUNT}:repository/dw-app"
    ecs=Fake_Ecs({})
    session=Fake_Session([repo], ecs)

    result=Express_Service.services_express_list_managed(session)

    assert [(item.kind, item.arn, item.name) for item in result] == [("ecr_repository", repo, "dw-app")]
    assert ecs.calls == []


# 한 번에 10개까지만 묻고, 클러스터별로 나눈다
def test_express_list_managed_batches_by_cluster_and_ten():
    arns=[arn_service(f"dw-{i}", "default") for i in range(23)] + [arn_service("dw-x", "other")]
    states={arn: "ACTIVE" for arn in arns}
    ecs=Fake_Ecs(states)
    session=Fake_Session(arns, ecs)

    result=Express_Service.services_express_list_managed(session)

    assert len(result) == 24
    assert sorted(len(call["services"]) for call in ecs.calls if call["cluster"] == "default") == [3, 10, 10]
    assert [call["services"] for call in ecs.calls if call["cluster"] == "other"] == [[arns[-1]]]


# 클러스터 이름이 없는 옛 형식 ARN 은 죽지 않고 그대로 남긴다
def test_express_list_managed_old_arn_format_kept():
    arn=arn_service("dw-old", None)
    ecs=Fake_Ecs({})
    session=Fake_Session([arn], ecs)

    result=Express_Service.services_express_list_managed(session)

    assert [item.arn for item in result] == [arn]
    assert ecs.calls == []


# describe 호출이 막히면 상태를 모르니 전부 남겨 둔다 (지우지 못하는 쪽이 안전)
def test_express_list_managed_describe_error_keeps_all():
    arn=arn_service("dw-live")
    session=Fake_Session([arn], Fake_Ecs({arn: "INACTIVE"}, raise_error=True))

    assert [item.arn for item in Express_Service.services_express_list_managed(session)] == [arn]


# DB 자원(RDS 인스턴스·스냅샷·서브넷 그룹, 비밀, 보안그룹)도 태그 API 로 찾는다 - 필터 문자열은 ARN 에 들어 있는 서비스·종류 그대로
def test_list_managed_includes_rds_secret_sg_snapshot():
    instance=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:db:dw-db-7"
    snapshot=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:snapshot:dw-stop-7-20261207010101"
    subnet_group=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:subgrp:dw-db-sng-7"
    secret=f"arn:aws:secretsmanager:ap-northeast-2:{ACCOUNT}:secret:deploy-wizard/db-7-AbCdEf"
    group=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-0abc123"
    repo=f"arn:aws:ecr:ap-northeast-2:{ACCOUNT}:repository/dw-app"
    session=Fake_Session([instance, snapshot, subnet_group, secret, group, repo], Fake_Ecs({}))

    result=Express_Service.services_express_list_managed(session)

    asked=session.tagging.asked[0]
    assert {"ecs:service", "ecr:repository", "rds:db", "rds:snapshot", "rds:subgrp", "secretsmanager:secret", "ec2:security-group"} == set(asked["ResourceTypeFilters"])
    assert asked["TagFilters"] == [{"Key": "managed-by", "Values": ["deploy-wizard"]}]
    assert [(item.kind, item.arn, item.name) for item in result] == [
        ("rds_instance", instance, "dw-db-7"),
        ("rds_snapshot", snapshot, "dw-stop-7-20261207010101"),
        ("rds_subnet_group", subnet_group, "dw-db-sng-7"),
        ("secret", secret, "deploy-wizard/db-7"),
        ("security_group", group, "sg-0abc123"),
        ("ecr_repository", repo, "dw-app"),
    ]


# 알 수 없는 종류(자동 스냅샷 같은 것)는 어떤 종류로도 분류하지 않고 목록에서 뺀다 - 엉뚱한 지우기 경로로 가지 않게
def test_list_managed_skips_unknown_arn_types():
    automated=f"arn:aws:rds:ap-northeast-2:{ACCOUNT}:snapshot:rds:dw-db-7-2026-12-07-01-00"
    other=f"arn:aws:s3:::some-bucket"
    session=Fake_Session([automated, other], Fake_Ecs({}))

    assert Express_Service.services_express_list_managed(session) == []


# 출력용 한 줄 - 비밀은 ARN 대신 이름만 (ARN 에는 비밀 이름과 접미어가 그대로 있다), 나머지는 ARN
def test_resource_label_hides_secret_arn():
    secret=Express_Service.services_express_resource_of(f"arn:aws:secretsmanager:ap-northeast-2:{ACCOUNT}:secret:deploy-wizard/db-7-AbCdEf")
    repo=Express_Service.services_express_resource_of(f"arn:aws:ecr:ap-northeast-2:{ACCOUNT}:repository/dw-app")

    assert Express_Service.services_express_resource_label(secret) == "[secret] deploy-wizard/db-7"
    assert Express_Service.services_express_resource_label(repo) == f"[ecr_repository] arn:aws:ecr:ap-northeast-2:{ACCOUNT}:repository/dw-app"


# CloudFormation 스택이 만든 리소스(서버 스택 등)는 managed-by 태그가 있어도 목록에서 뺀다 - 정리 스크립트가 서버를 건드리지 않게
def test_express_list_managed_skips_cloudformation_stack_resources():
    sg=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-0abc"
    own=f"arn:aws:ec2:ap-northeast-2:{ACCOUNT}:security-group/sg-0def"
    session=Fake_Session([(sg, [{"Key": "aws:cloudformation:stack-name", "Value": "deploy-wizard-server"}]), (own, [{"Key": "managed-by", "Value": "deploy-wizard"}])], Fake_Ecs({}))

    assert [item.arn for item in Express_Service.services_express_list_managed(session)] == [own]
