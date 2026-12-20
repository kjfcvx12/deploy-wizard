import logging
import re
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from httpx import AsyncClient, ASGITransport

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.accounts import services as accounts_module
from features.accounts.services import Aws_Account_Service, CFN_CROSS_ROLE_NAME

from auth_helpers import make_user, auth_header


# AWS 계정 등록 퀵 생성 링크 + 계정 번호로 연결 확인 (docs/api-spec.md). AWS 는 가짜

TEMPLATE_URL="https://s3.ap-northeast-2.amazonaws.com/deploy-wizard-templates-999999999999/templates/deploy_wizard_role-v2.yaml"
TEMPLATE_FILE=Path(__file__).resolve().parent.parent / "features" / "accounts" / "cloudformation" / "deploy_wizard_role.yaml"
SERVER_ACCOUNT="999999999999"
USER_ACCOUNT="333333333333"
ROLE_ARN=f"arn:aws:iam::{USER_ACCOUNT}:role/{CFN_CROSS_ROLE_NAME}"


def access_denied() -> ClientError:
    return ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to perform sts:AssumeRole"}}, "AssumeRole")


# 퀵 생성 주소를 풀어 본다 - 콘솔은 # 뒤의 경로와 쿼리를 읽는다
def quick_parts(url:str) -> tuple[str, dict]:
    fragment=urlparse(url).fragment
    path, _, query=fragment.partition("?")
    return path, {key: values[0] for key, values in parse_qs(query, keep_blank_values=True).items()}


# 주소 만들기 - 템플릿 주소를 시험 값으로 고정한다
@pytest.fixture
def template_on(monkeypatch):
    monkeypatch.setattr(settings, "aws_template_url", TEMPLATE_URL)


# 퀵 생성 주소는 템플릿 주소·스택 이름·두 파라미터를 URL 인코딩해 싣는다 - 값이 어긋나거나 깨지지 않는다
def test_quick_create_url_carries_encoded_template_and_params(template_on):
    url=Aws_Account_Service.services_aws_account_quick_create_url("us-east-1", "ext+id/with=odd&chars ", SERVER_ACCOUNT)

    assert url.startswith("https://us-east-1.console.aws.amazon.com/cloudformation/home?region=us-east-1#/stacks/create/review?")
    path, query=quick_parts(url)
    assert path == "/stacks/create/review"
    assert query["templateURL"] == TEMPLATE_URL
    assert query["stackName"] == "deploy-wizard"
    assert query["param_TrustedAwsAccountId"] == SERVER_ACCOUNT
    assert query["param_ExternalId"] == "ext+id/with=odd&chars "
    # 날것 그대로 넣지 않는다 (인코딩되어 한 값으로 남는다)
    assert TEMPLATE_URL not in url and "ext+id/with" not in url


# 리전은 사용자 입력이라 형식이 이상하면 주소에 넣지 않고 기본 리전으로
def test_quick_create_url_rejects_bad_region(template_on):
    for bad in ("evil.com/#", "us-east-1.evil.com", "../x", "", None, "UP-EAST-1"):
        url=Aws_Account_Service.services_aws_account_quick_create_url(bad, "ext", SERVER_ACCOUNT)
        assert url.startswith(f"https://{settings.aws_region}.console.aws.amazon.com/cloudformation/home?region={settings.aws_region}#/stacks/create/review?"), bad

    assert Aws_Account_Service.services_aws_account_quick_create_url("eu-west-1", "ext", SERVER_ACCOUNT).startswith("https://eu-west-1.console.aws.amazon.com/")


