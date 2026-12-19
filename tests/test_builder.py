from pathlib import Path

import pytest

from shared.llm import LLM_Unavailable
from shared.settings import settings
from features.builds.builder import Builder_Service, Local_Builder
from features.builds.remote import Builder_Unavailable, Remote_Builder
from features.builds.services import Build_Service
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys import pipeline as pipeline_module
from features.express.scheme import Express_Status

from test_pipeline import client, stub_progress, fake_build_session  # noqa: F401 - 시험 도구(fixture)


# 설정을 건드리지 않으면 이 컴퓨터의 Docker 를 쓰는 빌더다
def test_builder_default_is_local():
    assert settings.builder == "local"
    assert Builder_Service.services_builder_get() is Local_Builder


# 모르는 값은 조용히 local 로 넘어가지 않고 멈춘다. 빈 값과 대소문자·공백은 local
def test_builder_unknown_stops(monkeypatch):
    for value in ("locl",):
        monkeypatch.setattr(settings, "builder", value)
        with pytest.raises(ValueError) as error:
            Builder_Service.services_builder_get()
        assert "BUILDER" in str(error.value) and "아직" in str(error.value)

    for value in ("", " LOCAL "):
        monkeypatch.setattr(settings, "builder", value)
        assert Builder_Service.services_builder_get() is Local_Builder


# BUILDER=remote 는 필요한 설정이 다 있어야 하고, 비면 빠진 이름을 모두 알려 준다
def test_builder_remote_needs_settings(monkeypatch):
    names={"builder_bucket": "BUILDER_BUCKET", "builder_launch_template_id": "BUILDER_LAUNCH_TEMPLATE_ID",
           "builder_job_role_arn": "BUILDER_JOB_ROLE_ARN"}
    full={"builder_bucket": "bkt", "builder_launch_template_id": "lt-1", "builder_job_role_arn": "arn:aws:iam::1:role/DeployWizardBuilderJob"}
    monkeypatch.setattr(settings, "builder", " Remote ")

    for field in names:
        monkeypatch.setattr(settings, field, "")
    with pytest.raises(ValueError) as error:
        Builder_Service.services_builder_get()
    assert all(env in str(error.value) for env in names.values())

    for empty in names:
        for field, value in full.items():
            monkeypatch.setattr(settings, field, "  " if field == empty else value)
        with pytest.raises(ValueError) as error:
            Builder_Service.services_builder_get()
        assert names[empty] in str(error.value)
        assert all(env not in str(error.value) for field, env in names.items() if field != empty)

    for field, value in full.items():
        monkeypatch.setattr(settings, field, value)
    assert Builder_Service.services_builder_get() is Remote_Builder


