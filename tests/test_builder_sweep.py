import importlib.util
import logging
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from shared.settings import settings
from features.builds.remote import Remote_Builder

from builder_fakes import Fake_Aws

# 남은 빌드 인스턴스 정리 시험 - 서버 시작·작업 종료·cleanup 스크립트. 가짜 EC2 만 쓴다 (실제 AWS 없음)

ROOT=Path(__file__).resolve().parent.parent
BUILDER_TAGS={"managed-by":"deploy-wizard", "dw-role":"builder"}


# 스크립트를 파일 경로로 불러온다
def load_script(name:str):
    spec=importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 인스턴스 하나 - 태그는 {키:값}
def make_instance(instance_id:str, state:str, tags:dict) -> dict:
    return {"InstanceId":instance_id, "State":{"Name":state}, "Tags":[{"Key":k, "Value":v} for k, v in tags.items()]}


# 가짜 EC2 - 필터(태그·상태)를 서버처럼 적용하고, 호출을 적는다
class Sweep_Ec2:

    def __init__(self, world):
        self.world=world

    # 필터에 맞는 인스턴스 목록 (page_size 면 쪼개 준다)
    def describe_instances(self, Filters=None, NextToken=None, **kwargs):
        self.world.describe_calls.append({"Filters":Filters, "NextToken":NextToken, **kwargs})
        if self.world.describe_error is not None:
            raise self.world.describe_error
        matched=[i for i in self.world.instances if self.world.matches(i, Filters or [])]
        start=int(NextToken or 0)
        size=self.world.page_size or len(matched) or 1
        page={"Reservations":[{"Instances":[i]} for i in matched[start:start+size]]}
        if start+size<len(matched): page["NextToken"]=str(start+size)
        return page

    # 인스턴스 끄기
    def terminate_instances(self, InstanceIds):
        self.world.terminate_calls.append(list(InstanceIds))
        if self.world.terminate_error is not None:
            raise self.world.terminate_error
        return {}


# 가짜 세계 - 인스턴스 목록과 호출 기록
class Sweep_World:

    def __init__(self, instances, apply_filters=True):
        self.instances=instances
        self.apply_filters=apply_filters
        self.describe_calls=[]
        self.terminate_calls=[]
        self.describe_error=None
        self.terminate_error=None
        self.page_size=0
        self.clients=[]

    # 필터 하나하나가 인스턴스와 맞는지 (apply_filters 가 꺼져 있으면 서버가 필터를 무시하는 상황을 흉내 낸다)
    def matches(self, instance:dict, filters:list[dict]) -> bool:
        if not self.apply_filters:
            return True
        tags={t["Key"]:t["Value"] for t in instance.get("Tags", [])}
        for item in filters:
            name=item["Name"]
            if name.startswith("tag:") and tags.get(name[4:]) not in item["Values"]: return False
            if name=="instance-state-name" and instance["State"]["Name"] not in item["Values"]: return False
        return True

    # boto3 세션처럼 client 를 준다
    def client(self, service, **kwargs):
        self.clients.append(service)
        assert service=="ec2", service
        return Sweep_Ec2(self)


# 빌더 둘 (돌고 있는 것·멈춘 것)과 우리가 켠 것이 아닌 것들
def make_world(**kwargs) -> Sweep_World:
    return Sweep_World([
        make_instance("i-aaa", "running", {**BUILDER_TAGS, "dw-deploy":"7"}),
        make_instance("i-bbb", "stopped", {**BUILDER_TAGS, "dw-deploy":"8"}),
        make_instance("i-ccc", "terminated", {**BUILDER_TAGS, "dw-deploy":"9"}),
        make_instance("i-server", "running", {"managed-by":"deploy-wizard"}),
        make_instance("i-other", "running", {"dw-role":"builder", "managed-by":"someone-else"}),
    ], **kwargs)


def test_sweep_list_only_makes_no_terminate_call():
    world=make_world()

    lines=Remote_Builder.services_builder_sweep(world, False)

    assert lines==["빌드 인스턴스 i-aaa (배포 7)", "빌드 인스턴스 i-bbb (배포 8)"]
    assert world.terminate_calls==[]
    assert world.describe_calls[0]["Filters"]==[
        {"Name":"tag:managed-by", "Values":["deploy-wizard"]}, {"Name":"tag:dw-role", "Values":["builder"]},
        {"Name":"instance-state-name", "Values":["pending", "running", "stopping", "stopped"]}]


def test_sweep_terminates_only_tagged_builders():
    world=make_world()

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert lines==["빌드 인스턴스 i-aaa (배포 7)", "빌드 인스턴스 i-bbb (배포 8)"]
    assert world.terminate_calls==[["i-aaa", "i-bbb"]]


# 서버가 필터를 무시해도(또는 잘못 걸려도) 태그가 맞지 않거나 이미 끝난 인스턴스는 끄지 않는다
def test_sweep_never_touches_untagged_even_if_filters_ignored():
    world=make_world(apply_filters=False)

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert world.terminate_calls==[["i-aaa", "i-bbb"]]
    assert all("i-server" not in line and "i-other" not in line and "i-ccc" not in line for line in lines)