# 템플릿 주소가 없거나, https 가 아니거나, amazonaws.com 이 아니면 링크를 만들지 않는다
@pytest.mark.parametrize("value", [
    None, "", "   ",
    "http://s3.ap-northeast-2.amazonaws.com/b/k.yaml",
    "https://evil.example.com/b/k.yaml",
    "https://amazonaws.com.evil.com/b/k.yaml",
    "https://evilamazonaws.com/b/k.yaml",
    "https://s3.amazonaws.com@evil.com/b/k.yaml",
    "https://user:pw@s3.ap-northeast-2.amazonaws.com/b/k.yaml",
    "https://evil.com\\@s3.amazonaws.com/b/k.yaml",
    "https://s3.ap-northeast-2.amazonaws.com/b/k yaml",
    "https://s3.ap-northeast-2.amazonaws.com:notaport/b/k.yaml",
    "https://s3.ap-northeast-2.amazonaws.com:99999999/b/k.yaml",
    "ftp://s3.amazonaws.com/b/k.yaml",
    "javascript:alert(1)",
])
def test_quick_create_url_none_without_valid_template_url(monkeypatch, value):
    monkeypatch.setattr(settings, "aws_template_url", value)

    assert Aws_Account_Service.services_aws_account_template_url() is None
    assert Aws_Account_Service.services_aws_account_quick_create_url("ap-northeast-2", "ext", SERVER_ACCOUNT) is None


# 가상 호스트 방식 S3 주소도 받는다
def test_quick_create_url_accepts_virtual_hosted_s3_url(monkeypatch):
    virtual="https://deploy-wizard-templates-999999999999.s3.ap-northeast-2.amazonaws.com/templates/deploy_wizard_role-v2.yaml"
    monkeypatch.setattr(settings, "aws_template_url", virtual)

    assert quick_parts(Aws_Account_Service.services_aws_account_quick_create_url("ap-northeast-2", "ext", SERVER_ACCOUNT))[1]["templateURL"] == virtual


# 링크는 NoEcho 파라미터를 무시한다 - 템플릿의 두 파라미터는 NoEcho 가 아니어야 하고, 역할 이름 상수는 템플릿과 같아야 한다
def test_template_parameters_are_not_noecho_and_role_name_matches():
    text=TEMPLATE_FILE.read_text(encoding="utf-8")
    parameters=text.split("\nParameters:", 1)[1].split("\nResources:", 1)[0]

    assert "TrustedAwsAccountId:" in parameters and "ExternalId:" in parameters
    assert "noecho" not in parameters.lower()

    match=re.search(r"DeployWizardTrustRole:.*?RoleName:\s*(\S+)", text, re.S)
    assert match and match.group(1) == CFN_CROSS_ROLE_NAME


# AWS 가짜 한 벌 - 서버 세션과 역할 세션을 구분하고 ExternalId 를 보는 역할을 흉내 낸다
class Fake_Aws:
    SERVER_SESSION="SERVER_SESSION"

    def __init__(self):
        self.role_account=USER_ACCOUNT
        self.checks_external_id=True
        self.assume_error=None
        self.good_external_id=None
        self.assumed=[]

    def get_aws_session(self):
        return self.SERVER_SESSION

    def get_assumed_session(self, role_arn, external_id):
        self.assumed.append((role_arn, external_id))
        if self.assume_error:
            raise self.assume_error
        if self.checks_external_id and external_id != self.good_external_id:
            raise access_denied()
        return f"ROLE_SESSION:{self.role_account}"

    def get_account_id(self, session):
        if session == self.SERVER_SESSION:
            return SERVER_ACCOUNT
        return session.split(":", 1)[1]