# 로컬 빌더는 받은 인자를 그대로 Build_Service 에 넘기고 반환값을 돌려준다 (호출할 때 찾는다)
def test_builder_delegates(monkeypatch):
    calls=[]

    # Build_Service 메서드 하나를 받은 인자를 적는 가짜로 바꾼다
    def record(name, result):
        # 인자를 적고 정해 둔 값을 돌려준다
        def fake(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result

        monkeypatch.setattr(Build_Service, name, staticmethod(fake))

    record("services_build_image", "built")
    record("services_build_image_exists", True)
    record("services_build_image_config", {"User": "app"})
    record("services_build_push", "registry/r:v1")
    record("services_build_remove_local", None)

    path, on_line, session=Path("app"), print, object()

    assert Local_Builder.services_builder_build(7, path, "img:1", "official", on_line, extra_instruction="ADD x /y") == "built"
    assert Local_Builder.services_builder_image_exists(7, "img:1") is True
    assert Local_Builder.services_builder_image_config(7, "img:1") == {"User": "app"}
    assert Local_Builder.services_builder_push(7, session, "img:1", "r", "v1", on_line) == "registry/r:v1"
    assert Local_Builder.services_builder_remove_local(7, ["img:1", "img:2"]) is None

    assert calls == [
        ("services_build_image", (path, "img:1", "official", on_line), {"extra_instruction": "ADD x /y"}),
        ("services_build_image_exists", ("img:1",), {}),
        ("services_build_image_config", ("img:1",), {}),
        ("services_build_push", (session, "img:1", "r", "v1", on_line), {}),
        ("services_build_remove_local", (["img:1", "img:2"],), {}),
    ]


# 로컬 빌더의 open·close 는 아무 일도 하지 않고 여러 번 불러도 안전하다
def test_builder_local_open_close_are_noops():
    assert Local_Builder.services_builder_open(7, object()) is None
    assert Local_Builder.services_builder_open(7) is None
    assert Local_Builder.services_builder_close(7) is None
    assert Local_Builder.services_builder_close(7) is None


# 파이프라인이 쓰는 가짜 빌더 - open·close 와 받은 d_id 를 적는다
def fake_builder(events, build_error=None):
    # 이름만 다른 메서드마다 같은 모양의 가짜를 만든다
    class Fake_Builder:
        @staticmethod
        def services_builder_open(d_id, session=None):
            events.append(("open", d_id, session))

        @staticmethod
        def services_builder_close(d_id):
            events.append(("close", d_id))

        @staticmethod
        def services_builder_image_exists(d_id, image_tag):
            return False

        @staticmethod
        def services_builder_build(d_id, app_path, image_tag, support_level, on_line=None, extra_instruction=None):
            events.append(("build", d_id))
            if build_error:
                raise build_error

        @staticmethod
        def services_builder_push(d_id, session, image_tag, repository_name, version, on_line=None):
            events.append(("push", d_id))
            return "111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234"

        @staticmethod
        def services_builder_remove_local(d_id, image_tags):
            events.append(("remove_local", d_id))

    return Fake_Builder


# 단계를 돌릴 때 필요한 바깥 호출을 막는다 (클론·판별은 이미 저장된 값으로 건너뛴다)
async def prepare_steps(client, monkeypatch, builder):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    await stub_progress(d_id, status="failed", error_step="building",
                        commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                        dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                        port=8000, health_check_path="/")

    server_session=object()
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_builder_server_session", staticmethod(lambda: server_session))
    monkeypatch.setattr(Builder_Service, "services_builder_get", staticmethod(lambda: builder))
    monkeypatch.setattr(pipeline_module.Repo_Service, "services_repo_clone", staticmethod(lambda *a, **kw: "a" * 40))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    monkeypatch.setattr(pipeline_module.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", service_name="dw-r-1")))
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_wait",
                        staticmethod(lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")))

    return d_id, server_session


# 성공 - 로컬 빌더는 open 이 첫 단계(빌드) 전에 세션 없이(None) 불리고, 끝나면 close 가 한 번 불린다. 모든 호출에 d_id 가 간다
@pytest.mark.asyncio
async def test_pipeline_builder_open_before_steps_and_close_once(client, monkeypatch, tmp_path):
    events=[]
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))
    monkeypatch.setattr(pipeline_module.settings, "builder", "local")
    d_id, _=await prepare_steps(client, monkeypatch, fake_builder(events))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "running", body["error_msg"]
    assert events[0] == ("open", d_id, None)
    assert [e[0] for e in events] == ["open", "build", "push", "close", "remove_local", "close"]
    assert all(e[1] == d_id for e in events)


# 원격 빌더 - open 이 서버 계정 세션과 함께 불린다
@pytest.mark.asyncio
async def test_pipeline_builder_open_gets_server_session_when_remote(client, monkeypatch, tmp_path):
    events=[]
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))
    monkeypatch.setattr(pipeline_module.settings, "builder", " Remote ")
    d_id, server_session=await prepare_steps(client, monkeypatch, fake_builder(events))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert events[0] == ("open", d_id, server_session)


# 실패 - 빌드가 터져도 close 가 한 번 불린다
@pytest.mark.asyncio
async def test_pipeline_builder_close_once_on_failure(client, monkeypatch, tmp_path):
    events=[]
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))
    d_id, _=await prepare_steps(client, monkeypatch, fake_builder(events, build_error=RuntimeError("빌드 실패")))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed"
    assert events[0][0] == "open"
    assert events.count(("close", d_id)) == 1
    assert events[-1] == ("close", d_id)


# 푸시가 끝나면 (DB 준비·배포 단계 전에) 빌더를 바로 닫는다 - 인스턴스를 배포 시간 내내 켜 두지 않는다
@pytest.mark.asyncio
async def test_pipeline_builder_closes_right_after_push(client, monkeypatch, tmp_path):
    events=[]
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))
    monkeypatch.setattr(pipeline_module.settings, "builder", "local")
    d_id, _=await prepare_steps(client, monkeypatch, fake_builder(events))
    real_create=pipeline_module.Express_Service.services_express_create

    # 배포 단계가 시작되면 적는다
    def create(*a, **kw):
        events.append(("deploy", d_id))
        return real_create(*a, **kw)

    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_create", staticmethod(create))

    await Deploy_Pipeline.pipeline_run(d_id)

    names=[e[0] for e in events]
    assert names.index("push") < names.index("close") < names.index("deploy")
    assert names[-1] == "close"


