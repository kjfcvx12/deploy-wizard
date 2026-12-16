from pathlib import Path

import pytest

from shared.settings import settings
from features.builds.builder import Builder_Service, Local_Builder
from features.builds.services import Build_Service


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

    def record(name, result):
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
