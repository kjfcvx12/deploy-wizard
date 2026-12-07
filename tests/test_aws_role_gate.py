import json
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
ROLE_ARN_OTHER="arn:aws:iam::333333333333:role/SomeOtherRole"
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
        self.ignoring=set()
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
        if self.checks_external_id and role_arn not in self.ignoring and external_id != self.good_external_id:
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


# 다시 확인도 같은 관문 - 처음엔 ExternalId 를 보던 역할이 안 보게 바뀌면 invalid 로 떨어진다(새 배포에 못 씀, 멈춤·삭제는 가능)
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
    # 같은 ARN 의 재확인 거절 - invalid 로 두되 역할은 남긴다(이미 떠 있는 리소스를 멈춤·삭제로 내릴 수 있게). 새 배포에는 못 쓴다
    assert row["status"] == "invalid" and row["role_arn"] == ROLE_ARN and "ExternalId" in row["last_error"]
    assert await session_try(a_id) == "refused" and await session_try(a_id, cleanup=True) == f"ROLE_SESSION:{USER_ACCOUNT}"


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


# 서비스의 세션 만들기를 직접 불러 본다 - 쓸 수 있으면 세션, 거절이면 "refused"
async def session_try(a_id:int, cleanup:bool=False, roles:bool=False) -> str:
    from features.accounts.services import Aws_Account_Service

    async with AsyncSessionLocal() as db:
        try:
            if roles:
                return str(await Aws_Account_Service.services_aws_account_role_arns(db, a_id))
            if cleanup:
                return await Aws_Account_Service.services_aws_account_build_session(db, a_id, cleanup=True)
            return await Aws_Account_Service.services_aws_account_build_session(db, a_id)
        except ValueError:
            return "refused"


# I-1: 첫 assume 이 확정 아닌 오류(스로틀 등)로 실패 - 503, 붙인 역할은 저장하지 않고, 이어서 서버 계정 역할이 배포에 쓰이지 못한다
@pytest.mark.asyncio
async def test_role_gate_first_assume_transient_failure_stores_nothing(aws, monkeypatch):
    aws.role_account=SERVER_ACCOUNT
    aws.ignoring={ROLE_ARN}
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    before=await account_row(a_id)
    aws.assume_error=ClientError({"Error": {"Code": "Throttling", "Message": "rate"}}, "AssumeRole")

    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert response.status_code == 503 and "다시" in response.json()["detail"]
    assert await account_row(a_id) == before

    # 블립이 지난 뒤에도 그 계정으로는 세션이 만들어지지 않는다
    aws.assume_error=None
    assert await session_try(a_id) == "refused" and await session_try(a_id, roles=True) == "refused"


# 첫 assume 이 확정 거절(AccessDenied)인 새 ARN - 400, 이미 잘 연결된 역할은 그대로 (끔 모드의 옛 동작은 따로 시험)
@pytest.mark.asyncio
async def test_role_gate_first_assume_denied_keeps_existing_link(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    good=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert good.status_code == 200
    before=await account_row(a_id)

    aws.assume_error=access_denied()
    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN_OTHER}, headers=auth_header(u_id))

    assert response.status_code == 400 and "확인하지 못했습니다" in response.json()["detail"]
    assert await account_row(a_id) == before and before["status"] == "verified"


# M-1: 새로 붙인 ARN 이 관문에 거절돼도 이미 잘 연결된 역할은 지워지지 않는다
@pytest.mark.asyncio
async def test_role_gate_rejected_new_arn_keeps_existing_link(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    good=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert good.status_code == 200
    before=await account_row(a_id)

    aws.ignoring={ROLE_ARN_OTHER}
    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN_OTHER}, headers=auth_header(u_id))

    assert response.status_code == 400 and "ExternalId" in response.json()["detail"]
    assert await account_row(a_id) == before
    assert await session_try(a_id) == f"ROLE_SESSION:{USER_ACCOUNT}"


