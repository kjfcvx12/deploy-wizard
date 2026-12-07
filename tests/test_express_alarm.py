from pathlib import Path

from botocore.exceptions import ClientError

import features.accounts.services as accounts_module
from features.express.services import Express_Service


ARN="arn:aws:ecs:ap-northeast-2:123456789012:service/default/dw-x"


class Fake_Ecs:
    def __init__(self, deployment_configuration:dict):
        self.deployment_configuration=deployment_configuration
        self.calls=[]

    def describe_services(self, cluster, services):
        self.calls.append({"cluster": cluster, "services": list(services)})
        return {"services": [{"serviceArn": services[0], "deploymentConfiguration": self.deployment_configuration}], "failures": []}


class Fake_Cloudwatch:
    def __init__(self, states:dict, denied:bool=False):
        # states: 경보 이름 -> OK|ALARM|INSUFFICIENT_DATA
        self.states=states
        self.denied=denied
        self.calls=[]

    def describe_alarms(self, AlarmNames):
        self.calls.append({"AlarmNames": list(AlarmNames)})
        if self.denied:
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "DescribeAlarms")
        # 지표 수식 경보도 MetricAlarms 에 들어온다 (2026-12-06 실제 확인)
        return {"MetricAlarms": [{"AlarmName": name, "StateValue": self.states[name]} for name in AlarmNames],
                "CompositeAlarms": []}


class Fake_Session:
    def __init__(self, ecs, cloudwatch):
        self.ecs=ecs
        self.cloudwatch=cloudwatch

    def client(self, name):
        return {"ecs": self.ecs, "cloudwatch": self.cloudwatch}[name]


# 경보 설정이 들어 있는 deploymentConfiguration
def config_with_alarms(names:list[str]) -> dict:
    return {"alarms": {"alarmNames": names, "rollback": True, "enable": True}}


# 경보가 여러 개면 하나라도 ALARM 이면 ALARM
def test_alarm_state_alarm_when_any_alarm():
    names=["default/dw-x/RollbackAlarm", "other"]
    ecs=Fake_Ecs(config_with_alarms(names))
    cloudwatch=Fake_Cloudwatch({names[0]: "ALARM", names[1]: "OK"})

    assert Express_Service.services_express_rollback_alarm_state(Fake_Session(ecs, cloudwatch), ARN) == "ALARM"
    assert ecs.calls == [{"cluster": "default", "services": [ARN]}]
    assert cloudwatch.calls == [{"AlarmNames": names}]


# OK 와 INSUFFICIENT_DATA 는 경보가 꺼진 것으로 본다
def test_alarm_state_ok_and_insufficient_is_clear():
    names=["default/dw-x/RollbackAlarm", "other"]
    cloudwatch=Fake_Cloudwatch({names[0]: "OK", names[1]: "INSUFFICIENT_DATA"})

    assert Express_Service.services_express_rollback_alarm_state(Fake_Session(Fake_Ecs(config_with_alarms(names)), cloudwatch), ARN) == "OK"


# 템플릿 v4 계정(cloudwatch:DescribeAlarms 없음)은 모름(None) - 복구는 예전처럼 진행된다
def test_alarm_state_none_when_access_denied():
    names=["default/dw-x/RollbackAlarm"]
    cloudwatch=Fake_Cloudwatch({names[0]: "ALARM"}, denied=True)

    assert Express_Service.services_express_rollback_alarm_state(Fake_Session(Fake_Ecs(config_with_alarms(names)), cloudwatch), ARN) is None


# 배포 경보가 설정되지 않은 서비스는 모름(None) - 경보를 부르지도 않는다
def test_alarm_state_none_when_no_alarms_configured():
    cloudwatch=Fake_Cloudwatch({})
    ecs=Fake_Ecs({"deploymentCircuitBreaker": {"enable": True, "rollback": True}})

    assert Express_Service.services_express_rollback_alarm_state(Fake_Session(ecs, cloudwatch), ARN) is None
    assert cloudwatch.calls == []


# 클러스터가 없는 옛 형식 ARN 은 확인하지 않는다
def test_alarm_state_none_when_arn_without_cluster():
    ecs=Fake_Ecs(config_with_alarms(["a"]))
    arn="arn:aws:ecs:ap-northeast-2:123456789012:service/dw-x"

    assert Express_Service.services_express_rollback_alarm_state(Fake_Session(ecs, Fake_Cloudwatch({"a": "ALARM"})), arn) is None
    assert ecs.calls == []


# 템플릿 v5 - 버전 태그와 코드가 같고, 경보 읽기 권한 2개가 들어 있다
def test_alarm_template_v5_has_recovery_read():
    template=(Path(accounts_module.__file__).parent / "cloudformation" / "deploy_wizard_role.yaml").read_text(encoding="utf-8")

    assert accounts_module.TEMPLATE_VERSION >= 5
    assert f"- Key: {accounts_module.TEMPLATE_VERSION_TAG}\n          Value: '{accounts_module.TEMPLATE_VERSION}'\n" in template
    assert "Sid: RecoveryRead" in template
    assert "- cloudwatch:DescribeAlarms" in template
    assert "- ecs:DescribeServices" in template
