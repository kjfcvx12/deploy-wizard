import re
import json
import yaml
from pathlib import Path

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


# ---- 템플릿 v6 (M7 DB 권한) - 파일을 읽기만 한다. CloudFormation 의 ! 태그(!Sub 등)는 값을 그대로 둔 채 읽는다 ----

TEMPLATE_FILE=Path(__file__).resolve().parent.parent / "features" / "accounts" / "cloudformation" / "deploy_wizard_role.yaml"
AWS_NOTES_FILE=Path(__file__).resolve().parent.parent / "docs" / "aws-notes.md"
# 서비스 이름 접두어 - DB 기능이 쓰는 세 서비스
DB_SERVICES=("rds:", "ec2:", "secretsmanager:")
# 리소스를 좁힐 수 없는 읽기 전용 목록 조회 - 이 밖의 DB 서비스 동작은 Resource '*' 에 둘 수 없다
DB_STAR_ALLOWED={"rds:DescribeDBInstances", "rds:DescribeDBSnapshots",
                 "ec2:DescribeSecurityGroups", "ec2:DescribeVpcs", "ec2:DescribeSubnets"}
SECRET_ARN_TAIL=":secret:deploy-wizard/*"


# ! 태그를 가진 CloudFormation 템플릿 읽기 (!Sub 는 문자열, !GetAtt·!Ref 도 값 그대로)
class Cfn_Loader(yaml.SafeLoader):
    pass


