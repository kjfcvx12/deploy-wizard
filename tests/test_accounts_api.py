import pytest
import pytest_asyncio
import httpx
import jwt as pyjwt
from httpx import AsyncClient, ASGITransport
from botocore.exceptions import ClientError

from shared.database import Base, async_engine

from features.accounts import services as accounts_module


class Fake_Response:
    def __init__(self, status_code, json_data):
        self.status_code=status_code
        self._json=json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            request=httpx.Request("GET", "https://api.github.com/x")
            response=httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("error", request=request, response=response)

    def json(self):
        return self._json


class Fake_Async_Client:
    def __init__(self, response):
        self._response=response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, headers=None, params=None):
        return self._response

    async def post(self, url, headers=None, json=None):
        return self._response


@pytest_asyncio.fixture
async def client():
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# AWS 계정 등록 - 생성 직후에만 external_id 를 보여주고, 이후 조회에는 안 나온다
@pytest.mark.asyncio
async def test_aws_account_create_hides_secret_afterward(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "111111111111")

    response=await client.post("/api/accounts/aws", json={"label": "내 서브 계정", "region": "ap-northeast-2"})
    assert response.status_code == 201

    body=response.json()
    assert body["external_id"]
    assert body["our_account_id"] == "111111111111"
    assert body["template_download_url"] == "/api/accounts/aws/template"
    assert body["stack_create_url"] == "https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create"
    a_id=body["a_id"]

    read=(await client.get(f"/api/accounts/aws/{a_id}")).json()
    assert "external_id" not in read
    assert "external_id_encrypted" not in read
    assert read["status"] == "pending"
    assert read["role_arn"] is None


# 서버 자신의 AWS 자격이 끊기면 영어 원문·터미널 명령 대신 사용자용 문장으로 503, 계정 행은 남지 않는다
@pytest.mark.asyncio
async def test_aws_account_create_server_credential_expired_is_503_without_raw_text(client, monkeypatch):
    def expired(session):
        raise RuntimeError("Your session has expired or credentials have changed. Please reauthenticate using 'aws login'.")

    monkeypatch.setattr(accounts_module, "get_account_id", expired)

    response=await client.post("/api/accounts/aws", json={"label": "내 서브 계정", "region": "ap-northeast-2"})
    assert response.status_code == 503
    assert response.json()["detail"] == accounts_module.MESSAGE_SERVER_AWS_UNAVAILABLE
    assert "aws login" not in response.json()["detail"]

    assert (await client.get("/api/accounts/aws")).json() == []


# 스택 생성 주소 - 리전은 사용자 입력이라 형식이 이상하면 주소에 넣지 않고 기본 리전으로
def test_aws_account_stack_create_url_rejects_bad_region():
    from features.accounts.services import Aws_Account_Service

    assert Aws_Account_Service.services_aws_account_stack_create_url("us-east-1").startswith("https://us-east-1.console.aws.amazon.com/")

    for bad in ["evil.example/x", "us-east-1.evil.com", "", None]:
        url=Aws_Account_Service.services_aws_account_stack_create_url(bad)
        assert url.startswith(f"https://{accounts_module.settings.aws_region}.console.aws.amazon.com/")


@pytest.mark.asyncio
async def test_aws_account_404(client):
    assert (await client.get("/api/accounts/aws/999")).status_code == 404


# 역할 ARN 등록 - AssumeRole 이 성공하면 verified
@pytest.mark.asyncio
async def test_aws_account_attach_role_success(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: object())

    response=await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"})
    assert response.status_code == 200

    body=response.json()
    assert body["status"] == "verified"
    assert body["aws_account_id"] == "222222222222"
    assert body["last_verified_at"]


# 연결된 계정에 배포할 때 쓸 ECS 역할 - CFN 템플릿이 그 계정에 만든 것. 연결 없으면 None, 연결 미완료면 막는다
@pytest.mark.asyncio
async def test_aws_account_role_arns(client, monkeypatch):
    from shared.database import AsyncSessionLocal
    from features.accounts.services import Aws_Account_Service

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: object())
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    async with AsyncSessionLocal() as db:
        assert await Aws_Account_Service.services_aws_account_role_arns(db, None) is None

        with pytest.raises(ValueError):
            await Aws_Account_Service.services_aws_account_role_arns(db, a_id)

    await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"})

    async with AsyncSessionLocal() as db:
        assert await Aws_Account_Service.services_aws_account_role_arns(db, a_id) == (
            "arn:aws:iam::222222222222:role/DeployWizardEcsTaskExecutionRole",
            "arn:aws:iam::222222222222:role/DeployWizardEcsInfrastructureRole",
        )


class Fake_S3:
    def __init__(self, buckets, denied=False):
        self.buckets=buckets
        self.denied=denied
        self.deleted=[]

    def list_buckets(self):
        if self.denied:
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to perform: s3:ListAllMyBuckets"}}, "ListBuckets")
        return {"Buckets": [{"Name": name} for name in self.buckets]}

    def get_paginator(self, name):
        s3=self

        class Paginator:
            def paginate(self, Bucket):
                keys=s3.buckets[Bucket]
                return [{"Contents": [{"Key": key} for key in keys[:1]]}, {"Contents": [{"Key": key} for key in keys[1:]]}, {}]

        return Paginator()

    def delete_object(self, Bucket, Key):
        self.deleted.append((Bucket, Key))


