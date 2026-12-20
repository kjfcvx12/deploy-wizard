import pytest

from features.deploys import pipeline as pipeline_module
from features.deploys.pipeline import Deploy_Pipeline

# 서비스 연결 역할을 방금 만들었을 때만 반영을 기다린다 (새 계정 첫 배포 - 서비스 생성이 바로 거절되던 문제)


class Fake_Buffer:
    def __init__(self):
        self.lines=[]

    def buffer_add(self, text, level='info'):
        self.lines.append(text)


@pytest.mark.asyncio
async def test_waits_after_creating_roles(monkeypatch):
    slept=[]

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(pipeline_module.asyncio, "sleep", fake_sleep)
    buffer=Fake_Buffer()

    await Deploy_Pipeline.pipeline_service_linked_roles_settle(["AWSServiceRoleForECS"], buffer)

    assert slept == [pipeline_module.SERVICE_LINKED_ROLE_SETTLE_SECONDS]
    assert any("기다립니다" in line for line in buffer.lines)


@pytest.mark.asyncio
async def test_no_wait_when_nothing_was_created(monkeypatch):
    slept=[]

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(pipeline_module.asyncio, "sleep", fake_sleep)
    buffer=Fake_Buffer()

    await Deploy_Pipeline.pipeline_service_linked_roles_settle([], buffer)

    assert slept == [] and buffer.lines == []
