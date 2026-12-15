import json

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from shared.settings import settings

from features.explains.services import Explain_Service, EXPLAIN_RULES, EXPLAIN_RULES_DB

# 오류 해설 목록 - 원본은 EXPLAIN_RULES 하나, 화면·문서가 같은 표를 읽는다 (가짜 값 없이 실제 규칙표)


# 앱 + 로그인 꺼짐 (시험마다 필요한 것만 바꾼다)
@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 규칙 하나당 항목 하나 (일반 규칙표 + DB 단계 규칙표)
def test_catalog_has_one_item_per_rule():
    items=Explain_Service.services_explain_catalog()

    assert len(items) == len(EXPLAIN_RULES) + len(EXPLAIN_RULES_DB)
    assert all(item.summary and item.cause for item in items)


# id 는 순서가 아니라 요약에서 만든 값이라 두 번 불러도 같고, 서로 다르다
def test_catalog_ids_are_unique_and_stable():
    first=[item.id for item in Explain_Service.services_explain_catalog()]
    second=[item.id for item in Explain_Service.services_explain_catalog()]

    assert first == second
    assert len(set(first)) == len(first)
    assert all(len(item_id) == 10 for item_id in first)


# 정규식 패턴은 밖으로 나가지 않는다
def test_catalog_hides_patterns():
    body=json.dumps([item.model_dump() for item in Explain_Service.services_explain_catalog()], ensure_ascii=False)

    for pattern, *_ in [*EXPLAIN_RULES, *EXPLAIN_RULES_DB]:
        assert pattern.pattern not in body


# 끔 모드(시험 기본)에서는 토큰 없이도 읽힌다
@pytest.mark.asyncio
async def test_catalog_endpoint_returns_list(client):
    response=await client.get("/api/explains/catalog")

    assert response.status_code == 200
    body=response.json()
    assert len(body) == len(EXPLAIN_RULES) + len(EXPLAIN_RULES_DB)
    assert set(body[0].keys()) == {"id", "summary", "cause", "actions"}


# 켬 모드에서는 로그인이 필요하다
@pytest.mark.asyncio
async def test_catalog_endpoint_requires_login_when_auth_enabled(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "auth_jwt_key", "k")

    response=await client.get("/api/explains/catalog")

    assert response.status_code == 401