class Fake_S3_Session:
    def __init__(self, s3):
        self.s3=s3

    def client(self, name):
        return self.s3


# 템플릿 파일 삭제 - cf-templates-* 버킷의 우리 템플릿만 지운다. 다른 파일·다른 버킷은 우리 것이 아니다 (설계 제약 8)
def test_aws_account_template_files_delete_only_ours():
    from features.accounts.services import Aws_Account_Service

    s3=Fake_S3({
        "cf-templates-abc123-ap-northeast-2": ["2026-10-06T083009.545Zi8s-deploy_wizard_role.yaml", "2026-01-01T000000.000Zabc-someone-else.yaml",
                                              "2026-10-07T010101.000Zxyz-deploy_wizard_role.yaml"],
        "my-app-data": ["2026-10-06T083009.545Zi8s-deploy_wizard_role.yaml"],
        "cf-templates-abc123-us-east-1": ["not-deploy_wizard_role.yaml.bak"],
    })

    deleted=Aws_Account_Service.services_aws_account_template_files_delete(Fake_S3_Session(s3))

    assert deleted == 2
    assert s3.deleted == [
        ("cf-templates-abc123-ap-northeast-2", "2026-10-06T083009.545Zi8s-deploy_wizard_role.yaml"),
        ("cf-templates-abc123-ap-northeast-2", "2026-10-07T010101.000Zxyz-deploy_wizard_role.yaml"),
    ]


# [템플릿 파일 삭제] 버튼 - 연결 전이면 400, 역할에 권한이 없으면(옛 템플릿으로 만든 스택) 스택 업데이트를 안내하는 403
@pytest.mark.asyncio
async def test_aws_account_template_cleanup_api(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    assert (await client.delete(f"/api/accounts/aws/{a_id}/template-files")).status_code == 400
    assert (await client.delete("/api/accounts/aws/999/template-files")).status_code == 404

    s3=Fake_S3({"cf-templates-abc123-ap-northeast-2": ["2026-10-06T083009.545Zi8s-deploy_wizard_role.yaml"]})
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: Fake_S3_Session(s3))
    await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"})

    response=await client.delete(f"/api/accounts/aws/{a_id}/template-files")
    assert response.status_code == 200
    assert response.json()["deleted"] == 1

    s3.denied=True
    response=await client.delete(f"/api/accounts/aws/{a_id}/template-files")
    assert response.status_code == 403
    assert "스택을 업데이트" in response.json()["detail"]

    # 연결 자체는 그대로다
    assert (await client.get(f"/api/accounts/aws/{a_id}")).json()["status"] == "verified"


class Fake_Iam:
    def __init__(self, tags=None, denied=False):
        self.tags=tags or []
        self.denied=denied
        self.asked=[]

    def get_role(self, RoleName):
        self.asked.append(RoleName)
        if self.denied:
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to perform: iam:GetRole"}}, "GetRole")
        return {"Role": {"RoleName": RoleName, "Tags": self.tags}}


class Fake_Iam_Session:
    def __init__(self, iam, s3=None):
        self.iam=iam
        self.s3=s3 or Fake_S3({})

    def client(self, name):
        return self.s3 if name == "s3" else self.iam


ROLE_ARN="arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"


# 사용자 계정에 깔린 템플릿 버전 - 역할 태그로 읽는다. 태그가 없거나 읽을 권한이 없는 옛 스택은 0 (= 업데이트 필요)
def test_aws_account_template_version():
    from features.accounts.services import Aws_Account_Service

    iam=Fake_Iam(tags=[{"Key": "managed-by", "Value": "deploy-wizard"}, {"Key": "template-version", "Value": "2"}])
    assert Aws_Account_Service.services_aws_account_template_version(Fake_Iam_Session(iam), ROLE_ARN) == 2
    assert iam.asked == ["DeployWizardCrossAccountRole"]

    assert Aws_Account_Service.services_aws_account_template_version(Fake_Iam_Session(Fake_Iam(tags=[{"Key": "managed-by", "Value": "deploy-wizard"}])), ROLE_ARN) == 0
    assert Aws_Account_Service.services_aws_account_template_version(Fake_Iam_Session(Fake_Iam(denied=True)), ROLE_ARN) == 0


# 템플릿의 버전 태그와 코드의 TEMPLATE_VERSION 이 어긋나면 "업데이트 필요"가 영원히 뜨거나 영원히 안 뜬다
def test_aws_account_template_version_matches_template():
    from pathlib import Path

    template=(Path(accounts_module.__file__).parent / "cloudformation" / "deploy_wizard_role.yaml").read_text(encoding="utf-8")

    assert f"- Key: {accounts_module.TEMPLATE_VERSION_TAG}\n          Value: '{accounts_module.TEMPLATE_VERSION}'\n" in template
    assert "Action: iam:GetRole" in template