def test_sweep_nothing_found_makes_no_terminate_call():
    world=Sweep_World([make_instance("i-server", "running", {"managed-by":"deploy-wizard"})])

    assert Remote_Builder.services_builder_sweep(world, True)==[]
    assert world.terminate_calls==[]


def test_sweep_missing_deploy_tag_and_odd_value_show_question_mark():
    world=Sweep_World([make_instance("i-aaa", "running", BUILDER_TAGS),
                       make_instance("i-bbb", "running", {**BUILDER_TAGS, "dw-deploy":"<script>"})])

    assert Remote_Builder.services_builder_sweep(world, False)==["빌드 인스턴스 i-aaa (배포 ?)", "빌드 인스턴스 i-bbb (배포 ?)"]


def test_sweep_reads_every_page():
    world=make_world()
    world.page_size=1

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert len(lines)==2
    assert len(world.describe_calls)==2
    assert world.terminate_calls==[["i-aaa", "i-bbb"]]


def test_sweep_uses_configured_tag_key(monkeypatch):
    monkeypatch.setattr(settings, "managed_tag_key", "team")
    monkeypatch.setattr(settings, "managed_tag_value", "dw")
    world=Sweep_World([make_instance("i-aaa", "running", {"team":"dw", "dw-role":"builder", "dw-deploy":"3"}),
                       make_instance("i-bbb", "running", {"managed-by":"deploy-wizard", "dw-role":"builder"})])

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert lines==["빌드 인스턴스 i-aaa (배포 3)"]
    assert world.describe_calls[0]["Filters"][0]=={"Name":"tag:team", "Values":["dw"]}
    assert world.terminate_calls==[["i-aaa"]]


def test_sweep_describe_error_returns_line_without_raising():
    world=make_world()
    world.describe_error=ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"AKIAABCDEFGHIJKLMNOP "+"x"*400}}, "DescribeInstances")

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert len(lines)==1
    assert lines[0].startswith("빌드 인스턴스 확인 못 함 :")
    assert "AKIAABCDEFGHIJKLMNOP" not in lines[0]
    assert len(lines[0])<=len("빌드 인스턴스 확인 못 함 :")+160
    assert world.terminate_calls==[]


def test_sweep_session_error_returns_line_without_raising():
    class Broken:
        # 세션을 못 만든 경우
        def client(self, service, **kwargs):
            raise RuntimeError("자격 증명 없음")

    lines=Remote_Builder.services_builder_sweep(Broken(), True)

    assert lines==["빌드 인스턴스 확인 못 함 :자격 증명 없음"]


def test_sweep_terminate_error_keeps_found_lines_and_adds_error_line():
    world=make_world()
    world.terminate_error=ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"denied"}}, "TerminateInstances")

    lines=Remote_Builder.services_builder_sweep(world, True)

    assert lines[:2]==["빌드 인스턴스 i-aaa (배포 7)", "빌드 인스턴스 i-bbb (배포 8)"]
    assert lines[2].startswith("빌드 인스턴스 종료 실패 :")
    assert [Remote_Builder.builder_sweep_is_error(line) for line in lines]==[False, False, True]


def test_running_count_uses_configured_tag_key(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "managed_tag_key", "team")
    monkeypatch.setattr(settings, "managed_tag_value", "dw")
    aws=Fake_Aws(tmp_path, start_agent=False)
    Remote_Builder.services_builder_open(1, aws.server)
    try:
        Remote_Builder.builder_running_count(Remote_Builder.builder_job(1))
    finally:
        Remote_Builder.services_builder_close(1)

    filters=[c["Filters"] for c in aws.describe_calls if c["Filters"] is not None][0]
    assert filters[0]=={"Name":"tag:team", "Values":["dw"]}


# ---- 서버 시작 ----

@pytest.mark.asyncio
async def test_main_sweep_runs_only_for_remote(monkeypatch, caplog):
    import main
    world=make_world()
    monkeypatch.setattr(main, "get_aws_session", lambda: world)

    monkeypatch.setattr(settings, "builder", "local")
    await main.main_builder_sweep()
    assert world.clients==[]
    assert world.terminate_calls==[]

    monkeypatch.setattr(settings, "builder", " Remote ")
    with caplog.at_level(logging.INFO):
        await main.main_builder_sweep()
    assert world.terminate_calls==[["i-aaa", "i-bbb"]]
    assert "빌드 인스턴스 2대" in caplog.text


@pytest.mark.asyncio
async def test_main_sweep_failure_only_warns(monkeypatch, caplog):
    import main
    monkeypatch.setattr(settings, "builder", "remote")

    # 세션을 못 만든다
    def boom():
        raise RuntimeError("aws login 이 필요해요")

    monkeypatch.setattr(main, "get_aws_session", boom)
    with caplog.at_level(logging.WARNING):
        await main.main_builder_sweep()
    assert "빌드 인스턴스 정리 실패" in caplog.text

    # 조회·종료 오류는 줄로 돌아오고 경고만 남긴다
    caplog.clear()
    world=make_world()
    world.describe_error=ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"denied"}}, "DescribeInstances")
    monkeypatch.setattr(main, "get_aws_session", lambda: world)
    with caplog.at_level(logging.WARNING):
        await main.main_builder_sweep()
    assert "빌드 인스턴스 확인 못 함" in caplog.text


