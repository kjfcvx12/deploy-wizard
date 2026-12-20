import yaml
from pathlib import Path

# 시험 전용 스택(deploy/builder-probe-stack.yaml)의 시험 서버 역할 권한이 서버 스택의 빌더 권한 문장과 같은지 본다 - 서버 스택을 고치고 시험 스택을 안 고치면 시험이 거짓 통과한다

ROOT=Path(__file__).resolve().parent.parent
SHARED_SIDS=("BuilderDescribe", "BuilderRunFromTemplate", "BuilderRunInstance", "BuilderRunOtherResources", "BuilderCreateTagsOnRun", "BuilderTerminate", "AssumeUserRoles")


# CloudFormation 짧은 태그(!Sub, !Ref ...)를 읽는 로더
class Cfn_Loader(yaml.SafeLoader):
    pass


# 태그를 {"Fn::이름": 값} 으로 바꾼다
def construct_tag(loader, suffix, node):
    name="Ref" if suffix=="Ref" else f"Fn::{suffix}"
    if isinstance(node, yaml.ScalarNode): return {name: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode): return {name: loader.construct_sequence(node)}
    return {name: loader.construct_mapping(node)}


Cfn_Loader.add_multi_constructor("!", construct_tag)


# 템플릿 읽기
def load(name:str) -> dict:
    return yaml.load((ROOT/"deploy"/name).read_text(encoding="utf-8"), Loader=Cfn_Loader)


# 역할 인라인 정책의 문장을 Sid 로 모은다
def statements(template:dict, role:str) -> dict:
    policy=template["Resources"][role]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
    return {item["Sid"]: item for item in policy}


def test_probe_role_statements_match_server_role():
    server=statements(load("server-stack.yaml"), "ServerRole")
    probe=statements(load("builder-probe-stack.yaml"), "ProbeServerRole")

    for sid in SHARED_SIDS:
        assert probe[sid]==server[sid], f"{sid} 문장이 서버 스택과 달라요"


def test_probe_launch_template_matches_server_launch_template():
    server=load("server-stack.yaml")["Resources"]["BuilderLaunchTemplate"]["Properties"]["LaunchTemplateData"]
    probe=load("builder-probe-stack.yaml")["Resources"]["BuilderLaunchTemplate"]["Properties"]["LaunchTemplateData"]

    assert probe==server


def test_probe_job_role_only_trusts_probe_server_role():
    template=load("builder-probe-stack.yaml")
    trust=template["Resources"]["BuilderJobRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]

    assert trust[0]["Principal"]=={"AWS": {"Fn::GetAtt": "ProbeServerRole.Arn"}}
    assert template["Resources"]["ProbeServerRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]["Principal"]=={"AWS": {"Ref": "OperatorArn"}}