# [스택 업데이트 필요] 표시의 근거 - 옛 스택이면 update_needed, 최신이면 아니다. 연결 전이면 400
@pytest.mark.asyncio
async def test_aws_account_template_status_api(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    assert (await client.get(f"/api/accounts/aws/{a_id}/template-status")).status_code == 400

    iam=Fake_Iam(denied=True)
    s3=Fake_S3({"cf-templates-abc123-ap-northeast-2": ["2026-10-06T083009.545Zi8s-deploy_wizard_role.yaml", "other.yaml"]})
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: Fake_Iam_Session(iam, s3))
    await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN})

    # 옛 스택 - 목록 권한도 없으니 파일은 세지 않는다 (버튼을 안 보여준다)
    body=(await client.get(f"/api/accounts/aws/{a_id}/template-status")).json()
    assert body["update_needed"] is True
    assert body["current_version"] == 0 and body["latest_version"] == accounts_module.TEMPLATE_VERSION
    assert body["template_file_count"] == 0
    assert body["template_download_url"] == "/api/accounts/aws/template"
    assert body["stack_list_url"].endswith("#/stacks")

    iam.denied=False
    iam.tags=[{"Key": "template-version", "Value": str(accounts_module.TEMPLATE_VERSION)}]
    body=(await client.get(f"/api/accounts/aws/{a_id}/template-status")).json()
    assert body["update_needed"] is False and body["current_version"] == accounts_module.TEMPLATE_VERSION
    assert body["template_file_count"] == 1

    # 지우고 나면 0 - 화면이 [템플릿 파일 삭제]를 숨기고 "남은 파일 없음"으로 바꾼다
    assert (await client.delete(f"/api/accounts/aws/{a_id}/template-files")).json()["deleted"] == 1
    s3.buckets["cf-templates-abc123-ap-northeast-2"]=["other.yaml"]
    assert (await client.get(f"/api/accounts/aws/{a_id}/template-status")).json()["template_file_count"] == 0


# 템플릿의 역할 이름과 코드의 상수가 어긋나면 연결된 계정 배포가 깨진다
def test_aws_account_template_role_names_match():
    from pathlib import Path

    template=(Path(accounts_module.__file__).parent / "cloudformation" / "deploy_wizard_role.yaml").read_text(encoding="utf-8")

    assert f"RoleName: {accounts_module.CFN_EXECUTION_ROLE_NAME}\n" in template
    assert f"RoleName: {accounts_module.CFN_INFRASTRUCTURE_ROLE_NAME}\n" in template


# 역할 ARN 등록 - AssumeRole 거부되면 invalid + 이유 저장, 재시도할 수 있게 예외를 400 으로
@pytest.mark.asyncio
async def test_aws_account_attach_role_failure_then_reverify(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "333333333333")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    def fail_assume(role_arn, external_id):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to assume role"}}, "AssumeRole")

    monkeypatch.setattr(accounts_module, "get_assumed_session", fail_assume)

    response=await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::333333333333:role/x"})
    assert response.status_code == 400
    assert "확인하지 못했습니다" in response.json()["detail"]

    read=(await client.get(f"/api/accounts/aws/{a_id}")).json()
    assert read["status"] == "invalid"
    assert read["last_error"]

    # 스택을 고치고 다시 확인하면 verified 로 바뀐다
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: object())
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "333333333333")

    reverified=(await client.post(f"/api/accounts/aws/{a_id}/reverify")).json()
    assert reverified["status"] == "verified"


@pytest.mark.asyncio
async def test_aws_account_reverify_without_role_arn(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "666666666666")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]
    assert (await client.post(f"/api/accounts/aws/{a_id}/reverify")).status_code == 400


# 삭제 - 연결이 없어져도 배포 기록은 그대로 (unlink 만)
@pytest.mark.asyncio
async def test_aws_account_delete(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "444444444444")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    assert (await client.delete(f"/api/accounts/aws/{a_id}")).status_code == 200
    assert (await client.get(f"/api/accounts/aws/{a_id}")).status_code == 404


@pytest.mark.asyncio
async def test_aws_account_template_download(client):
    response=await client.get("/api/accounts/aws/template")
    assert response.status_code == 200
    assert "DeployWizardCrossAccountRole" in response.text
    assert "ExternalId" in response.text


# 연결 안 된 배포는 지금까지처럼 개발 세션을 그대로 쓴다 (M1~M5 동작 유지)
@pytest.mark.asyncio
async def test_build_session_falls_back_when_no_account(monkeypatch):
    from shared.database import AsyncSessionLocal

    sentinel=object()
    monkeypatch.setattr(accounts_module, "get_aws_session", lambda: sentinel)

    async with AsyncSessionLocal() as db:
        session=await accounts_module.Aws_Account_Service.services_aws_account_build_session(db, None)

    assert session is sentinel