# ---- 작업 종료 ----

REPORT={"stopped":[], "purged":[], "databases":[], "in_progress":[], "failed":[]}


# 작업 종료 스크립트를 가짜 세계에 물려 한 번 돌린다 - (종료 코드, 출력)
async def run_session_end(monkeypatch, capsys, world, dry_run:bool, builder:str):
    script=load_script("session_end")

    async def fake_bootstrap():
        return []

    async def fake_report(db, keep_images, dry_run):
        return {key:list(value) for key, value in REPORT.items()}

    async def fake_sweep(db, dry_run):
        return [], [], False

    monkeypatch.setattr(settings, "builder", builder)
    monkeypatch.setattr(script, "bootstrap_schema", fake_bootstrap)
    monkeypatch.setattr(script, "accounts_plaintext_count", lambda: 0)
    monkeypatch.setattr(script, "sweep_accounts", fake_sweep)
    monkeypatch.setattr(script, "get_aws_session", lambda: world)
    monkeypatch.setattr(script.Deploy_Service, "services_deploy_session_end", staticmethod(fake_report))

    code=await script.run(dry_run=dry_run, keep_images=False)
    return code, capsys.readouterr().out


@pytest.mark.asyncio
async def test_session_end_dry_run_lists_builders_without_terminating(monkeypatch, capsys):
    world=make_world()

    code, out=await run_session_end(monkeypatch, capsys, world, True, "remote")

    assert code==0
    assert "종료 예정  빌드 인스턴스 i-aaa (배포 7)" in out
    assert "i-bbb" in out
    assert "i-server" not in out
    assert "멈출 배포가 없습니다" not in out
    assert world.terminate_calls==[]


@pytest.mark.asyncio
async def test_session_end_yes_terminates_builders(monkeypatch, capsys):
    world=make_world()

    code, out=await run_session_end(monkeypatch, capsys, world, False, "remote")

    assert code==0
    assert "  종료  빌드 인스턴스 i-aaa (배포 7)" in out
    assert "종료 예정" not in out
    assert world.terminate_calls==[["i-aaa", "i-bbb"]]


@pytest.mark.asyncio
async def test_session_end_local_makes_no_ec2_call(monkeypatch, capsys):
    world=make_world()

    code, out=await run_session_end(monkeypatch, capsys, world, False, "local")

    assert code==0
    assert world.clients==[]
    assert "빌드 인스턴스" not in out
    assert "멈출 배포가 없습니다" in out


@pytest.mark.asyncio
async def test_session_end_sweep_error_prints_and_exits_1(monkeypatch, capsys):
    world=make_world()
    world.describe_error=ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"denied"}}, "DescribeInstances")

    code, out=await run_session_end(monkeypatch, capsys, world, False, "remote")

    assert code==1
    assert "실패  빌드 인스턴스 확인 못 함 :" in out
    assert world.terminate_calls==[]


# ---- cleanup ----

# 정리 스크립트를 가짜 세계에 물려 한 번 돌린다 - (종료 코드, 출력). 태그 리소스는 없는 것으로 한다
def run_cleanup(monkeypatch, capsys, world, yes:bool, builder:str):
    script=load_script("cleanup")
    monkeypatch.setattr(settings, "builder", builder)
    monkeypatch.setattr(script, "get_aws_session", lambda: world)
    monkeypatch.setattr(script, "accounts_plaintext_count", lambda: 0)
    monkeypatch.setattr(script.Express_Service, "services_express_list_managed", staticmethod(lambda session: []))

    code=script.run(yes)
    return code, capsys.readouterr().out


def test_cleanup_lists_builders_without_yes(monkeypatch, capsys):
    world=make_world()

    code, out=run_cleanup(monkeypatch, capsys, world, False, "remote")

    assert code==0
    assert "종료 예정  빌드 인스턴스 i-aaa (배포 7)" in out
    assert world.terminate_calls==[]


def test_cleanup_yes_terminates_builders(monkeypatch, capsys):
    world=make_world()

    code, out=run_cleanup(monkeypatch, capsys, world, True, "remote")

    assert code==0
    assert "\n종료  빌드 인스턴스 i-aaa (배포 7)" in "\n"+out
    assert "종료 예정" not in out
    assert world.terminate_calls==[["i-aaa", "i-bbb"]]


def test_cleanup_local_makes_no_ec2_call(monkeypatch, capsys):
    world=make_world()

    code, out=run_cleanup(monkeypatch, capsys, world, True, "local")

    assert code==0
    assert world.clients==[]
    assert "빌드 인스턴스" not in out


def test_cleanup_sweep_error_prints_and_exits_1(monkeypatch, capsys):
    world=make_world()
    world.describe_error=ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"denied"}}, "DescribeInstances")

    code, out=run_cleanup(monkeypatch, capsys, world, True, "remote")

    assert code==1
    assert "실패  빌드 인스턴스 확인 못 함 :" in out