def cfn_tag(loader, tag_suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


Cfn_Loader.add_multi_constructor("!", cfn_tag)


def load_template() -> dict:
    return yaml.load(TEMPLATE_FILE.read_text(encoding="utf-8"), Loader=Cfn_Loader)


def as_list(value) -> list:
    return value if isinstance(value, list) else [value]


# 역할이 가진 모든 인라인 정책 문장 - (역할 이름, 문장)
def all_statements(template:dict) -> list[tuple[str, dict]]:
    rows=[]
    for name, resource in template["Resources"].items():
        for policy in resource["Properties"].get("Policies", []):
            for statement in policy["PolicyDocument"]["Statement"]:
                rows.append((name, statement))
    return rows


# 템플릿의 template-version 태그 값과 코드의 TEMPLATE_VERSION 은 같고 7 이다
def test_template_version_and_tag_match():
    template=load_template()
    tags={tag["Key"]: tag["Value"] for tag in template["Resources"]["DeployWizardTrustRole"]["Properties"]["Tags"]}

    assert TEMPLATE_VERSION == 7
    assert tags["template-version"] == str(TEMPLATE_VERSION) == "7"


# 모든 동작 이름은 서비스:동작 꼴이고, 전체 허용(Action '*')·서비스 전체(rds:* 등)는 없다. Resource '*' 에 둔 DB 서비스 동작은 읽기 전용 목록뿐
def test_template_has_no_wildcard_admin_actions():
    star_db_actions=set()

    for role, statement in all_statements(load_template()):
        assert statement["Effect"] == "Allow"
        for action in as_list(statement["Action"]):
            assert action != "*" and not action.endswith(":*"), (role, statement.get("Sid"), action)
        if "*" in as_list(statement.get("Resource", [])):
            star_db_actions.update(a for a in as_list(statement["Action"]) if a.startswith(DB_SERVICES))

    assert star_db_actions <= DB_STAR_ALLOWED, sorted(star_db_actions - DB_STAR_ALLOWED)
    assert star_db_actions == DB_STAR_ALLOWED


# 문장 이름으로 찾는다
def statement_of(template:dict, sid:str) -> dict:
    return next(s for _, s in all_statements(template) if s.get("Sid") == sid)


# 태그 조건 - 조건 블록에서 (연산자, 키) 쌍을 돌려준다
def condition_keys(statement:dict) -> dict:
    return {key: value for operands in statement.get("Condition", {}).values() for key, value in operands.items()}


# DB 쓰기 동작은 이름 접두어나 태그 조건으로 좁혀 있다 - 리소스가 '*' 인 쓰기 동작이 없고, 새로 만드는 리소스에는 태그 조건이 걸리며, 참조만 하는 리소스 문장에는 조건이 없다
def test_template_db_write_actions_are_narrowed():
    template=load_template()

    for role, statement in all_statements(template):
        actions=[a for a in as_list(statement["Action"]) if a.startswith(DB_SERVICES) and a not in DB_STAR_ALLOWED]
        if actions:
            assert "*" not in as_list(statement["Resource"]), (statement["Sid"], actions)
            if actions[0].startswith("secretsmanager:"):
                assert all(r.endswith(SECRET_ARN_TAIL) for r in as_list(statement["Resource"])), statement["Sid"]

    tag_request={"aws:RequestTag/managed-by": "deploy-wizard"}

    # 새로 만드는 RDS 리소스 - 이름 접두어 + 요청 태그. 참조만 하는 pg/og/snapshot 은 여기 없다
    created=statement_of(template, "RdsCreateNew")
    assert condition_keys(created) == tag_request
    assert sorted(as_list(created["Action"])) == ["rds:CreateDBInstance", "rds:CreateDBSubnetGroup", "rds:RestoreDBInstanceFromDBSnapshot"]
    assert all(":db:dw-db-" in r or ":subgrp:dw-db-sng-" in r for r in as_list(created["Resource"]))

    # 참조만 하는 RDS 리소스 - 태그 조건이 없고(걸면 거절된다), 새 DB·서브넷 그룹을 만드는 자원도 동작도 없다
    referenced=statement_of(template, "RdsCreateReferenced")
    assert "Condition" not in referenced
    assert "rds:CreateDBSubnetGroup" not in as_list(referenced["Action"])
    assert not any(":db:" in r for r in as_list(referenced["Resource"]))
    assert all(re.search(r":(subgrp:dw-db-sng-|snapshot:dw-stop-|snapshot:dw-final-|pg:default\.|og:default:)\*$", r) for r in as_list(referenced["Resource"]))

    # DB 삭제·스냅샷 원본은 우리 태그가 붙은 DB 만. 스냅샷·서브넷 그룹 정리는 이름으로만 (최종 스냅샷에는 삭제하는 순간 태그가 없다)
    managed_db=statement_of(template, "RdsManageDb")
    assert condition_keys(managed_db) == {"aws:ResourceTag/managed-by": "deploy-wizard"}
    assert as_list(managed_db["Resource"]) == ["arn:aws:rds:*:${AWS::AccountId}:db:dw-db-*"]
    assert "rds:AddTagsToResource" not in as_list(managed_db["Action"])
    named=statement_of(template, "RdsManageNamed")
    assert "Condition" not in named
    assert not any(r.endswith("snapshot:dw-*") for r in as_list(named["Resource"]))
    # 이름만으로 허용하는 문장에는 db 자원이 없다 - 그러면 RdsManageDb 의 태그 조건이 무의미해진다 (CreateDBSnapshot 의 원본 DB 는 태그 조건 문장만 연다)
    assert not any(":db:" in r for r in as_list(named["Resource"]))
    assert "rds:AddTagsToResource" not in as_list(named["Action"])
    assert "rds:CreateDBSnapshot" in as_list(managed_db["Action"]) and "rds:CreateDBSnapshot" in as_list(named["Action"])
    # 태그 달기는 만들 때 붙이는 용도라 이름으로만 허용한다 (db 포함) - 이 동작은 다른 문장에 없다
    tag_on_create=statement_of(template, "RdsTagOnCreate")
    assert "Condition" not in tag_on_create and as_list(tag_on_create["Action"]) == ["rds:AddTagsToResource"]
    assert any(":db:dw-db-*" in r for r in as_list(tag_on_create["Resource"]))
    assert all(re.search(r":(db:dw-db-|subgrp:dw-db-sng-|snapshot:dw-stop-|snapshot:dw-final-)\*$", r) for r in as_list(tag_on_create["Resource"]))

    # EC2 - 새 보안그룹은 요청 태그, VPC 는 새로 만드는 것이 아니라 조건 없이 (조건을 걸면 요청 태그가 없어 거절된다)
    sg_create=statement_of(template, "Ec2SecurityGroupCreate")
    assert condition_keys(sg_create) == tag_request
    assert as_list(sg_create["Resource"]) == ["arn:aws:ec2:*:${AWS::AccountId}:security-group/*"]
    in_vpc=statement_of(template, "Ec2SecurityGroupCreateInVpc")
    assert "Condition" not in in_vpc and as_list(in_vpc["Action"]) == ["ec2:CreateSecurityGroup"]
    assert as_list(in_vpc["Resource"]) == ["arn:aws:ec2:*:${AWS::AccountId}:vpc/*"]
    assert condition_keys(statement_of(template, "Ec2SecurityGroupTagOnCreate")) == {"ec2:CreateAction": "CreateSecurityGroup"}
    assert condition_keys(statement_of(template, "Ec2SecurityGroupManage")) == {"aws:ResourceTag/managed-by": "deploy-wizard"}
    assert condition_keys(statement_of(template, "SecretsCreate")) == tag_request


# 실행 역할(ECS 가 컨테이너를 시작할 때 쓰는 역할)은 우리 접두어의 비밀 읽기 하나만 더 갖는다 - 위임 역할에는 다른 곳의 비밀 읽기가 없다
def test_template_secret_read_scoped_to_deploy_wizard_prefix():
    template=load_template()
    execution=template["Resources"]["DeployWizardEcsExecutionRole"]["Properties"]["Policies"]
    statements=[s for p in execution for s in p["PolicyDocument"]["Statement"]]

    assert len(statements) == 1
    assert statements[0]["Action"] == "secretsmanager:GetSecretValue"
    assert statements[0]["Resource"] == "arn:aws:secretsmanager:*:${AWS::AccountId}:secret:deploy-wizard/*"

    # 인프라 역할에는 비밀 권한이 없고, 모든 비밀 동작의 리소스가 우리 접두어다
    assert "Policies" not in template["Resources"]["DeployWizardEcsInfrastructureRole"]["Properties"]
    for role, statement in all_statements(template):
        if any(a.startswith("secretsmanager:") for a in as_list(statement["Action"])):
            assert as_list(statement["Resource"]) == [f"arn:aws:secretsmanager:*:${{AWS::AccountId}}{SECRET_ARN_TAIL}"], (role, statement["Sid"])


# 템플릿과 docs/aws-notes.md 의 IAM 동작 표가 어긋나지 않는다 - 표의 첫 번째 열(우리가 부르는 동작)은 템플릿에 모두 있고, 템플릿의 DB 동작은 표에 적힌 것뿐이다
def test_template_db_actions_match_aws_notes_table():
    notes=AWS_NOTES_FILE.read_text(encoding="utf-8")
    section=notes.split("### 필요한 IAM 동작", 1)[1].split("\n### ", 1)[0]
    action_re=re.compile(r"`((?:rds|ec2|secretsmanager):[A-Za-z]+)`")
    rows=[line for line in section.splitlines() if line.startswith("| ") and "`" in line.split("|")[2]]
    primary={m for line in rows for m in action_re.findall(line.split("|")[2])}
    documented=set(action_re.findall(section))

    template_actions={a for _, s in all_statements(load_template()) for a in as_list(s["Action"]) if a.startswith(DB_SERVICES)}

    assert primary and primary <= template_actions, sorted(primary - template_actions)
    assert template_actions <= documented, sorted(template_actions - documented)

    # 표에 없는 서비스 연결 역할 동작(iam:)도 표 아래 문장 표에 적혀 있고 템플릿에 있다
    assert "`iam:CreateServiceLinkedRole`" in section
    assert any("iam:CreateServiceLinkedRole" in as_list(s["Action"]) for _, s in all_statements(load_template()))


# RDS 서비스 연결 역할 - 새 계정의 첫 DB 를 만들 때 AWS 가 만든다. 그 역할 하나, rds.amazonaws.com 에 대해서만 허용한다
def test_template_rds_service_linked_role_is_narrowed():
    template=load_template()
    statement=statement_of(template, "RdsServiceLinkedRole")

    assert statement["Effect"] == "Allow"
    assert as_list(statement["Action"]) == ["iam:CreateServiceLinkedRole"]
    assert as_list(statement["Resource"]) == ["arn:aws:iam::*:role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS"]
    assert statement["Condition"] == {"StringEquals": {"iam:AWSServiceName": "rds.amazonaws.com"}}

    # 위임 역할의 IAM 동작은 이 셋뿐이다 (자기 역할 읽기, 두 실행 역할 넘기기, RDS 서비스 연결 역할)
    iam_actions={a for _, s in all_statements(template) for a in as_list(s["Action"]) if a.startswith("iam:")}
    assert iam_actions == {"iam:GetRole", "iam:PassRole", "iam:CreateServiceLinkedRole"}


# 서비스를 지운 뒤 DB 보안그룹 규칙을 거두는 권한 - 우리 태그가 붙은 보안그룹만
def test_template_allows_revoke_only_on_our_security_groups():
    statement=statement_of(load_template(), "Ec2SecurityGroupManage")

    assert "ec2:RevokeSecurityGroupIngress" in as_list(statement["Action"])
    assert condition_keys(statement) == {"aws:ResourceTag/managed-by": "deploy-wizard"}