@pytest_asyncio.fixture
async def aws(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.setattr(settings, "aws_template_url", TEMPLATE_URL)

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


# 켬 모드로 바꾸고 사용자를 만든다
async def user_on(monkeypatch, email:str="user@example.com") -> int:
    async with AsyncSessionLocal() as db:
        u_id=await make_user(db, email)

    monkeypatch.setattr(settings, "auth_enabled", True)
    return u_id


# 계정을 만들고 fake 가 올바른 ExternalId 를 알게 한다 - 반환: (a_id, 응답 본문)
async def account_create(aws:Fake_Aws, headers:dict|None=None) -> tuple[int, dict]:
    response=await aws.client.post("/api/accounts/aws", json={"label": "mine", "region": "ap-northeast-2"}, headers=headers or {})
    assert response.status_code == 201, response.text
    aws.good_external_id=response.json()["external_id"]
    return response.json()["a_id"], response.json()


async def account_row(a_id:int) -> dict:
    from features.accounts.models import Aws_Account

    async with AsyncSessionLocal() as db:
        account=await db.get(Aws_Account, a_id)
        return {"status": account.status, "role_arn": account.role_arn, "aws_account_id": account.aws_account_id,
                "last_error": account.last_error, "last_verified_at": account.last_verified_at}


# 등록 응답에 퀵 생성 주소가 실리고, ExternalId 는 그 주소에만 같이 들어 있다
@pytest.mark.asyncio
async def test_create_returns_quick_create_url_with_external_id(aws):
    a_id, body=await account_create(aws)
    path, query=quick_parts(body["quick_create_url"])

    assert path == "/stacks/create/review"
    assert query["param_ExternalId"] == body["external_id"]
    assert query["param_TrustedAwsAccountId"] == body["our_account_id"] == SERVER_ACCOUNT
    assert query["templateURL"] == TEMPLATE_URL

    # 이후 조회에는 ExternalId 도 주소도 나오지 않는다
    read=(await aws.client.get(f"/api/accounts/aws/{a_id}")).text
    assert body["external_id"] not in read and "quick_create_url" not in read


# 템플릿 주소를 설정하지 않으면 quick_create_url 은 null - 옛 동작 그대로
@pytest.mark.asyncio
async def test_create_quick_create_url_is_null_without_template_url(aws, monkeypatch):
    monkeypatch.setattr(settings, "aws_template_url", None)

    _, body=await account_create(aws)
    assert body["quick_create_url"] is None
    assert body["stack_create_url"].endswith("#/stacks/create")


# 끔 모드 - 번호로 연결하면 ARN 을 만들어 확인하고 verified
@pytest.mark.asyncio
async def test_connect_derives_role_arn_and_verifies(aws):
    a_id, _=await account_create(aws)

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "verified"
    assert response.json()["role_arn"] == ROLE_ARN
    assert "external_id" not in response.text

    row=await account_row(a_id)
    assert row["status"] == "verified" and row["role_arn"] == ROLE_ARN and row["aws_account_id"] == USER_ACCOUNT
    assert aws.assumed[0][0] == ROLE_ARN


# 스택이 아직 없으면(첫 assume AccessDenied) 200 으로 지금 행 그대로 - 아무것도 기록하지 않는다 (끔·켬 모드 모두)
@pytest.mark.asyncio
async def test_connect_pending_access_denied_returns_row_unchanged(aws, monkeypatch):
    for mode_on in (False, True):
        headers={}
        if mode_on:
            u_id=await user_on(monkeypatch, "denied@example.com")
            headers=auth_header(u_id)

        a_id, _=await account_create(aws, headers)
        aws.assume_error=access_denied()

        response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending"
        assert response.json()["role_arn"] is None and response.json()["last_error"] is None

        row=await account_row(a_id)
        assert row["status"] == "pending" and row["role_arn"] is None and row["aws_account_id"] is None and row["last_error"] is None
        assert row["last_verified_at"] is None

        # 나중에 스택이 만들어지면 같은 호출이 verified 로 닫는다
        aws.assume_error=None
        done=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)
        assert done.status_code == 200 and done.json()["status"] == "verified"