# 다중 방어: 켬 모드의 세션 만들기·역할 ARN·요청 시점 판정은 verified 가 아닌 계정을 거절한다. 멈춤·삭제(cleanup)는 전에 확인된 적 있고 역할이 남은 계정만
@pytest.mark.asyncio
async def test_unverified_account_refused_for_new_work_on_mode(aws, monkeypatch):
    from datetime import datetime
    from features.accounts.models import Aws_Account
    from features.accounts.services import Aws_Account_Service, Aws_Binding_Error
    from shared.secrets import encrypt_secret

    u_id=await user_on(monkeypatch)
    aws.good_external_id="ext"

    async def account_with(last_verified_at, status="invalid", role_arn=ROLE_ARN) -> int:
        async with AsyncSessionLocal() as db:
            account=Aws_Account(label="x", external_id_encrypted=encrypt_secret("ext"), u_id=u_id, role_arn=role_arn,
                                aws_account_id=USER_ACCOUNT, status=status, last_verified_at=last_verified_at)
            db.add(account)
            await db.commit()
            return account.a_id

    never=await account_with(None)
    earlier=await account_with(datetime(2026, 11, 1))
    verified=await account_with(None, status="verified")
    no_role=await account_with(datetime(2026, 11, 1), role_arn=None)

    for a_id in (never, earlier, no_role):
        assert await session_try(a_id) == "refused" and await session_try(a_id, roles=True) == "refused"
    assert await session_try(never, cleanup=True) == "refused" and await session_try(no_role, cleanup=True) == "refused"
    assert await session_try(earlier, cleanup=True) == f"ROLE_SESSION:{USER_ACCOUNT}"
    assert await session_try(verified) == f"ROLE_SESSION:{USER_ACCOUNT}" and await session_try(verified, roles=True) != "refused"

    async with AsyncSessionLocal() as db:
        for a_id in (never, earlier):
            with pytest.raises(Aws_Binding_Error):
                await Aws_Account_Service.services_aws_account_binding_check(db, a_id, None, u_id)
        with pytest.raises(Aws_Binding_Error):
            await Aws_Account_Service.services_aws_account_binding_check(db, never, None, u_id, cleanup=True)
        await Aws_Account_Service.services_aws_account_binding_check(db, earlier, None, u_id, cleanup=True)
        await Aws_Account_Service.services_aws_account_binding_check(db, verified, None, u_id)

    # 끔 모드는 지금과 같다 - 상태를 보지 않는다
    monkeypatch.setattr(settings, "auth_enabled", False)
    assert await session_try(never) == f"ROLE_SESSION:{USER_ACCOUNT}"


# 끔 모드의 첫 assume 실패는 옛 동작 그대로 - 붙인 ARN 을 invalid 로 저장하고 400
@pytest.mark.asyncio
async def test_role_gate_off_mode_first_assume_failure_unchanged(aws):
    created=await aws.client.post("/api/accounts/aws", json={"label": "mine"})
    a_id=created.json()["a_id"]
    aws.good_external_id=created.json()["external_id"]
    aws.assume_error=access_denied()

    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN})

    assert response.status_code == 400
    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["role_arn"] == ROLE_ARN


# M-1: STS 가 형식이 틀린 ARN 을 ValidationError 로 거절하면 확정 400 (일시 오류 503 이 아니다). 이미 잘 연결된 역할은 그대로
@pytest.mark.asyncio
async def test_role_gate_server_validation_error_is_definite_400(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await account_create(aws, u_id)
    good=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert good.status_code == 200
    before=await account_row(a_id)

    aws.assume_error=ClientError({"Error": {"Code": "ValidationError", "Message": "Invalid RoleArn"}}, "AssumeRole")
    response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN_OTHER}, headers=auth_header(u_id))

    assert response.status_code == 400 and "확인하지 못했습니다" in response.json()["detail"]
    assert await account_row(a_id) == before

    # 스로틀·만료·5xx 는 그대로 503
    for code in ("Throttling", "ExpiredToken", "ServiceUnavailable"):
        aws.assume_error=ClientError({"Error": {"Code": code, "Message": "x"}}, "AssumeRole")
        response=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN_OTHER}, headers=auth_header(u_id))
        assert response.status_code == 503, code


