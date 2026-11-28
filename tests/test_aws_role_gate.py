import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.accounts import services as accounts_module

from auth_helpers import make_user, auth_header


# 최종 수정 I2 - 켬 모드에서 사용자가 붙인 역할로 서버 자신의 자격증명이 새 나가지 않게 한다.
# (a) 서버 자신의 AWS 계정에 있는 역할은 허락 플래그가 있는 사용자만 (b) 틀린 ExternalId 로도 assume 되는 역할(ExternalId 를 안 보는 역할)은 거절. AWS 는 가짜

ROLE_ARN="arn:aws:iam::333333333333:role/DeployWizardCrossAccountRole"
SERVER_ACCOUNT="999999999999"
USER_ACCOUNT="333333333333"


def access_denied() -> ClientError:
    return ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to perform sts:AssumeRole"}}, "AssumeRole")


# AWS 가짜 한 벌 - 서버 세션과 역할 세션을 구분하고, 역할이 어느 계정에 있는지·ExternalId 를 보는지를 바꿔 가며 시험한다
class Fake_Aws:
    SERVER_SESSION="SERVER_SESSION"

    def __init__(self):
        self.role_account=USER_ACCOUNT
        self.checks_external_id=True
        self.assume_error=None
        self.server_error=None
        self.assumed=[]
        self.server_session_calls=0

    def get_aws_session(self):
        self.server_session_calls+=1
        return self.SERVER_SESSION

    def get_assumed_session(self, role_arn, external_id):
        self.assumed.append(external_id)
        if self.assume_error:
            raise self.assume_error
        if self.checks_external_id and external_id != self.good_external_id:
            raise access_denied()
        return f"ROLE_SESSION:{self.role_account}"

    def get_account_id(self, session):
        if session == self.SERVER_SESSION:
            if self.server_error:
                raise self.server_error
            return SERVER_ACCOUNT
        return session.split(":", 1)[1]


