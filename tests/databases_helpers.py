import json

from botocore.exceptions import ClientError

# RDS 시험 공용 가짜 AWS - 호출 인자를 모두 기록한다 (실제 AWS 호출 없음)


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
        return {"SecurityGroups": [{"GroupId": "sg-existing", "GroupName": "dw-db-sg-7"}]}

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