# M-2: 작업 종료 미리보기(cleanup 판정)도 실제와 같이 verified 가 아니고 확인된 적 없는 계정은 거절한다
@pytest.mark.asyncio
async def test_binding_check_cleanup_refuses_never_verified_account(aws, monkeypatch):
    from datetime import datetime
    from features.accounts.models import Aws_Account
    from features.accounts.services import Aws_Account_Service, Aws_Binding_Error
    from shared.secrets import encrypt_secret

    u_id=await user_on(monkeypatch)

    async def account_with(last_verified_at, status, role_arn=ROLE_ARN) -> int:
        async with AsyncSessionLocal() as db:
            account=Aws_Account(label="x", external_id_encrypted=encrypt_secret("ext"), u_id=u_id, role_arn=role_arn,
                                aws_account_id=USER_ACCOUNT, status=status, last_verified_at=last_verified_at)
            db.add(account)
            await db.commit()
            return account.a_id

    never=await account_with(None, "invalid")
    no_role=await account_with(datetime(2026, 11, 1), "invalid", role_arn=None)
    earlier=await account_with(datetime(2026, 11, 1), "invalid")
    verified=await account_with(None, "verified")

    async with AsyncSessionLocal() as db:
        for a_id in (never, no_role):
            with pytest.raises(Aws_Binding_Error):
                await Aws_Account_Service.services_aws_account_binding_check(db, a_id, None, u_id, cleanup=True)
        for a_id in (earlier, verified):
            await Aws_Account_Service.services_aws_account_binding_check(db, a_id, None, u_id, cleanup=True)


# ---- M7 DB 권한 관문 (템플릿 v6) - 연결된 계정의 스택이 v6 미만이면 DB 를 만들기 전에 한국어로 멈춘다. AWS 는 가짜 ----

# 위임 역할 태그를 돌려주는 가짜 세션 - version 이 None 이면 태그가 없는 옛 스택, error 가 있으면 그 오류를 낸다
class Fake_Version_Iam:
    def __init__(self, version:int|None=None, error:ClientError|None=None):
        self.version=version
        self.error=error
        self.asked=[]

    def get_role(self, RoleName):
        self.asked.append(RoleName)
        if self.error:
            raise self.error
        tags=[{"Key": "managed-by", "Value": "deploy-wizard"}]
        if self.version is not None:
            tags.append({"Key": "template-version", "Value": str(self.version)})
        return {"Role": {"RoleName": RoleName, "Tags": tags}}


class Fake_Version_Session:
    def __init__(self, iam:Fake_Version_Iam):
        self.iam=iam

    def client(self, name):
        assert name == "iam"
        return self.iam


async def connected_account_id() -> int:
    from features.accounts.models import Aws_Account

    async with AsyncSessionLocal() as db:
        account=Aws_Account(label="mine", role_arn=ROLE_ARN, aws_account_id=USER_ACCOUNT, external_id_encrypted="x", status="verified")
        db.add(account)
        await db.commit()
        return account.a_id


# v5 스택(DB 권한 없음) - 한국어 안내와 고칠 곳(설정 > 계정 연결 > 스택 업데이트)을 담아 멈춘다. v6 이상이면 통과
@pytest.mark.asyncio
async def test_db_feature_blocked_with_korean_message_on_v5_account(aws):
    from features.accounts.services import Aws_Account_Service, Aws_Template_Outdated

    a_id=await connected_account_id()

    async with AsyncSessionLocal() as db:
        with pytest.raises(Aws_Template_Outdated) as raised:
            await Aws_Account_Service.services_aws_account_assert_db_template(db, Fake_Version_Session(Fake_Version_Iam(5)), a_id)

    message=str(raised.value)
    assert message == ("이 계정은 DB 권한이 없는 옛 템플릿(v5)이에요. [스택 업데이트] 후 다시 시도하세요 "
                       "(설정 > 계정 연결 > 스택 업데이트)")
    assert isinstance(raised.value, ValueError)

    async with AsyncSessionLocal() as db:
        for version in (6, 7):
            iam=Fake_Version_Iam(version)
            assert await Aws_Account_Service.services_aws_account_assert_db_template(db, Fake_Version_Session(iam), a_id) is None
            assert iam.asked == ["DeployWizardCrossAccountRole"]