@pytest_asyncio.fixture
async def aws(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    fake=Fake_Aws()
    monkeypatch.setattr(accounts_module, "get_aws_session", fake.get_aws_session)
    monkeypatch.setattr(accounts_module, "get_assumed_session", fake.get_assumed_session)
    monkeypatch.setattr(accounts_module, "get_account_id", fake.get_account_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        fake.client=client
        yield fake


# 사용자 만들기 - 서버 계정 허락 플래그는 allowed 일 때만 켠다. 마지막에 켬 모드로 바꾼다
async def user_on(monkeypatch, email:str="user@example.com", allowed:bool=False) -> int:
    async with AsyncSessionLocal() as db:
        u_id=await make_user(db, email)
        if allowed:
            await db.execute(text("UPDATE users SET server_aws_allowed=1 WHERE u_id=:u"), {"u": u_id})
            await db.commit()

    monkeypatch.setattr(settings, "auth_enabled", True)
    return u_id


# 사용자의 AWS 계정을 만들고 fake 가 올바른 ExternalId 를 알게 한다 - 반환: a_id
async def account_create(aws:Fake_Aws, u_id:int) -> int:
    response=await aws.client.post("/api/accounts/aws", json={"label": "mine"}, headers=auth_header(u_id))
    assert response.status_code == 201, response.text
    aws.good_external_id=response.json()["external_id"]
    return response.json()["a_id"]


async def account_row(a_id:int) -> dict:
    from features.accounts.models import Aws_Account

    async with AsyncSessionLocal() as db:
        account=await db.get(Aws_Account, a_id)
        return {"status": account.status, "role_arn": account.role_arn, "aws_account_id": account.aws_account_id, "last_error": account.last_error}


# 켬 모드, 남의 계정에 있는 역할이 ExternalId 를 요구한다 - 연결되고, 틀린 ExternalId 시험도 한 번 했다
@pytest.mark.asyncio
async def test_role_gate_accepts_role_requiring_external_id(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    aws.assumed.clear()

    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "verified" and response.json()["aws_account_id"] == USER_ACCOUNT
    assert len(aws.assumed) == 2 and aws.assumed[0] == aws.good_external_id and aws.assumed[1] != aws.good_external_id


# 켬 모드, ExternalId 를 안 보는 역할 - 거절, 안내 문구, invalid, 역할·계정 id 는 비워 배포가 이 연결을 못 쓴다
@pytest.mark.asyncio
async def test_role_gate_rejects_role_ignoring_external_id(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    aws.checks_external_id=False

    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))

    assert response.status_code == 400
    assert "ExternalId" in response.json()["detail"] and "신뢰 정책" in response.json()["detail"]

    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["role_arn"] is None and row["aws_account_id"] is None
    assert "ExternalId" in row["last_error"]


# 켬 모드, 서버 자신의 계정에 있는 역할 - 허락 플래그 없는 사용자는 거절(ExternalId 를 제대로 봐도), 허락된 사용자는 연결
@pytest.mark.asyncio
async def test_role_gate_server_account_needs_flag(aws, monkeypatch):
    aws.role_account=SERVER_ACCOUNT
    other=await user_on(monkeypatch, "other@example.com")
    allowed=await user_on(monkeypatch, "allowed@example.com", allowed=True)

    a_other=await account_create(aws, other)
    response=await aws.client.patch(f"/api/accounts/aws/{a_other}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(other))
    assert response.status_code == 400 and "서버 자신의 AWS 계정" in response.json()["detail"]
    assert aws.assumed == [aws.good_external_id]
    row=await account_row(a_other)
    assert row["status"] == "invalid" and row["role_arn"] is None and row["aws_account_id"] is None

    a_allowed=await account_create(aws, allowed)
    response=await aws.client.patch(f"/api/accounts/aws/{a_allowed}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(allowed))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "verified" and response.json()["aws_account_id"] == SERVER_ACCOUNT


# 다시 확인도 같은 관문 - 처음엔 ExternalId 를 보던 역할이 안 보게 바뀌면 invalid 로 떨어지고 연결이 비워진다
@pytest.mark.asyncio
async def test_role_gate_reverify_rejects_later_change(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)

    first=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert first.status_code == 200

    aws.checks_external_id=False
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/reverify", headers=auth_header(u_id))

    assert response.status_code == 400 and "ExternalId" in response.json()["detail"]
    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["role_arn"] is None and row["aws_account_id"] is None


# 확인 자체가 안 되면(서버 계정 조회 실패·시험 assume 의 AccessDenied 아닌 오류) 닫힌다 - 503, 아무것도 바꾸지 않는다(이전 연결 유지)
@pytest.mark.asyncio
async def test_role_gate_fails_closed_without_changing_state(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    first=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert first.status_code == 200
    before=await account_row(a_id)

    aws.server_error=RuntimeError("expired")
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/reverify", headers=auth_header(u_id))
    assert response.status_code == 503 and "서버 AWS 계정을 확인하지 못해" in response.json()["detail"]
    assert await account_row(a_id) == before

    aws.server_error=None
    original=aws.get_assumed_session

    def throttled(role_arn, external_id):
        if external_id != aws.good_external_id:
            raise ClientError({"Error": {"Code": "Throttling", "Message": "rate"}}, "AssumeRole")
        return original(role_arn, external_id)

    monkeypatch.setattr(accounts_module, "get_assumed_session", throttled)
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/reverify", headers=auth_header(u_id))
    assert response.status_code == 503 and "ExternalId" in response.json()["detail"]
    assert await account_row(a_id) == before


# 끔 모드는 지금과 똑같다 - 시험 assume 도 서버 계정 조회도 하지 않고, ExternalId 를 안 보는 역할도 그대로 연결된다
@pytest.mark.asyncio
async def test_role_gate_off_mode_unchanged(aws):
    aws.checks_external_id=False
    aws.role_account=SERVER_ACCOUNT
    created=await aws.client.post("/api/accounts/aws", json={"label": "mine"})
    a_id=created.json()["a_id"]
    aws.good_external_id=created.json()["external_id"]
    aws.assumed.clear()
    aws.server_session_calls=0

    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN})

    assert response.status_code == 200 and response.json()["status"] == "verified"
    assert aws.assumed == [aws.good_external_id] and aws.server_session_calls == 0