# 연결은 있지만 role_arn 이 아직 없으면 ValueError - pipeline 이 일반 실패로 받도록
@pytest.mark.asyncio
async def test_build_session_raises_when_not_verified(client, monkeypatch):
    from shared.database import AsyncSessionLocal

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "555555555555")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    with pytest.raises(ValueError):
        async with AsyncSessionLocal() as db:
            await accounts_module.Aws_Account_Service.services_aws_account_build_session(db, a_id)


# GitHub App JWT - 실제 RSA 키로 서명하고, 우리가 서명한 게 맞는지 검증까지 해본다
def test_github_app_jwt_is_signed_correctly(monkeypatch, tmp_path):
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization

    key=rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem=key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                          serialization.NoEncryption()).decode()
    key_path=tmp_path / "key.pem"
    key_path.write_text(pem)

    monkeypatch.setattr(accounts_module.settings, "github_app_id", "99999")
    monkeypatch.setattr(accounts_module.settings, "github_app_private_key_path", str(key_path))

    token=accounts_module.Github_Service.services_github_app_jwt()
    decoded=pyjwt.decode(token, key.public_key(), algorithms=["RS256"])

    assert decoded["iss"] == "99999"
    assert decoded["exp"] > decoded["iat"]


@pytest.mark.asyncio
async def test_github_install_url(client, monkeypatch):
    monkeypatch.setattr(accounts_module.settings, "github_app_slug", "deploy-wizard-test")

    # 주소는 우리 서버의 /start 상대 주소이고 5분짜리 티켓이 붙는다 (D7) - GitHub 주소와 state 는 브라우저가 /start 를 연 뒤에 생긴다
    response=await client.get("/api/accounts/github/install-url")
    url=response.json()["url"]
    assert url.startswith("/api/accounts/github/start?t=")
    ticket=pyjwt.decode(url.split("t=", 1)[1], options={"verify_signature": False})
    assert ticket["typ"] == "gh_ticket" and ticket["exp"] - ticket["iat"] == 300

    # /start 가 GitHub 설치 화면으로 보낸다 - 언제나 서명된 state 가 붙는다 (로그인 계획 Task 6 - 숫자 블록 번호가 아니다)
    started=await client.get(url, follow_redirects=False)
    assert started.status_code == 302
    assert started.headers["location"].startswith("https://github.com/apps/deploy-wizard-test/installations/new?state=")
    assert pyjwt.decode(started.headers["location"].split("state=", 1)[1], options={"verify_signature": False})["typ"] == "gh_state"

    # 운영자가 앱을 아직 등록하지 않았으면 깨진 주소(/apps//installations/new) 대신 한국어 안내
    monkeypatch.setattr(accounts_module.settings, "github_app_slug", None)
    response=await client.get("/api/accounts/github/install-url")
    assert response.status_code == 503
    assert "준비되지 않았습니다" in response.json()["detail"]