# 빌더 인프라 오류 - 자가수정을 부르지 않고 횟수도 쓰지 않으며 원래 메시지로 실패한다 (Docker Desktop 안내도 없다)
@pytest.mark.asyncio
async def test_pipeline_builder_unavailable_skips_self_fix(client, monkeypatch, tmp_path):
    events=[]
    fixes=[]
    message="빌드 인스턴스가 중간에 멈췄어요 (상태 terminated) - 다시 시도해 주세요"
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))

    # 불리면 적는 자가수정
    async def fix(*a, **kw):
        fixes.append(1)
        raise LLM_Unavailable("LLM 없음")

    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_fix", staticmethod(fix))
    d_id, _=await prepare_steps(client, monkeypatch, fake_builder(events, build_error=Builder_Unavailable(message, "log tail")))

    await Deploy_Pipeline.pipeline_run(d_id)

    body=(await client.get(f"/api/deploys/{d_id}")).json()
    assert body["status"] == "failed" and body["error_step"] == "building"
    assert fixes == [] and body["fix_count"] == 0
    assert body["error_msg"].startswith(message)
    logs=(await client.get(f"/api/deploys/{d_id}/logs")).json()
    assert not any("Docker Desktop" in log["message"] or "자가수정" in log["message"] for log in logs)
    assert events.count(("build", d_id)) == 1 and events[-1] == ("close", d_id)


# close 가 터지거나 빌더를 고를 수 없어도 파이프라인 정리는 아무것도 던지지 않는다
@pytest.mark.asyncio
async def test_pipeline_builder_close_swallows_everything(monkeypatch):
    # close 가 터지는 빌더
    class Broken_Builder:
        @staticmethod
        def services_builder_close(d_id):
            raise RuntimeError("close 실패")

    monkeypatch.setattr(Builder_Service, "services_builder_get", staticmethod(lambda: Broken_Builder))
    assert await Deploy_Pipeline.pipeline_builder_close(1) is None

    # BUILDER 값이 틀려 빌더를 고를 수 없는 경우
    monkeypatch.setattr(Builder_Service, "services_builder_get", staticmethod(lambda: (_ for _ in ()).throw(ValueError("BUILDER"))))
    assert await Deploy_Pipeline.pipeline_builder_close(1) is None


# BUILDER 를 잘못 둔 채 배포를 돌린다 -> (배포 조회 결과, 불린 클론·Docker 작업 이름)
async def run_with_bad_builder(client, monkeypatch, start_step=None, **progress):
    d_id=(await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})).json()["d_id"]
    if progress:
        await stub_progress(d_id, status="failed", **progress)

    calls=[]

    # 불리면 이름을 적는 가짜로 바꾼다
    def watch(target, name):
        monkeypatch.setattr(target, name, staticmethod(lambda *a, **kw: calls.append(name)))

    watch(pipeline_module.Repo_Service, "services_repo_clone")
    for name in ("services_build_image", "services_build_image_exists", "services_build_image_config",
                 "services_build_push", "services_build_remove_local"):
        watch(pipeline_module.Build_Service, name)
    monkeypatch.setattr(settings, "builder", "remote")

    await Deploy_Pipeline.pipeline_run(d_id, start_step)

    return (await client.get(f"/api/deploys/{d_id}")).json(), calls


# 처음 배포 - BUILDER 가 틀리면 클론하기 전에 failed 로 멈추고 이유를 알린다
@pytest.mark.asyncio
async def test_pipeline_bad_builder_stops_before_clone(client, monkeypatch):
    body, calls=await run_with_bad_builder(client, monkeypatch)

    assert body["status"] == "failed"
    assert "BUILDER" in body["error_msg"]
    assert calls == []
    assert body["error_step"] == "cloning"


# 이어하기 - BUILDER 를 고친 뒤 이어 갈 수 있게 실패 단계를 'queued' 로 덮지 않는다
@pytest.mark.asyncio
@pytest.mark.parametrize("error_step, image_uri, start_step, expected", [
    ("building", None, None, "building"),
    ("pushing", None, None, "pushing"),
    ("deploying", None, None, "pushing"),
    ("deploying", "111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:abc1234", None, "deploying"),
    (None, None, "deploying", "cloning"),
])
async def test_pipeline_bad_builder_keeps_resume_point(client, monkeypatch, error_step, image_uri, start_step, expected):
    body, calls=await run_with_bad_builder(client, monkeypatch, start_step,
                                           error_step=error_step, image_uri=image_uri,
                                           commit_sha="a" * 40, language="python", support_level="official", app_dir=".",
                                           dockerfile="FROM python:3.12\n", dockerfile_source="template_rule",
                                           port=8000, health_check_path="/")

    assert body["status"] == "failed"
    assert "BUILDER" in body["error_msg"]
    assert body["error_step"] == expected
    assert calls == []
