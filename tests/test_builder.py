from pathlib import Path

import pytest

from shared.settings import settings
from features.builds.builder import Builder_Service, Local_Builder
from features.builds.services import Build_Service
from features.deploys.pipeline import Deploy_Pipeline
from features.deploys import pipeline as pipeline_module

from test_pipeline import client, stub_progress  # noqa: F401 - 시험 도구(fixture)


# 설정을 건드리지 않으면 이 컴퓨터의 Docker 를 쓰는 빌더다
def test_builder_default_is_local():
    assert settings.builder == "local"
    assert Builder_Service.services_builder_get() is Local_Builder


# 모르는 값·아직 없는 빌더는 조용히 local 로 넘어가지 않고 멈춘다. 빈 값과 대소문자·공백은 local
def test_builder_unknown_stops(monkeypatch):
    for value in ("remote", "locl"):
        monkeypatch.setattr(settings, "builder", value)
        with pytest.raises(ValueError) as error:
            Builder_Service.services_builder_get()
        assert "BUILDER" in str(error.value) and "아직" in str(error.value)

    for value in ("", " LOCAL "):
        monkeypatch.setattr(settings, "builder", value)
        assert Builder_Service.services_builder_get() is Local_Builder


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

    assert Local_Builder.services_builder_build(path, "img:1", "official", on_line, extra_instruction="ADD x /y") == "built"
    assert Local_Builder.services_builder_image_exists("img:1") is True
    assert Local_Builder.services_builder_image_config("img:1") == {"User": "app"}
    assert Local_Builder.services_builder_push(session, "img:1", "r", "v1", on_line) == "registry/r:v1"
    assert Local_Builder.services_builder_remove_local(["img:1", "img:2"]) is None

    assert calls == [
        ("services_build_image", (path, "img:1", "official", on_line), {"extra_instruction": "ADD x /y"}),
        ("services_build_image_exists", ("img:1",), {}),
        ("services_build_image_config", ("img:1",), {}),
        ("services_build_push", (session, "img:1", "r", "v1", on_line), {}),
        ("services_build_remove_local", (["img:1", "img:2"],), {}),
    ]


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
