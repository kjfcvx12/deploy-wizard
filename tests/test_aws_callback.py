import json
from pathlib import Path

import pytest

from shared.settings import settings

from features.accounts.limiter import AWS_CALLBACK_REGISTRY, Aws_Callback_Registry
from features.accounts.services import Aws_Account_Service

from test_aws_quickcreate import aws, account_create, account_row, quick_parts, USER_ACCOUNT, ROLE_ARN, SERVER_ACCOUNT

# 스택 콜백으로 계정 번호 받기 (docs/superpowers/specs/2026-12-20-stack-callback-design.md). AWS 는 가짜

CALLBACK_URL="https://deploy.example.com/api/accounts/aws/callback"
TEMPLATE_FILE=Path(__file__).resolve().parent.parent / "features" / "accounts" / "cloudformation" / "deploy_wizard_role.yaml"


@pytest.fixture
def callback_on(monkeypatch):
    monkeypatch.setattr(settings, "aws_callback_url", CALLBACK_URL)
    AWS_CALLBACK_REGISTRY.registry_reset()
    yield
    AWS_CALLBACK_REGISTRY.registry_reset()


async def post_callback(aws, a_id, external_id, account_id=USER_ACCOUNT):
    return await aws.client.post("/api/accounts/aws/callback", json={"setup_id": a_id, "external_id": external_id, "account_id": account_id})


# 콜백을 켜면 퀵 링크에 주소와 진행 번호가 실리고 auto_connect 가 true 다
@pytest.mark.asyncio
async def test_quick_link_carries_callback_params_when_on(aws, callback_on):
    a_id, body=await account_create(aws)
    _, query=quick_parts(body["quick_create_url"])

    assert query["param_CallbackUrl"] == CALLBACK_URL
    assert query["param_SetupId"] == str(a_id)
    assert body["auto_connect"] is True


# 꺼져 있으면(기본) 예전 링크 그대로, 번호 입력이 기본이다
@pytest.mark.asyncio
async def test_quick_link_has_no_callback_params_when_off(aws, monkeypatch):
    monkeypatch.setattr(settings, "aws_callback_url", "")
    _, body=await account_create(aws)
    _, query=quick_parts(body["quick_create_url"])

    assert "param_CallbackUrl" not in query and "param_SetupId" not in query
    assert body["auto_connect"] is False


# 주소가 https 가 아니거나 이상하면 기능을 켜지 않는다
@pytest.mark.asyncio
async def test_bad_callback_urls_turn_the_feature_off(aws, monkeypatch):
    for bad in ("http://deploy.example.com/cb", "https://u:p@deploy.example.com/cb", "https://deploy.example.com/cb?x=1", "https://deploy.example.com/c b", "ftp://x/y", "https://deploy.example.com/#f"):
        monkeypatch.setattr(settings, "aws_callback_url", bad)
        assert Aws_Account_Service.services_aws_account_callback_url() is None, bad
        assert Aws_Account_Service.services_aws_account_auto_connect() is False


# 맞는 ExternalId 의 콜백 → 번호 없이 연결 확인이 그 번호로 assume 해 verified
@pytest.mark.asyncio
async def test_callback_then_connect_without_number_verifies(aws, callback_on):
    a_id, body=await account_create(aws)

    waiting=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={})
    assert waiting.status_code == 200 and waiting.json()["status"] == "pending"
    assert aws.assumed == []

    assert (await post_callback(aws, a_id, body["external_id"])).status_code == 204

    done=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={})
    assert done.status_code == 200 and done.json()["status"] == "verified"
    assert aws.assumed == [(ROLE_ARN, body["external_id"])]
    assert (await account_row(a_id))["status"] == "verified"


# 틀린 ExternalId·없는 진행 번호·잘못된 본문도 같은 204 - 아무것도 저장하지 않고 존재를 알려 주지 않는다
@pytest.mark.asyncio
async def test_wrong_callbacks_are_silent_and_store_nothing(aws, callback_on):
    a_id, body=await account_create(aws)

    for response in (await post_callback(aws, a_id, "wrong"), await post_callback(aws, 99999, body["external_id"]),
                     await aws.client.post("/api/accounts/aws/callback", json={"setup_id": a_id}),
                     await aws.client.post("/api/accounts/aws/callback", content=b"not json"),
                     await post_callback(aws, a_id, body["external_id"], "12345")):
        assert response.status_code == 204

    assert AWS_CALLBACK_REGISTRY.registry_get(a_id) is None
    waiting=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={})
    assert waiting.json()["status"] == "pending" and aws.assumed == []


