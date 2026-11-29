import json

import pytest
from botocore.exceptions import ClientError

from shared.settings import settings

from scripts import publish_template
from features.accounts.services import TEMPLATE_VERSION


# 템플릿 공개 스크립트 - AWS 는 가짜 클라이언트. 실제 AWS 는 부르지 않는다

ACCOUNT="999999999999"
BUCKET=f"deploy-wizard-templates-{ACCOUNT}"
READ_CALLS={"head_bucket"}


def client_error(code:str, operation:str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class Fake_S3:
    def __init__(self, exists:bool=False, head_error:str|None=None):
        self.exists=exists
        self.head_error=head_error
        self.calls=[]

    def head_bucket(self, **kwargs):
        self.calls.append(("head_bucket", kwargs))
        if self.head_error:
            raise client_error(self.head_error, "HeadBucket")
        if not self.exists:
            raise client_error("404", "HeadBucket")
        return {}

    def create_bucket(self, **kwargs):
        self.calls.append(("create_bucket", kwargs))
        return {}

    def put_bucket_tagging(self, **kwargs):
        self.calls.append(("put_bucket_tagging", kwargs))

    def put_public_access_block(self, **kwargs):
        self.calls.append(("put_public_access_block", kwargs))

    def put_bucket_policy(self, **kwargs):
        self.calls.append(("put_bucket_policy", kwargs))

    def put_object(self, **kwargs):
        self.calls.append(("put_object", kwargs))

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def args(self, name:str) -> dict:
        return next(kwargs for call, kwargs in self.calls if call == name)


class Fake_Sts:
    def get_caller_identity(self):
        return {"Account": ACCOUNT}


class Fake_Session:
    def __init__(self, s3:Fake_S3):
        self.s3=s3
        self.clients=[]

    def client(self, name, **kwargs):
        self.clients.append(name)
        return {"s3": self.s3, "sts": Fake_Sts()}[name]


# 계획만 보기 - 읽기 호출(버킷 확인)만 하고 쓰기 호출은 하나도 없다
def test_publish_dry_run_makes_no_write_calls(capsys):
    s3=Fake_S3(exists=False)

    url=publish_template.publish(Fake_Session(s3), "ap-northeast-2", False)

    assert set(s3.names()) <= READ_CALLS and s3.names() == ["head_bucket"]
    assert s3.args("head_bucket") == {"Bucket": BUCKET, "ExpectedBucketOwner": ACCOUNT}
    assert url == f"https://s3.ap-northeast-2.amazonaws.com/{BUCKET}/templates/deploy_wizard_role-v{TEMPLATE_VERSION}.yaml"
    assert "계획만 표시" in capsys.readouterr().out


# 실행 - 새 버킷이면 만들기 -> 태그 -> 퍼블릭 액세스 차단(정책만 해제) -> 정책 -> 템플릿 올리기 순서
def test_publish_yes_runs_expected_sequence_on_new_bucket():
    s3=Fake_S3(exists=False)

    url=publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    assert s3.names() == ["head_bucket", "create_bucket", "put_bucket_tagging", "put_public_access_block", "put_bucket_policy", "put_object"]
    assert s3.args("create_bucket") == {"Bucket": BUCKET, "CreateBucketConfiguration": {"LocationConstraint": "ap-northeast-2"}}
    assert s3.args("put_bucket_tagging") == {"Bucket": BUCKET, "Tagging": {"TagSet": [{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]}}
    assert s3.args("put_public_access_block") == {"Bucket": BUCKET, "PublicAccessBlockConfiguration": {
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": False, "RestrictPublicBuckets": False}}

    policy=json.loads(s3.args("put_bucket_policy")["Policy"])
    assert policy["Statement"] == [{"Sid": "PublicReadTemplates", "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                                    "Resource": f"arn:aws:s3:::{BUCKET}/templates/*"}]

    put=s3.args("put_object")
    assert put["Bucket"] == BUCKET and put["Key"] == f"templates/deploy_wizard_role-v{TEMPLATE_VERSION}.yaml"
    assert put["ContentType"] == "text/yaml; charset=utf-8"
    assert put["Body"] == publish_template.TEMPLATE_PATH.read_bytes()
    assert url.endswith(put["Key"]) and url.startswith("https://s3.ap-northeast-2.amazonaws.com/")


# 이미 있는 버킷이면 다시 만들지 않고 나머지는 같은 값으로 덮어쓴다 - 여러 번 실행해도 같은 결과
def test_publish_yes_is_idempotent_when_bucket_exists():
    first=Fake_S3(exists=True)
    second=Fake_S3(exists=True)

    url_first=publish_template.publish(Fake_Session(first), "ap-northeast-2", True)
    url_second=publish_template.publish(Fake_Session(second), "ap-northeast-2", True)

    assert "create_bucket" not in first.names()
    assert first.names() == ["head_bucket", "put_bucket_tagging", "put_public_access_block", "put_bucket_policy", "put_object"]
    assert first.calls == second.calls and url_first == url_second


# 만들기 직전에 같은 계정이 만든 버킷과 겹쳐도(BucketAlreadyOwnedByYou) 계속 간다
def test_publish_bucket_already_owned_by_you_is_fine():
    class Racing_S3(Fake_S3):
        def create_bucket(self, **kwargs):
            self.calls.append(("create_bucket", kwargs))
            raise client_error("BucketAlreadyOwnedByYou", "CreateBucket")

    s3=Racing_S3(exists=False)
    publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    assert s3.names()[-1] == "put_object"


# us-east-1 은 LocationConstraint 를 보내지 않는다
def test_publish_us_east_1_has_no_location_constraint():
    s3=Fake_S3(exists=False)
    publish_template.publish(Fake_Session(s3), "us-east-1", True)

    assert s3.args("create_bucket") == {"Bucket": BUCKET}


# 같은 이름 버킷이 남의 것이면(403) 아무것도 쓰지 않고 멈춘다
def test_publish_stops_when_bucket_belongs_to_someone_else():
    s3=Fake_S3(head_error="403")

    with pytest.raises(SystemExit):
        publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    assert s3.names() == ["head_bucket"]


# 같은 이름 버킷이 다른 리전에 있으면(301) 아무것도 쓰지 않고 리전 안내와 함께 멈춘다
@pytest.mark.parametrize("code", ["301", "PermanentRedirect"])
def test_publish_stops_with_region_message_on_301(code):
    s3=Fake_S3(head_error=code)

    with pytest.raises(SystemExit) as caught:
        publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    assert "다른 리전" in str(caught.value)
    assert s3.names() == ["head_bucket"]


# 쓰기 도중 실패하면(정책 단계) 트레이스백 없이 어느 단계인지와 다시 실행해도 안전하다는 안내로 멈추고, 이후 단계는 하지 않는다
@pytest.mark.parametrize("failing", ["put_bucket_tagging", "put_public_access_block", "put_bucket_policy", "put_object"])
def test_publish_write_failure_stops_with_step_message(failing, capsys):
    class Failing_S3(Fake_S3):
        pass

    def boom(self, **kwargs):
        self.calls.append((failing, kwargs))
        raise client_error("AccessDenied", failing)

    setattr(Failing_S3, failing, boom)
    s3=Failing_S3(exists=True)

    with pytest.raises(SystemExit) as caught:
        publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    message=str(caught.value)
    assert caught.value.code == message and caught.value.code != 0
    assert failing in message and "AccessDenied" in message and "다시 실행해도 안전" in message
    assert s3.names()[-1] == failing
    assert "올렸습니다" not in capsys.readouterr().out


# 알 수 없는 오류는 숨기지 않고 올린다 - 쓰지 않는다
def test_publish_unknown_head_error_propagates_without_writes():
    s3=Fake_S3(head_error="InternalError")

    with pytest.raises(ClientError):
        publish_template.publish(Fake_Session(s3), "ap-northeast-2", True)

    assert s3.names() == ["head_bucket"]


# main - 인자 없이 부르면 계획만 하고 .env 에 넣을 한 줄을 출력한다
def test_main_default_is_dry_run_and_prints_env_line(monkeypatch, capsys):
    s3=Fake_S3(exists=False)
    monkeypatch.setattr(publish_template, "get_aws_session", lambda: Fake_Session(s3))
    monkeypatch.setattr(settings, "aws_region", "ap-northeast-2")
    monkeypatch.setattr("sys.argv", ["publish_template.py"])

    publish_template.main()

    assert s3.names() == ["head_bucket"]
    assert f"AWS_TEMPLATE_URL=https://s3.ap-northeast-2.amazonaws.com/{BUCKET}/templates/" in capsys.readouterr().out


# 템플릿 파일과 버전 키 - 버전 번호가 올라가면 파일 이름도 바뀐다
def test_template_key_follows_template_version():
    assert publish_template.template_key() == f"templates/deploy_wizard_role-v{TEMPLATE_VERSION}.yaml"
    assert publish_template.TEMPLATE_PATH.is_file()