# 이미 verified 인 계정은 AccessDenied 지름길을 타지 않는다 - 같은 ARN 이면 역할 ARN 등록과 똑같이 400 + invalid (거짓 연결됨 응답 없음)
@pytest.mark.asyncio
async def test_connect_verified_same_arn_access_denied_is_not_false_connected(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)

    first=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)
    assert first.status_code == 200 and first.json()["status"] == "verified"

    # 스택·역할이 지워져 같은 ARN 의 assume 이 거절된다
    aws.assume_error=access_denied()
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)
    assert response.status_code == 400
    assert "verified" not in response.text

    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["last_error"]

    # PATCH role-arn 과 같은 결과다
    other_id, _=await account_create(aws, headers)
    aws.assume_error=None
    assert (await aws.client.post(f"/api/accounts/aws/{other_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)).status_code == 200
    aws.assume_error=access_denied()
    patched=await aws.client.patch(f"/api/accounts/aws/{other_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=headers)
    assert patched.status_code == response.status_code == 400
    assert (await account_row(other_id))["status"] == row["status"]


# 이미 verified 인 계정에 다른 번호로 연결했다가 AccessDenied 면 400 - 잘 연결된 역할은 그대로 둔다 (PATCH 와 같다)
@pytest.mark.asyncio
async def test_connect_verified_different_account_access_denied_keeps_good_role(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)

    assert (await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)).status_code == 200
    before=await account_row(a_id)
    assert before["status"] == "verified"

    aws.assume_error=access_denied()
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": "444444444444"}, headers=headers)
    assert response.status_code == 400

    after=await account_row(a_id)
    assert after == before

    patched=await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn",
                                   json={"role_arn": f"arn:aws:iam::444444444444:role/{CFN_CROSS_ROLE_NAME}"}, headers=headers)
    assert patched.status_code == 400 and patched.json()["detail"] == response.json()["detail"]
    assert await account_row(a_id) == before


# AccessDeniedException 도 같은 취급
@pytest.mark.asyncio
async def test_connect_access_denied_exception_is_also_pending(aws):
    a_id, _=await account_create(aws)
    aws.assume_error=ClientError({"Error": {"Code": "AccessDeniedException", "Message": "denied"}}, "AssumeRole")

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT})
    assert response.status_code == 200 and response.json()["status"] == "pending"
    assert (await account_row(a_id))["last_error"] is None


# 남의 a_id 는 404 - AWS 를 부르기 전에 막는다
@pytest.mark.asyncio
async def test_connect_foreign_account_is_404_without_aws_call(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        owner=await make_user(db, "owner@example.com")
        other=await make_user(db, "other@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)

    a_id, _=await account_create(aws, auth_header(owner))
    aws.assumed.clear()

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=auth_header(other))
    assert response.status_code == 404
    assert aws.assumed == []
    assert (await account_row(a_id))["status"] == "pending"

    missing=await aws.client.post("/api/accounts/aws/99999/connect", json={"aws_account_id": USER_ACCOUNT}, headers=auth_header(other))
    assert missing.status_code == 404


# 계정 번호가 12자리 숫자가 아니면 422 - AWS 를 부르지 않는다
@pytest.mark.asyncio
async def test_connect_rejects_bad_account_id(aws):
    a_id, _=await account_create(aws)
    aws.assumed.clear()

    for bad in ("12345678901", "1234567890123", "12345678901a", "1234-5678-9012", "123456789 12", " 33333333333", "٣٣٣٣٣٣٣٣٣٣٣٣", "333333333333\n", "", 333333333333):
        response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": bad})
        assert response.status_code == 422, bad

    # 번호를 비우면 스택의 콜백이 알려 준 번호를 쓴다 - 아직 없으면 422 가 아니라 기다리는 중(pending)이고 AWS 도 부르지 않는다 (tests/test_aws_callback.py)
    waiting=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={})
    assert waiting.status_code == 200 and waiting.json()["status"] == "pending"
    assert aws.assumed == []


# 켬 모드 - 관문이 거절하면(ExternalId 를 안 보는 역할) 지금 역할 ARN 등록과 똑같이 400 + invalid 기록, 서버 관문은 그대로 쓴다
@pytest.mark.asyncio
async def test_connect_gate_rejection_is_400_as_today(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id, body=await account_create(aws, auth_header(u_id))
    aws.checks_external_id=False

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=auth_header(u_id))
    assert response.status_code == 400
    assert "ExternalId" in response.json()["detail"]
    assert body["external_id"] not in response.text

    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["role_arn"] is None and row["aws_account_id"] is None

    # PATCH role-arn 과 같은 결과다
    other_id, _=await account_create(aws, auth_header(u_id))
    patched=await aws.client.patch(f"/api/accounts/aws/{other_id}/role-arn", json={"role_arn": ROLE_ARN}, headers=auth_header(u_id))
    assert patched.status_code == 400 and patched.json()["detail"] == response.json()["detail"]


