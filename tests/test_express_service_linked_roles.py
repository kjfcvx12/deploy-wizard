from botocore.exceptions import ClientError

from features.express.services import Express_Service, ECS_SERVICE_LINKED_ROLE_SERVICES

# 새 계정에는 ECS·로드밸런서·오토스케일링 서비스 연결 역할이 없다 - 서비스를 만들기 전에 없는 것만 만든다 (가짜 IAM, 실제 AWS 호출 없음)


class Fake_Iam:

    def __init__(self, errors=None):
        self.calls=[]
        self.errors=errors or {}

    def create_service_linked_role(self, AWSServiceName):
        self.calls.append(AWSServiceName)
        error=self.errors.get(AWSServiceName)
        if error is not None:
            raise error
        return {"Role": {"RoleName": f"Role-{AWSServiceName}"}}


class Fake_Session:

    def __init__(self, iam):
        self.iam=iam

    def client(self, name):
        assert name == "iam"
        return self.iam


def client_error(code, message):
    return ClientError({"Error": {"Code": code, "Message": message}}, "CreateServiceLinkedRole")


# 세 서비스 모두에 대해 만들기를 시도하고, 만든 역할 이름을 돌려준다
def test_service_linked_roles_creates_all_three():
    iam=Fake_Iam()

    created=Express_Service.services_express_ensure_service_linked_roles(Fake_Session(iam))

    assert iam.calls == list(ECS_SERVICE_LINKED_ROLE_SERVICES)
    assert set(ECS_SERVICE_LINKED_ROLE_SERVICES) == {"ecs.amazonaws.com", "elasticloadbalancing.amazonaws.com", "ecs.application-autoscaling.amazonaws.com"}
    assert len(created) == 3


# 이미 있는 역할은 AWS 가 "이미 있음"으로 거절한다 - 오류 없이 넘어가고 나머지는 계속 만든다
def test_service_linked_roles_already_exists_is_fine():
    iam=Fake_Iam({"ecs.amazonaws.com": client_error("InvalidInput", "Service role name AWSServiceRoleForECS has been taken in this account, please try a different suffix.")})

    created=Express_Service.services_express_ensure_service_linked_roles(Fake_Session(iam))

    assert len(iam.calls) == 3
    assert created == ["Role-elasticloadbalancing.amazonaws.com", "Role-ecs.application-autoscaling.amazonaws.com"]


# 옛 템플릿(권한 없음)이면 만들 수 없다 - 배포를 막지 않고 건너뛴다 (뒤의 서비스 생성 오류가 안내한다)
def test_service_linked_roles_access_denied_is_skipped():
    denied=client_error("AccessDenied", "User is not authorized to perform: iam:CreateServiceLinkedRole")
    iam=Fake_Iam({service: denied for service in ECS_SERVICE_LINKED_ROLE_SERVICES})

    created=Express_Service.services_express_ensure_service_linked_roles(Fake_Session(iam))

    assert created == []
    assert len(iam.calls) == 3


# 예상 못 한 오류도 배포를 막지 않는다 (최선 노력)
def test_service_linked_roles_unexpected_error_does_not_raise():
    iam=Fake_Iam({"ecs.amazonaws.com": client_error("ServiceFailure", "boom")})

    created=Express_Service.services_express_ensure_service_linked_roles(Fake_Session(iam))

    assert len(created) == 2