# 설치 콜백 - installation_id 를 받아 GitHub에서 계정 정보를 조회해 저장하고 화면으로 돌려보낸다
@pytest.mark.asyncio
async def test_github_callback_creates_installation(client, monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "selected"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    response=await client.get("/api/accounts/github/callback", params={"installation_id": 555}, follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/accounts?connected=github"

    installations=(await client.get("/api/accounts/github")).json()
    assert len(installations) == 1
    assert installations[0]["installation_id"] == 555
    assert installations[0]["account_login"] == "kjfcvx12"
    assert installations[0]["repository_selection"] == "selected"


# 연결 블록 - [+]로 빈 블록을 만들고, 그 안에서 AWS 와 GitHub 를 하나씩 잇는다. 블록을 지우면 AWS 연결은 같이, GitHub 설치는 남는다
@pytest.mark.asyncio
async def test_connection_block_flow(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    monkeypatch.setattr(accounts_module.settings, "github_app_slug", "deploy-wizard-test")
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "selected"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    assert (await client.get("/api/accounts/connections")).json() == []
    assert (await client.post("/api/accounts/connections", json={"label": ""})).status_code == 422

    block=(await client.post("/api/accounts/connections", json={"label": "운영"})).json()
    c_id=block["c_id"]
    assert block["aws"] is None and block["github"] is None

    # AWS - 블록 이름으로 계정이 만들어져 이어진다. 한 블록에 두 번은 안 된다
    setup=(await client.post(f"/api/accounts/connections/{c_id}/aws")).json()
    assert setup["label"] == "운영" and setup["external_id"]
    assert (await client.post(f"/api/accounts/connections/{c_id}/aws")).status_code == 409
    assert (await client.post("/api/accounts/connections/999/aws")).status_code == 404

    # GitHub - 설치 주소(/start)가 블록 번호를 서명한 state 로 싣고, 같은 브라우저(쿠키)의 콜백이 그 블록에 잇는다
    url=(await client.get("/api/accounts/github/install-url", params={"c_id": c_id})).json()["url"]
    state=(await client.get(url, follow_redirects=False)).headers["location"].split("state=", 1)[1]
    assert pyjwt.decode(state, options={"verify_signature": False})["c"] == c_id
    await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": state}, follow_redirects=False)

    block=(await client.get("/api/accounts/connections")).json()[0]
    assert block["aws"]["a_id"] == setup["a_id"] and block["aws"]["status"] == "pending"
    assert block["github"]["account_login"] == "kjfcvx12"
    g_id=block["github"]["g_id"]

    # 두 번째 블록은 이미 연결한 GitHub 를 골라 쓴다 (설치는 GitHub 계정마다 하나). 없는 설치는 404, null 이면 뗀다
    other=(await client.post("/api/accounts/connections", json={"label": "개발"})).json()["c_id"]
    assert (await client.patch(f"/api/accounts/connections/{other}", json={"github_installation_id": 999})).status_code == 404
    assert (await client.patch(f"/api/accounts/connections/{other}", json={"github_installation_id": g_id})).json()["github"]["g_id"] == g_id

    # 보내지 않은 쪽은 그대로다 - AWS 만 잇거나 떼도 GitHub 는 남는다
    shared=(await client.patch(f"/api/accounts/connections/{other}", json={"aws_account_id": setup["a_id"]})).json()
    assert shared["aws"]["a_id"] == setup["a_id"] and shared["github"]["g_id"] == g_id
    assert (await client.patch(f"/api/accounts/connections/{other}", json={"aws_account_id": None})).json()["github"]["g_id"] == g_id

    assert (await client.patch(f"/api/accounts/connections/{other}", json={"github_installation_id": None})).json()["github"] is None

    # 블록 삭제 - AWS 계정 연결은 같이 지워지고 GitHub 설치는 남는다
    assert (await client.delete(f"/api/accounts/connections/{c_id}")).status_code == 200
    assert (await client.get(f"/api/accounts/aws/{setup['a_id']}")).status_code == 404
    assert len((await client.get("/api/accounts/github")).json()) == 1
    assert [b["label"] for b in (await client.get("/api/accounts/connections")).json()] == ["개발"]


# 블록의 AWS 계정 바꾸기 - 이미 연결한 계정을 [선택]으로 잇는다. 여러 블록이 같은 계정을 가리킬 수 있다
@pytest.mark.asyncio
async def test_connection_select_aws_account(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")

    first=(await client.post("/api/accounts/connections", json={"label": "운영"})).json()["c_id"]
    second=(await client.post("/api/accounts/connections", json={"label": "개발"})).json()["c_id"]
    a_first=(await client.post(f"/api/accounts/connections/{first}/aws")).json()["a_id"]
    a_second=(await client.post(f"/api/accounts/connections/{second}/aws")).json()["a_id"]

    assert (await client.patch(f"/api/accounts/connections/{first}", json={"aws_account_id": 999})).status_code == 404
    assert (await client.patch(f"/api/accounts/connections/{first}", json={"aws_account_id": a_second})).json()["aws"]["a_id"] == a_second

    # 떨어져 나온 계정은 블록이 새로 생기지 않고 그대로 남아 다시 고를 수 있다
    blocks=(await client.get("/api/accounts/connections")).json()
    assert [(b["label"], b["aws"]["a_id"]) for b in blocks] == [("운영", a_second), ("개발", a_second)]
    assert len((await client.get("/api/accounts/aws")).json()) == 2

    # 같이 쓰는 계정은 블록 하나를 지워도 남고, 마지막으로 쓰던 블록을 지우면 같이 지워진다
    assert (await client.delete(f"/api/accounts/connections/{first}")).status_code == 200
    assert (await client.get(f"/api/accounts/aws/{a_second}")).status_code == 200
    assert (await client.delete(f"/api/accounts/connections/{second}")).status_code == 200
    assert (await client.get(f"/api/accounts/aws/{a_second}")).status_code == 404

    # 블록이 하나도 없으면 남은 계정에 블록이 생겨 화면에서 사라지지 않는다
    blocks=(await client.get("/api/accounts/connections")).json()
    assert [(b["label"], b["aws"]["a_id"]) for b in blocks] == [("운영", a_first)]


# 블록 도입 전에 연결한 AWS 계정은 목록을 읽을 때 블록이 생긴다. AWS 계정을 따로 지우면 블록에서 떨어진다
@pytest.mark.asyncio
async def test_connection_backfills_existing_aws_account(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    a_id=(await client.post("/api/accounts/aws", json={"label": "예전 연결"})).json()["a_id"]

    blocks=(await client.get("/api/accounts/connections")).json()
    assert [(b["label"], b["aws"]["a_id"], b["github"]) for b in blocks] == [("예전 연결", a_id, None)]
    assert len((await client.get("/api/accounts/connections")).json()) == 1

    await client.delete(f"/api/accounts/aws/{a_id}")
    blocks=(await client.get("/api/accounts/connections")).json()
    assert len(blocks) == 1 and blocks[0]["aws"] is None


# 블록 도입 전 데이터가 AWS 하나·GitHub 하나뿐이면 한 블록으로 묶어 준다 (누가 봐도 한 쌍)
@pytest.mark.asyncio
async def test_connection_backfill_pairs_single_aws_and_github(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "selected"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    a_id=(await client.post("/api/accounts/aws", json={"label": "test"})).json()["a_id"]
    await client.get("/api/accounts/github/callback", params={"installation_id": 555}, follow_redirects=False)

    blocks=(await client.get("/api/accounts/connections")).json()
    assert len(blocks) == 1
    assert blocks[0]["aws"]["a_id"] == a_id and blocks[0]["github"]["account_login"] == "kjfcvx12"


# 연결 확인 - 설치 토큰으로 실제 접근해 본 결과(레포 수·이름). 연결이 끊겼으면 한국어 400
@pytest.mark.asyncio
async def test_github_installation_check(client, monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "selected",
                             "token": "ghs_abc123", "total_count": 2,
                             "repositories": [{"full_name": "kjfcvx12/a"}, {"full_name": "kjfcvx12/b"}]})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    await client.get("/api/accounts/github/callback", params={"installation_id": 555}, follow_redirects=False)
    g_id=(await client.get("/api/accounts/github")).json()[0]["g_id"]

    body=(await client.get(f"/api/accounts/github/{g_id}/check")).json()
    assert body["account_login"] == "kjfcvx12"
    assert body["repository_count"] == 2
    assert body["repositories"] == ["kjfcvx12/a", "kjfcvx12/b"]

    assert (await client.get("/api/accounts/github/999/check")).status_code == 404

    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(Fake_Response(401, {})))
    response=await client.get(f"/api/accounts/github/{g_id}/check")
    assert response.status_code == 400
    assert "확인하지 못했습니다" in response.json()["detail"]


# 레포 목록 - 설치가 읽을 수 있는 레포의 주소를 돌려준다 (새 배포 폼의 주소 목록). 주소가 없으면 이름으로 만든다
@pytest.mark.asyncio
async def test_github_installation_repositories(client, monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "all",
                             "token": "ghs_abc123", "total_count": 2,
                             "repositories": [{"full_name": "kjfcvx12/a", "html_url": "https://github.com/kjfcvx12/a",
                                               "private": True, "default_branch": "main"},
                                              {"full_name": "kjfcvx12/b"}]})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    await client.get("/api/accounts/github/callback", params={"installation_id": 555}, follow_redirects=False)
    g_id=(await client.get("/api/accounts/github")).json()[0]["g_id"]

    body=(await client.get(f"/api/accounts/github/{g_id}/repositories")).json()
    assert body == [{"full_name": "kjfcvx12/a", "html_url": "https://github.com/kjfcvx12/a", "private": True, "default_branch": "main"},
                    {"full_name": "kjfcvx12/b", "html_url": "https://github.com/kjfcvx12/b", "private": False, "default_branch": None}]

    assert (await client.get("/api/accounts/github/999/repositories")).status_code == 404

    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(Fake_Response(401, {})))
    response=await client.get(f"/api/accounts/github/{g_id}/repositories")
    assert response.status_code == 400
    assert "불러오지 못했습니다" in response.json()["detail"]


# 클론용 설치 토큰 - 성공하면 토큰 문자열, 최소 권한(contents/metadata)만 요청한다
@pytest.mark.asyncio
async def test_github_installation_token_success(monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(201, {"token": "ghs_abc123"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    token=await accounts_module.Github_Service.services_github_installation_token(555)
    assert token == "ghs_abc123"


# 배포에 저장되는 것은 우리 g_id, GitHub API 가 받는 것은 GitHub 의 installation_id - 둘을 섞으면 실제 GitHub 에서 404 가 난다
# (mock 테스트가 토큰 함수를 통째로 막아서 오랫동안 못 잡았던 버그. 여기서는 번호가 실제로 바뀌는지를 본다)
@pytest.mark.asyncio
async def test_github_token_by_g_id_uses_github_installation_id(client, monkeypatch):
    from shared.database import AsyncSessionLocal

    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "kjfcvx12", "type": "User"}, "repository_selection": "all"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    await client.get("/api/accounts/github/callback", params={"installation_id": 168503578}, follow_redirects=False)
    g_id=(await client.get("/api/accounts/github")).json()[0]["g_id"]
    assert g_id != 168503578

    asked=[]
    async def spy_token(installation_id, permissions=None):
        asked.append(installation_id)
        return "ghs_abc123"

    monkeypatch.setattr(accounts_module.Github_Service, "services_github_installation_token", staticmethod(spy_token))

    async with AsyncSessionLocal() as db:
        assert await accounts_module.Github_Service.services_github_token_by_g_id(db, g_id) == "ghs_abc123"
        assert asked == [168503578]

        with pytest.raises(ValueError):
            await accounts_module.Github_Service.services_github_token_by_g_id(db, 999)


# 설치가 끊겼으면(401/404) ValueError - pipeline이 일반 실패로 받도록. HTTPException이 아니다
@pytest.mark.asyncio
async def test_github_installation_token_failure_is_value_error(monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(401, {"message": "Bad credentials"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    with pytest.raises(ValueError):
        await accounts_module.Github_Service.services_github_installation_token(555)


# 삭제 - 쓰던 배포는 남기고 연결만 뗀다 (GitHub 앱 자체는 지우지 않는다)
@pytest.mark.asyncio
async def test_github_installation_delete(client, monkeypatch):
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    fake=Fake_Response(200, {"account": {"login": "o", "type": "Organization"}, "repository_selection": "all"})
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(fake))

    await client.get("/api/accounts/github/callback", params={"installation_id": 777}, follow_redirects=False)
    g_id=(await client.get("/api/accounts/github")).json()[0]["g_id"]

    assert (await client.delete(f"/api/accounts/github/{g_id}")).status_code == 200
    assert (await client.get("/api/accounts/github")).json() == []


@pytest.mark.asyncio
async def test_github_installation_delete_404(client):
    assert (await client.delete("/api/accounts/github/999")).status_code == 404


# 계정 연결을 지울 때 그 계정을 쓰던 배포에 DB 자원(DB·스냅샷·비밀)이 남아 있으면 막지 않고 알린다 - 기록(Deploy_Database)이 deleted 가 아닌 것. ARN·비밀 값은 응답에 넣지 않는다
@pytest.mark.asyncio
async def test_account_delete_reports_leftover_database_resources_without_blocking(client, monkeypatch):
    from shared.database import AsyncSessionLocal
    from features.deploys.models import Deploy
    from features.databases.models import Deploy_Database

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "555555555555")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]
    other_id=(await client.post("/api/accounts/aws", json={"label": "y"})).json()["a_id"]
    secret_arn="arn:aws:secretsmanager:ap-northeast-2:555555555555:secret:deploy-wizard/db-1-AbCdEf"

    async with AsyncSessionLocal() as db:
        stopped=Deploy(repo_url="https://github.com/o/stopped-app", status="stopped", aws_account_id=a_id)
        dropped=Deploy(repo_url="https://github.com/o/dropped-app", status="deleted", aws_account_id=a_id)
        never=Deploy(repo_url="https://github.com/o/never-app", status="stopped", aws_account_id=a_id)
        elsewhere=Deploy(repo_url="https://github.com/o/other-account-app", status="stopped", aws_account_id=other_id)
        db.add_all([stopped, dropped, never, elsewhere])
        await db.flush()
        db.add_all([
            Deploy_Database(d_id=stopped.d_id, identifier=f"dw-db-{stopped.d_id}", state="snapshotted", snapshot_id="dw-stop-1-20261207010101", secret_arn=secret_arn),
            # 지워진 DB 라도 스냅샷을 남기는 정책이면 스냅샷·비밀이 남는다
            Deploy_Database(d_id=dropped.d_id, identifier=f"dw-db-{dropped.d_id}", state="deleted", snapshot_id="dw-final-2-20261207020202", secret_arn=secret_arn),
            # 감지만 하고 만든 적 없는 것은 AWS 에 아무것도 없다
            Deploy_Database(d_id=never.d_id, identifier=f"dw-db-{never.d_id}", state="detected"),
            Deploy_Database(d_id=elsewhere.d_id, identifier=f"dw-db-{elsewhere.d_id}", state="available", secret_arn=secret_arn)])
        await db.commit()
        ids=(stopped.d_id, dropped.d_id)

    response=await client.delete(f"/api/accounts/aws/{a_id}")

    assert response.status_code == 200, response.text
    body=response.json()
    assert body["leftover_database_resources"] == [
        f"#{ids[0]} https://github.com/o/stopped-app DB(snapshotted, 스냅샷 dw-stop-1-20261207010101, 비밀 남음)",
        f"#{ids[1]} https://github.com/o/dropped-app DB(deleted, 스냅샷 dw-final-2-20261207020202, 비밀 남음)"]
    assert "AWS 콘솔" in body["message"] and "other-account-app" not in response.text
    # 비밀·ARN 은 응답에 없다
    assert "arn:aws" not in response.text and "AbCdEf" not in response.text
    assert (await client.get(f"/api/accounts/aws/{a_id}")).status_code == 404


# 남은 DB 자원이 없으면 목록은 비고 안내도 없다
@pytest.mark.asyncio
async def test_account_delete_without_database_leftovers(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "666666666666")
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]

    body=(await client.delete(f"/api/accounts/aws/{a_id}")).json()

    assert body["leftover_database_resources"] == []
    assert body["message"] == "AWS 계정 연결 삭제"


# AWS 계정이 없는 블록을 지워도 200 이다 (남은 DB 자원 목록은 빈 목록)
@pytest.mark.asyncio
async def test_connection_delete_without_aws_account_is_ok(client):
    c_id=(await client.post("/api/accounts/connections", json={"label": "빈 블록"})).json()["c_id"]

    response=await client.delete(f"/api/accounts/connections/{c_id}")

    assert response.status_code == 200, response.text
    assert response.json() == {"message": "연결 블록 삭제", "leftover_database_resources": []}


# 같이 쓰는 계정이 있는 블록을 지워도 200 - 계정은 지우지 않으니 DB 자원 안내도 없다
@pytest.mark.asyncio
async def test_connection_delete_sharing_aws_account_is_ok(client, monkeypatch):
    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "777777777777")
    first=(await client.post("/api/accounts/connections", json={"label": "운영"})).json()["c_id"]
    second=(await client.post("/api/accounts/connections", json={"label": "개발"})).json()["c_id"]
    a_id=(await client.post(f"/api/accounts/connections/{first}/aws")).json()["a_id"]
    assert (await client.patch(f"/api/accounts/connections/{second}", json={"aws_account_id": a_id})).status_code == 200

    response=await client.delete(f"/api/accounts/connections/{first}")

    assert response.status_code == 200, response.text
    assert response.json()["leftover_database_resources"] == []
    assert (await client.get(f"/api/accounts/aws/{a_id}")).status_code == 200


# 마지막 블록을 지워 계정 연결도 같이 지워질 때 남은 DB 자원 안내를 그대로 전한다 (200)
@pytest.mark.asyncio
async def test_connection_delete_forwards_database_leftovers(client, monkeypatch):
    from shared.database import AsyncSessionLocal
    from features.deploys.models import Deploy
    from features.databases.models import Deploy_Database

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "888888888888")
    c_id=(await client.post("/api/accounts/connections", json={"label": "운영"})).json()["c_id"]
    a_id=(await client.post(f"/api/accounts/connections/{c_id}/aws")).json()["a_id"]
    async with AsyncSessionLocal() as db:
        deploy=Deploy(repo_url="https://github.com/o/stopped-app", status="stopped", aws_account_id=a_id)
        db.add(deploy)
        await db.flush()
        db.add(Deploy_Database(d_id=deploy.d_id, identifier="dw-db-x", state="snapshotted", snapshot_id="dw-stop-1-20261207010101"))
        await db.commit()

    response=await client.delete(f"/api/accounts/connections/{c_id}")

    assert response.status_code == 200, response.text
    assert response.json()["leftover_database_resources"] == [f"#{deploy.d_id} https://github.com/o/stopped-app DB(snapshotted, 스냅샷 dw-stop-1-20261207010101)"]
    assert response.json()["message"].startswith("연결 블록 삭제. ")


# 원격 빌더 세션 도우미 - 서버 세션은 get_aws_session 을, 작업 역할 세션은 외부 ID 없이 get_assumed_session 을 그대로 부른다
def test_builder_session_helpers_delegate(monkeypatch):
    server=object()
    job=object()
    calls=[]

    def fake_assume(role_arn, external_id, base_session=None):
        calls.append((role_arn, external_id, base_session))
        return job

    monkeypatch.setattr(accounts_module, "get_aws_session", lambda: server)
    monkeypatch.setattr(accounts_module, "get_assumed_session", fake_assume)

    assert accounts_module.Aws_Account_Service.services_aws_account_builder_server_session() is server
    assert accounts_module.Aws_Account_Service.services_aws_account_builder_job_session(server, "arn:aws:iam::1:role/J") is job
    assert calls == [("arn:aws:iam::1:role/J", None, server)]


# 배포 중 위임 역할 전환이 거부되면(스택 삭제 등) 블록을 invalid 로 바꾸고 오류는 그대로 올린다 (연결 회수 시험, 2026-12-21)
@pytest.mark.asyncio
async def test_build_session_marks_invalid_when_assume_denied(client, monkeypatch):
    from botocore.exceptions import ClientError
    from shared.database import AsyncSessionLocal

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: object())
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]
    assert (await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"})).json()["status"] == "verified"

    def denied(role_arn, external_id):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "not authorized to perform sts:AssumeRole"}}, "AssumeRole")

    monkeypatch.setattr(accounts_module, "get_assumed_session", denied)

    with pytest.raises(ClientError):
        async with AsyncSessionLocal() as db:
            await accounts_module.Aws_Account_Service.services_aws_account_build_session(db, a_id)

    row=[a for a in (await client.get("/api/accounts/aws")).json() if a["a_id"] == a_id][0]
    assert row["status"] == "invalid" and "TrustedAwsAccountId" in row["last_error"]


# 일시 오류(스로틀 등)는 블록 상태를 바꾸지 않는다
@pytest.mark.asyncio
async def test_build_session_keeps_verified_on_transient_error(client, monkeypatch):
    from botocore.exceptions import ClientError
    from shared.database import AsyncSessionLocal

    monkeypatch.setattr(accounts_module, "get_account_id", lambda session: "222222222222")
    monkeypatch.setattr(accounts_module, "get_assumed_session", lambda role_arn, external_id: object())
    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]
    await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": "arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"})

    def throttled(role_arn, external_id):
        raise ClientError({"Error": {"Code": "Throttling", "Message": "slow down"}}, "AssumeRole")

    monkeypatch.setattr(accounts_module, "get_assumed_session", throttled)

    with pytest.raises(ClientError):
        async with AsyncSessionLocal() as db:
            await accounts_module.Aws_Account_Service.services_aws_account_build_session(db, a_id)

    row=[a for a in (await client.get("/api/accounts/aws")).json() if a["a_id"] == a_id][0]
    assert row["status"] == "verified"
