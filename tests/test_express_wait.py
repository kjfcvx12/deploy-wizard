from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from features.express import services as express_module
from features.express.services import Express_Service, Express_Error

# 갱신 뒤 대기는 갱신 시각(since) 이후에 생긴 배포만 본다 - 직전 배포의 SUCCESSFUL 로 바로 끝나면 안 된다 (2026-12-06 실제 확인)

SERVICE_ARN="arn:aws:ecs:ap-northeast-2:111111111111:service/default/dw-r-1"
SINCE=datetime(2026, 12, 6, 3, 0, 0, tzinfo=timezone.utc)
OLD_AT=SINCE - timedelta(seconds=60)
NEW_AT=SINCE + timedelta(seconds=3)


# 배포 한 건 - None 이면 목록이 비어 있는 것으로 본다
def deployment(arn:str, status:str, created_at:datetime, reason:str|None=None) -> dict:
    return {"serviceDeploymentArn": arn, "status": status, "createdAt": created_at, "statusReason": reason}


# 정해진 순서대로 배포 응답을 돌려주는 가짜 ECS 클라이언트
class Fake_Ecs:

    def __init__(self, script:list):
        self.script=list(script)
        self.current=None
        self.describes=0
        self.exceptions=SimpleNamespace(ClientError=ClientError)

    # 서비스는 늘 ACTIVE + 공개 주소
    def describe_express_gateway_service(self, serviceArn):
        self.describes+=1
        self.current=self.script.pop(0)
        return {"service": {
            "serviceArn": serviceArn, "serviceName": "dw-r-1", "status": {"statusCode": "ACTIVE"},
            "activeConfigurations": [{"ingressPaths": [{"accessType": "PUBLIC", "endpoint": "dw-r-1.example"}]}],
        }}

    # 이번 차례의 배포 하나 (없으면 빈 목록, 예외면 던진다)
    def list_service_deployments(self, service, maxResults):
        if isinstance(self.current, Exception):
            raise self.current
        if self.current is None:
            return {"serviceDeployments": []}
        return {"serviceDeployments": [{"serviceDeploymentArn": self.current["serviceDeploymentArn"]}]}

    # 이번 차례 배포의 상세
    def describe_service_deployments(self, serviceDeploymentArns):
        return {"serviceDeployments": [self.current]}


# session.client("ecs") 만 흉내 낸다
class Fake_Session:

    def __init__(self, ecs:Fake_Ecs):
        self.ecs=ecs

    def client(self, name:str):
        assert name == "ecs"
        return self.ecs


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(express_module.settings, "deploy_poll_seconds", 0)
    monkeypatch.setattr(express_module.time, "sleep", lambda _s: None)


def test_wait_ignores_previous_deployment_before_since():
    old=deployment("arn:dep/old", "SUCCESSFUL", OLD_AT)
    ecs=Fake_Ecs([old, old, deployment("arn:dep/new", "IN_PROGRESS", NEW_AT), deployment("arn:dep/new", "SUCCESSFUL", NEW_AT)])
    messages=[]

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, messages.append, since=SINCE)

    assert status.deployment_status == "SUCCESSFUL"
    assert status.deployment_created_at == NEW_AT
    assert ecs.describes == 4
    assert any("배포 시작 대기" in m for m in messages)


# 이 PC 시계가 AWS 보다 빠르면 새 배포의 createdAt 이 since 보다 조금 이르다 - 여유(10초) 안이면 새 배포로 본다
def test_wait_accepts_new_deployment_slightly_before_since_clock_skew():
    skewed_at=SINCE - timedelta(seconds=5)
    ecs=Fake_Ecs([deployment("arn:dep/new", "SUCCESSFUL", skewed_at)])

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, since=SINCE)

    assert status.deployment_created_at == skewed_at and ecs.describes == 1


def test_wait_without_since_keeps_old_behaviour():
    ecs=Fake_Ecs([deployment("arn:dep/old", "SUCCESSFUL", OLD_AT)])

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN)

    assert status.deployment_status == "SUCCESSFUL" and status.deployment_created_at == OLD_AT
    assert ecs.describes == 1


def test_wait_new_deployment_rolled_back_raises():
    reason="Service deployment rolled back because of one or more active alarms."
    ecs=Fake_Ecs([deployment("arn:dep/new", "ROLLBACK_SUCCESSFUL", NEW_AT, reason)])

    with pytest.raises(Express_Error) as e:
        Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, since=SINCE)

    assert "ROLLBACK_SUCCESSFUL" in str(e.value) and reason in str(e.value)


# 이전 배포가 실패로 끝나 있었어도 since 앞이면 실패로 보지 않는다
def test_wait_previous_failed_deployment_before_since_is_ignored():
    ecs=Fake_Ecs([deployment("arn:dep/old", "ROLLBACK_SUCCESSFUL", OLD_AT, "옛 실패"), deployment("arn:dep/new", "SUCCESSFUL", NEW_AT)])

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, since=SINCE)

    assert status.deployment_created_at == NEW_AT and ecs.describes == 2


def test_wait_no_deployment_listed_keeps_polling():
    ecs=Fake_Ecs([None, None, deployment("arn:dep/new", "SUCCESSFUL", NEW_AT)])

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, since=SINCE)

    assert status.deployment_status == "SUCCESSFUL" and ecs.describes == 3


# 배포 목록 조회가 잠깐 실패해도 계속 기다린다
def test_wait_list_error_keeps_polling():
    error=ClientError({"Error": {"Code": "ServiceNotFoundException", "Message": "not yet"}}, "ListServiceDeployments")
    ecs=Fake_Ecs([error, deployment("arn:dep/new", "SUCCESSFUL", NEW_AT)])

    status=Express_Service.services_express_wait(Fake_Session(ecs), SERVICE_ARN, since=SINCE)

    assert status.deployment_created_at == NEW_AT and ecs.describes == 2