# 콜백이 꺼져 있으면 맞는 ExternalId 라도 저장하지 않는다
@pytest.mark.asyncio
async def test_callback_ignored_when_feature_off(aws, monkeypatch):
    AWS_CALLBACK_REGISTRY.registry_reset()
    a_id, body=await account_create(aws)
    monkeypatch.setattr(settings, "aws_callback_url", "")

    assert (await post_callback(aws, a_id, body["external_id"])).status_code == 204
    assert AWS_CALLBACK_REGISTRY.registry_get(a_id) is None


# 번호는 힌트일 뿐 - 거짓 번호를 알려도 역할을 assume 할 수 없으면 연결되지 않는다
@pytest.mark.asyncio
async def test_false_number_does_not_connect(aws, callback_on):
    a_id, body=await account_create(aws)
    aws.checks_external_id=True
    await post_callback(aws, a_id, body["external_id"], "444444444444")

    aws.good_external_id="something-else"
    result=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={})

    assert result.json()["status"] == "pending"
    assert (await account_row(a_id))["status"] == "pending"


# 남의 진행 번호로는 연결 확인을 못 한다 (켬 모드 소유 확인은 기존 규칙 - 번호 없는 요청도 같다)
@pytest.mark.asyncio
async def test_connect_without_number_for_missing_setup_is_404(aws, callback_on):
    response=await aws.client.post("/api/accounts/aws/99999/connect", json={})
    assert response.status_code == 404


# 본문이 1KB 를 넘으면 413 - 읽지 않는다
@pytest.mark.asyncio
async def test_callback_body_is_capped(aws, callback_on):
    response=await aws.client.post("/api/accounts/aws/callback", content=b"{" + b" " * 2000 + b"}")
    assert response.status_code == 413


# 호출 제한 - 진행 번호당 분당 5회를 넘으면 429 (유효 여부와 상관없다)
@pytest.mark.asyncio
async def test_callback_rate_limit_per_setup(aws, callback_on):
    a_id, body=await account_create(aws)
    codes=[(await post_callback(aws, a_id, "x")).status_code for _ in range(7)]

    assert codes[:5] == [204] * 5 and codes[5:] == [429, 429]


# 보관소 - 시간이 지나면 잊고, 주소별 상한을 지킨다
def test_registry_keeps_for_an_hour_and_limits_hits():
    now=[0.0]
    registry=Aws_Callback_Registry(clock=lambda: now[0])

    registry.registry_report(1, "111111111111")
    assert registry.registry_get(1) == "111111111111"
    now[0]+=Aws_Callback_Registry.KEEP_SECONDS
    assert registry.registry_get(1) is None

    allowed=[registry.registry_hit_allow("1.2.3.4", n) for n in range(40)]
    assert allowed.count(True) == Aws_Callback_Registry.IP_PER_MINUTE
    now[0]+=61
    assert registry.registry_hit_allow("1.2.3.4", 1000) is True


# 템플릿: 두 파라미터는 비어도 되고 조건으로 함수를 켜며, 삭제 때 보내지 않고, 항상 SUCCESS 를 돌려주는 인라인 코드다
def test_template_callback_pieces():
    text=TEMPLATE_FILE.read_text(encoding="utf-8")

    assert "HasCallback:" in text and "Condition: HasCallback" in text
    assert text.count("Condition: HasCallback") == 3
    assert "Default: ''" in text.split("CallbackUrl:", 1)[1].split("SetupId:", 1)[0]
    assert "ZipFile: |" in text and "import cfnresponse" in text
    assert "cfnresponse.send(event, context, cfnresponse.SUCCESS, {})" in text
    assert "RequestType') != 'Delete'" in text
    assert "https://" in text.split("CallbackUrl:", 1)[1].split("SetupId:", 1)[0]
    assert "noecho" not in text.lower()