# 버전 표시 전 스택(태그 없음·읽기 권한 없음)도 막는다. 버전을 못 읽은 일시 오류는 막지 않는다 (진짜 권한 부족은 DB 호출의 AccessDenied 가 같은 안내로 받는다)
@pytest.mark.asyncio
async def test_db_gate_treats_untagged_stack_as_old_and_ignores_transient_errors(aws):
    from features.accounts.services import Aws_Account_Service, Aws_Template_Outdated

    a_id=await connected_account_id()

    async with AsyncSessionLocal() as db:
        for iam in (Fake_Version_Iam(None), Fake_Version_Iam(error=access_denied())):
            with pytest.raises(Aws_Template_Outdated) as raised:
                await Aws_Account_Service.services_aws_account_assert_db_template(db, Fake_Version_Session(iam), a_id)
            assert "옛 템플릿(버전 표시 전)" in str(raised.value)

        throttled=ClientError({"Error": {"Code": "Throttling", "Message": "slow down"}}, "GetRole")
        assert await Aws_Account_Service.services_aws_account_assert_db_template(db, Fake_Version_Session(Fake_Version_Iam(error=throttled)), a_id) is None


# 서버 자신의 계정(개발·소유자 배포, 연결 없음)은 버전이 없다 - 관문이 AWS 를 부르지도 않고 통과시킨다
@pytest.mark.asyncio
async def test_own_account_not_gated(aws):
    from features.accounts.services import Aws_Account_Service

    class Exploding_Session:
        def client(self, name):
            raise AssertionError("서버 계정은 버전을 묻지 않는다")

    async with AsyncSessionLocal() as db:
        assert await Aws_Account_Service.services_aws_account_assert_db_template(db, Exploding_Session(), None) is None


# 개발 실행 역할 준비 스크립트 - 실행 역할에만 우리 접두어 비밀 읽기를 붙이고 (두 번 해도 같은 정책), 인프라 역할에는 붙이지 않는다. AWS 는 가짜
def test_setup_roles_gives_execution_role_only_our_secret_read():
    from scripts import setup_roles

    class Fake_Role_Iam:
        class exceptions:
            class NoSuchEntityException(Exception):
                pass

        def __init__(self):
            self.puts=[]

        def get_role(self, RoleName):
            return {"Role": {"Arn": f"arn:aws:iam::123456789012:role/{RoleName}"}}

        def attach_role_policy(self, **kwargs):
            pass

        def put_role_policy(self, **kwargs):
            self.puts.append(kwargs)

    class Fake_Role_Session:
        def __init__(self, iam):
            self.iam=iam

        def client(self, name):
            return self.iam

    iam=Fake_Role_Iam()
    for _ in range(2):
        for role in setup_roles.ROLES:
            setup_roles.setup_role(Fake_Role_Session(iam), role)

    assert len(iam.puts) == 2 and iam.puts[0] == iam.puts[1]
    put=iam.puts[0]
    assert put["RoleName"] == "ecsTaskExecutionRole" and put["PolicyName"] == "DeployWizardReadOwnSecrets"
    statement=json.loads(put["PolicyDocument"])["Statement"]
    assert statement == [{"Sid": "ReadDeployWizardSecrets", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
                          "Resource": "arn:aws:secretsmanager:*:123456789012:secret:deploy-wizard/*"}]