# 켬 모드 - 서버 자신의 계정 번호면 허락 플래그 없는 사용자는 400 (관문 (a))
@pytest.mark.asyncio
async def test_connect_server_account_needs_flag(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id, _=await account_create(aws, auth_header(u_id))
    aws.role_account=SERVER_ACCOUNT

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": SERVER_ACCOUNT}, headers=auth_header(u_id))
    assert response.status_code == 400
    assert (await account_row(a_id))["role_arn"] is None


# 일시 오류(스로틀·5xx)는 503 - 아무것도 기록하지 않는다 (켬·끔 모드 모두 pending 유지가 아니라 끔 모드는 옛 동작)
@pytest.mark.asyncio
async def test_connect_transient_error_is_503_and_stores_nothing_on_mode(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id, _=await account_create(aws, auth_header(u_id))
    aws.assume_error=ClientError({"Error": {"Code": "Throttling", "Message": "Rate exceeded"}}, "AssumeRole")

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=auth_header(u_id))
    assert response.status_code == 503

    row=await account_row(a_id)
    assert row["status"] == "pending" and row["role_arn"] is None and row["last_error"] is None


# 확정 거절(형식 오류 ValidationError 등)은 지금처럼 400 + 기록 - 번호가 틀려 AccessDenied 가 오는 것과 다르다
@pytest.mark.asyncio
async def test_connect_definite_rejection_is_400_as_today(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id, _=await account_create(aws, auth_header(u_id))
    aws.assume_error=ClientError({"Error": {"Code": "ValidationError", "Message": "bad arn"}}, "AssumeRole")

    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=auth_header(u_id))
    assert response.status_code == 400

    row=await account_row(a_id)
    assert row["status"] == "invalid" and row["role_arn"] is None and row["last_error"]


# ExternalId 는 서버 로그에 남지 않는다 - 등록·연결 확인 전 과정의 로그에서 찾을 수 없다
@pytest.mark.asyncio
async def test_external_id_never_logged(aws, caplog):
    caplog.set_level(logging.DEBUG)

    a_id, body=await account_create(aws)
    aws.assume_error=access_denied()
    await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT})
    aws.assume_error=None
    await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT})

    assert body["external_id"] not in caplog.text
    # 퀵 생성 주소(ExternalId 가 든)도 로그로 나가지 않는다
    assert body["quick_create_url"] not in caplog.text


# CloudFormation 이 템플릿을 읽을 때 한글이 ? 로 깨진다 (실제 get_template_summary 로 확인, S3 Content-Type charset 을 줘도 같았다) - 사용자 콘솔에 보이는 설명은 ASCII 영어로 둔다. 주석(#)은 콘솔에 안 보이므로 한글이어도 된다
def test_template_user_visible_text_is_ascii():
    from pathlib import Path

    path=Path(accounts_module.__file__).parent / "cloudformation" / "deploy_wizard_role.yaml"
    bad=[(number, line) for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
         if not line.strip().startswith("#") and any(ord(char) > 127 for char in line)]
    assert bad == []


# 이미 역할이 저장된 계정의 AccessDenied 는 원인 후보 안내를 덧붙인다 - 신뢰 계정·ExternalId·번호 세 가지 (ARN 등록과 같은 문구)
@pytest.mark.asyncio
async def test_assume_denied_adds_cause_hint(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)

    assert (await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)).status_code == 200

    aws.assume_error=access_denied()
    response=await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": USER_ACCOUNT}, headers=headers)
    detail=response.json()["detail"]

    assert response.status_code == 400
    assert "TrustedAwsAccountId" in detail and "ExternalId" in detail and "CREATE_COMPLETE" in detail
    assert (await account_row(a_id))["last_error"] == detail.removeprefix("AWS 역할을 확인하지 못했습니다 :")


# 접근 거부가 아닌 오류에는 안내를 붙이지 않는다
def test_assume_error_text_no_hint_for_other_errors():
    from features.accounts.services import Aws_Account_Service

    other=ClientError({"Error": {"Code": "ValidationError", "Message": "bad arn"}}, "AssumeRole")
    assert "TrustedAwsAccountId" not in Aws_Account_Service.services_aws_account_assume_error_text(other)
    assert "TrustedAwsAccountId" in Aws_Account_Service.services_aws_account_assume_error_text(access_denied())
