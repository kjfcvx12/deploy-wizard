import time
import secrets as py_secrets
from urllib.parse import urlparse, parse_qs

import jwt as pyjwt
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, text

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.accounts import services as accounts_module

from auth_helpers import make_user, auth_header


# 로그인 계획 Task 6 - 계정 연결 소유권(남의 것은 404, 외부 호출 0번)·서명된 설치 state·연결 정보 암호화

ROLE_ARN="arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"

# GitHub 사용자 인증 시험 값 - 실제 값이 아니다
CLIENT_ID="Iv1.testclientid"
CLIENT_SECRET="secret-value-abcdef0123456789"
USER_TOKEN="ghu_"+"t"*36
USER_CODE="code-value-0123456789abcd"
AUTHORIZE_URL="https://github.com/login/oauth/authorize"


class Fake_Response:
    def __init__(self, json_data):
        self._json=json_data
        self.status_code=200

    def raise_for_status(self):
        return None

    def json(self):
        return self._json


# GitHub API 가짜 - 불릴 때마다 적는다
class Fake_Async_Client:
    def __init__(self, calls, data):
        self.calls=calls
        self.data=data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, headers=None, params=None):
        self.calls.append(("github", url))
        return Fake_Response(self.data)

    async def post(self, url, headers=None, json=None):
        self.calls.append(("github", url))
        return Fake_Response(self.data)


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.setattr(settings, "github_app_slug", "deploy-wizard-test")
    # GitHub 사용자 인증 설정 - 실제 .env 값이 새지 않게 시험 값으로 고정 (켬 모드 설치 연결이 이 설정을 요구한다)
    monkeypatch.setattr(settings, "github_app_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "github_app_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", None)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    # AWS·GitHub 는 가짜 - 불린 것만 적는다
    calls=[]
    data={"account": {"login": "octo-login", "type": "User"}, "repository_selection": "all",
          "token": "ghs_fake", "total_count": 0, "repositories": []}

    def fake_account_id(session):
        calls.append(("aws", "get_account_id"))
        return "222222222222"

    def fake_assume(role_arn, external_id):
        calls.append(("aws", "assume"))
        return object()

    def fake_dev_session():
        calls.append(("aws", "dev_session"))
        return object()

    monkeypatch.setattr(accounts_module, "get_account_id", fake_account_id)
    monkeypatch.setattr(accounts_module, "get_assumed_session", fake_assume)
    monkeypatch.setattr(accounts_module, "get_aws_session", fake_dev_session)
    monkeypatch.setattr(accounts_module.Github_Service, "services_github_app_jwt", staticmethod(lambda: "fake-jwt"))
    monkeypatch.setattr(accounts_module.httpx, "AsyncClient", lambda *a, **kw: Fake_Async_Client(calls, data))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.calls=calls
        yield c


# 사용자 A·B 를 만들고 켬 모드로 바꾼다 - 반환: (A, B)
async def users_on(monkeypatch) -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        a=await make_user(db, "a@example.com")
        b=await make_user(db, "b@example.com")

    monkeypatch.setattr(settings, "auth_enabled", True)
    return a, b


# 사용자의 AWS 계정(역할 등록 끝남)·GitHub 설치·둘을 이은 블록을 바로 만든다 - 반환: (a_id, g_id, c_id)
async def accounts_make(u_id:int|None, installation_id:int=111, label:str="mine") -> tuple[int, int, int]:
    from features.accounts.models import Aws_Account, Github_Installation, Connection
    from shared.secrets import encrypt_secret

    async with AsyncSessionLocal() as db:
        account=Aws_Account(label=label, external_id_encrypted=encrypt_secret("ext"), u_id=u_id, role_arn=ROLE_ARN,
                            aws_account_id="222222222222", status="verified")
        installation=Github_Installation(installation_id=installation_id, account_login="login-" + label, u_id=u_id)
        db.add_all([account, installation])
        await db.flush()
        connection=Connection(label=label, aws_account_id=account.a_id, github_installation_id=installation.g_id, u_id=u_id)
        db.add(connection)
        await db.commit()
        return account.a_id, installation.g_id, connection.c_id


# 흐름을 시작한 브라우저가 가진 nonce 쿠키 값들 - nh(해시) -> 쿠키 값. 콜백 도우미가 state 의 nh 로 그 흐름의 쿠키를 찾아 보낸다 (한 클라이언트에서 흐름을 여러 개 섞어도 서로 쿠키를 덮어쓰지 않게)
NONCE_COOKIES:dict[str, str]={}
NONCE_COOKIE="dw_gh_nonce"
AUTO=object()


# 쿠키만 따로 만든다 - 반환: (쿠키 값, state 에 실을 nh). 해시는 서버 함수 그대로
def nonce_make() -> tuple[str, str]:
    nonce=py_secrets.token_urlsafe(32)
    nh=accounts_module.Github_Service.services_github_nonce_hash(nonce)
    NONCE_COOKIES[nh]=nonce
    return nonce, nh


# state(gh_state·gh_claim)가 묶인 흐름의 쿠키 값 - 서명 확인 없이 nh 만 읽는다. 모르면 None
def nonce_of(token:str|None) -> str|None:
    try:
        nh=pyjwt.decode(token, options={"verify_signature": False}).get("nh")
    except Exception:
        return None

    return NONCE_COOKIES.get(nh)


# 콜백 요청에 실을 머리 - AUTO 는 state 가 묶인 흐름의 쿠키, None 은 쿠키 없음(클라이언트 쿠키 통도 비운다), 문자열은 그 값 그대로
def cookie_headers(client, token:str|None, cookie) -> dict:
    if cookie is AUTO:
        cookie=nonce_of(token)

    if cookie is None:
        client.cookies.clear()
        return {}

    # 바이트로 보낸다 - 문자열 머리는 ASCII 만 받아서 ASCII 가 아닌 쿠키 값(공격 시험)을 못 보낸다
    return {"Cookie": f"{NONCE_COOKIE}={cookie}".encode("utf-8")}


# 설치 주소(/start)를 열어 흐름을 시작한다 - 반환: (state, 쿠키 값). 응답이 구운 쿠키는 클라이언트 쿠키 통에도 남는다 (진짜 브라우저처럼)
async def install_start(client, headers=None, c_id:int|None=None) -> tuple[str, str]:
    params={"c_id": c_id} if c_id is not None else {}
    response=await client.get("/api/accounts/github/install-url", params=params, headers=headers or {})
    assert response.status_code == 200, response.text
    url=response.json()["url"]
    assert url.startswith("/api/accounts/github/start?t="), url

    started=await client.get(url, follow_redirects=False)
    assert started.status_code == 302, started.text
    assert started.headers["location"].startswith("https://github.com/apps/deploy-wizard-test/installations/new?state=")

    state=parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    nonce=started.cookies.get(NONCE_COOKIE)
    assert nonce
    NONCE_COOKIES[pyjwt.decode(state, options={"verify_signature": False})["nh"]]=nonce
    return state, nonce


# 설치 주소에서 state 를 꺼낸다 (/start 까지 열어서)
async def install_state(client, headers=None, c_id:int|None=None) -> str:
    return (await install_start(client, headers, c_id))[0]


# GitHub 사용자 인증 가짜 - 교환·목록·폐기를 적는다 (실제 GitHub 는 부르지 않는다). authorize 주소 만들기는 진짜 함수(네트워크 없음)
class Fake_Github_Oauth:
    def __init__(self, accessible:set[int]):
        self.accessible=accessible
        self.exchange_codes=[]
        self.list_tokens=[]
        self.revoked=[]
        self.exchange_error=None
        self.list_error=None

    @property
    def calls(self) -> int:
        return len(self.exchange_codes) + len(self.list_tokens) + len(self.revoked)


def fake_github_oauth(monkeypatch, accessible:set[int]|None=None) -> Fake_Github_Oauth:
    from features.accounts.github_oauth import Github_Oauth, Github_Oauth_Error

    fake=Fake_Github_Oauth(accessible if accessible is not None else set())

    async def exchange(code, transport=None):
        fake.exchange_codes.append(code)
        if fake.exchange_error:
            raise Github_Oauth_Error(fake.exchange_error)
        return USER_TOKEN

    async def listing(token, transport=None):
        fake.list_tokens.append(token)
        if fake.list_error:
            raise Github_Oauth_Error(fake.list_error)
        return set(fake.accessible)

    async def revoke(token, transport=None):
        fake.revoked.append(token)

    monkeypatch.setattr(Github_Oauth, "github_oauth_exchange_code", staticmethod(exchange))
    monkeypatch.setattr(Github_Oauth, "github_oauth_installation_ids", staticmethod(listing))
    monkeypatch.setattr(Github_Oauth, "github_oauth_revoke", staticmethod(revoke))
    return fake


# Setup URL 레그 (켬 모드) - 돌아온 주소를 그대로 돌려준다. cookie: AUTO(그 state 의 흐름이 받은 쿠키)·None(없음)·문자열
async def setup_leg(client, state, installation_id:int|None=555, cookie=AUTO, **extra) -> str:
    return (await setup_raw(client, state, installation_id, cookie, **extra)).headers["location"]


# Setup URL 레그 - 응답 전체 (쿠키 지움 확인용)
async def setup_raw(client, state, installation_id:int|None=555, cookie=AUTO, **extra):
    params={}
    if installation_id is not None:
        params["installation_id"]=installation_id
    if state is not None:
        params["state"]=state
    params.update(extra)

    response=await client.get("/api/accounts/github/callback", params=params, headers=cookie_headers(client, state, cookie), follow_redirects=False)
    assert response.status_code in (302, 307)
    return response


# GitHub authorize 주소에서 우리가 실은 gh_claim state 를 꺼낸다
def claim_state_of(location:str) -> str:
    assert location.startswith(AUTHORIZE_URL + "?"), location
    query=parse_qs(urlparse(location).query)
    assert query["client_id"] == [CLIENT_ID]
    return query["state"][0]


# OAuth Callback 레그 - 돌아온 주소를 그대로 돌려준다
async def oauth_leg(client, state, code:str|None=USER_CODE, cookie=AUTO, **extra) -> str:
    return (await oauth_raw(client, state, code, cookie, **extra)).headers["location"]


# OAuth Callback 레그 - 응답 전체 (쿠키 지움 확인용)
async def oauth_raw(client, state, code:str|None=USER_CODE, cookie=AUTO, **extra):
    params={}
    if code is not None:
        params["code"]=code
    if state is not None:
        params["state"]=state
    params.update(extra)

    response=await client.get("/api/accounts/github/oauth-callback", params=params, headers=cookie_headers(client, state, cookie), follow_redirects=False)
    assert response.status_code in (302, 307)
    return response


# 두 왕복을 한 번에 - Setup 레그가 GitHub authorize 로 보내면 그 state 로 OAuth 레그를 부른다. 반환: (Setup 레그 주소, OAuth 레그 주소)
async def two_legs(client, state, installation_id:int=555, code:str=USER_CODE) -> tuple[str, str]:
    first=await setup_leg(client, state, installation_id)
    return first, await oauth_leg(client, claim_state_of(first), code)


ROUTES_404=[
    ("GET", "/api/accounts/aws/{a_id}", None),
    ("PATCH", "/api/accounts/aws/{a_id}/role-arn", {"role_arn": ROLE_ARN}),
    ("POST", "/api/accounts/aws/{a_id}/reverify", None),
    ("GET", "/api/accounts/aws/{a_id}/template-status", None),
    ("DELETE", "/api/accounts/aws/{a_id}/template-files", None),
    ("DELETE", "/api/accounts/aws/{a_id}", None),
    ("PATCH", "/api/accounts/connections/{c_id}", {"github_installation_id": None}),
    ("DELETE", "/api/accounts/connections/{c_id}", None),
    ("POST", "/api/accounts/connections/{c_id}/aws", None),
    ("GET", "/api/accounts/github/install-url?c_id={c_id}", None),
    ("GET", "/api/accounts/github/{g_id}/check", None),
    ("GET", "/api/accounts/github/{g_id}/repositories", None),
    ("DELETE", "/api/accounts/github/{g_id}", None),
]


# a_id·c_id·g_id 를 받는 모든 계정 라우트 - B 의 토큰으로 A 의 id 는 404, AWS·GitHub 가짜는 한 번도 불리지 않고 A 의 것은 그대로
@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", ROUTES_404)
async def test_accounts_routes_404_for_other(client, monkeypatch, method, path, body):
    from features.accounts.models import Aws_Account, Github_Installation, Connection

    a, b=await users_on(monkeypatch)
    a_id, g_id, c_id=await accounts_make(a)

    url=path.format(a_id=a_id, g_id=g_id, c_id=c_id)
    response=await client.request(method, url, json=body, headers=auth_header(b))

    assert response.status_code == 404, response.text
    assert client.calls == []

    async with AsyncSessionLocal() as db:
        account=await db.get(Aws_Account, a_id)
        connection=await db.get(Connection, c_id)
        assert account is not None and account.role_arn == ROLE_ARN and account.status == "verified"
        assert await db.get(Github_Installation, g_id) is not None
        assert connection is not None and connection.aws_account_id == a_id and connection.github_installation_id == g_id

    # A 는 같은 읽기 경로가 404 가 아니다
    if method == "GET" and "/check" not in url and "/repositories" not in url and "template-status" not in url:
        assert (await client.get(url, headers=auth_header(a))).status_code == 200


# 내 블록에 남의 AWS 계정·GitHub 설치를 잇기 - 404, 블록은 그대로
@pytest.mark.asyncio
async def test_accounts_link_others_404(client, monkeypatch):
    from features.accounts.models import Connection

    a, b=await users_on(monkeypatch)
    a_id, g_id, _=await accounts_make(a, 111, "a")
    _, _, c_b=await accounts_make(b, 222, "b")

    for body in ({"aws_account_id": a_id}, {"github_installation_id": g_id}):
        response=await client.patch(f"/api/accounts/connections/{c_b}", json=body, headers=auth_header(b))
        assert response.status_code == 404, response.text

    async with AsyncSessionLocal() as db:
        connection=await db.get(Connection, c_b)
        assert connection.aws_account_id != a_id and connection.github_installation_id != g_id

    assert client.calls == []


# 세 목록 모두 내 것만, 새로 만든 것의 주인은 만든 사용자
@pytest.mark.asyncio
async def test_accounts_lists_only_mine(client, monkeypatch):
    from features.accounts.models import Aws_Account, Connection

    a, b=await users_on(monkeypatch)
    a_id, g_id, c_id=await accounts_make(a, 111, "a")
    b_id, h_id, d_id=await accounts_make(b, 222, "b")

    for user, mine in ((a, (a_id, g_id, c_id)), (b, (b_id, h_id, d_id))):
        assert [x["a_id"] for x in (await client.get("/api/accounts/aws", headers=auth_header(user))).json()] == [mine[0]]
        assert [x["g_id"] for x in (await client.get("/api/accounts/github", headers=auth_header(user))).json()] == [mine[1]]
        blocks=(await client.get("/api/accounts/connections", headers=auth_header(user))).json()
        assert [(x["c_id"], x["aws"]["a_id"], x["github"]["g_id"]) for x in blocks] == [(mine[2], mine[0], mine[1])]

    created=await client.post("/api/accounts/connections", json={"label": "새 블록"}, headers=auth_header(a))
    assert created.status_code == 201
    setup=await client.post(f"/api/accounts/connections/{created.json()['c_id']}/aws", headers=auth_header(a))
    assert setup.status_code == 201
    direct=await client.post("/api/accounts/aws", json={"label": "따로"}, headers=auth_header(a))
    assert direct.status_code == 201

    async with AsyncSessionLocal() as db:
        assert (await db.get(Connection, created.json()["c_id"])).u_id == a
        assert (await db.get(Aws_Account, setup.json()["a_id"])).u_id == a
        assert (await db.get(Aws_Account, direct.json()["a_id"])).u_id == a

    assert len((await client.get("/api/accounts/connections", headers=auth_header(b))).json()) == 1
    assert len((await client.get("/api/accounts/aws", headers=auth_header(b))).json()) == 1


# 블록 도입 전 계정 채우기도 내 것만 - B 의 블록 없는 계정이 A 의 목록에 블록으로 생기지 않는다
@pytest.mark.asyncio
async def test_accounts_backfill_only_mine(client, monkeypatch):
    from features.accounts.models import Aws_Account, Connection

    a, b=await users_on(monkeypatch)

    async with AsyncSessionLocal() as db:
        db.add(Aws_Account(label="b 의 옛 계정", external_id_encrypted="x", u_id=b))
        await db.commit()

    assert (await client.get("/api/accounts/connections", headers=auth_header(a))).json() == []

    blocks=(await client.get("/api/accounts/connections", headers=auth_header(b))).json()
    assert [x["label"] for x in blocks] == ["b 의 옛 계정"]

    async with AsyncSessionLocal() as db:
        assert [c.u_id for c in (await db.execute(select(Connection))).scalars().all()] == [b]


# 설치 콜백 - A 의 설치 주소에서 꺼낸 state 만 통한다. 위조·만료·옛 숫자 형식·다른 종류의 토큰은 설치를 저장하지 않고 github_error
@pytest.mark.asyncio
async def test_github_callback_signed_state(client, monkeypatch):
    from features.accounts.models import Github_Installation, Connection

    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    created=await client.post("/api/accounts/connections", json={"label": "a 블록"}, headers=auth_header(a))
    c_id=created.json()["c_id"]

    state=await install_state(client, auth_header(a), c_id)
    assert not state.isdigit()

    # 위조·만료 state 에도 nonce 해시와 맞는 쿠키를 보낸다 - 막히는 이유가 쿠키가 아니라 서명·만료임을 보이려고
    _, nh=nonce_make()
    now=int(time.time())
    forged=pyjwt.encode({"typ": "gh_state", "u": b, "c": None, "nh": nh, "iat": now, "exp": now + 900}, "wrong-key", algorithm="HS256")
    expired=pyjwt.encode({"typ": "gh_state", "u": a, "c": c_id, "nh": nh, "iat": now - 2000, "exp": now - 1000}, settings.auth_jwt_key, algorithm="HS256")
    wrong_typ=auth_header(a)["Authorization"].split(" ", 1)[1]

    for bad in (forged, expired, "5", str(c_id), wrong_typ, "garbage", None):
        params={"installation_id": 556}
        if bad is not None:
            params["state"]=bad
        response=await client.get("/api/accounts/github/callback", params=params, headers=cookie_headers(client, bad, AUTO), follow_redirects=False)
        assert response.status_code in (302, 307)
        assert response.headers["location"] == "/accounts?connected=github_error", bad

    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(Github_Installation))).scalars().all() == []
    assert client.calls == [] and fake.calls == 0

    # 진짜 state - Setup 레그는 저장하지 않고 GitHub authorize 로 보낸다 (두 왕복 중 첫 번째)
    first=await setup_leg(client, state, 555)
    claim=claim_state_of(first)
    assert state not in first
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(Github_Installation))).scalars().all() == []
    assert client.calls == [] and fake.calls == 0

    # 두 번째 왕복(OAuth 레그) - 설치의 주인은 A, A 의 블록에 이어진다. 우리 화면으로 가는 주소에 state 가 실리지 않는다
    location=await oauth_leg(client, claim)
    assert location == "/accounts?connected=github"
    assert state not in location and claim not in location
    assert fake.exchange_codes == [USER_CODE] and fake.revoked == [USER_TOKEN]

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        assert installation.installation_id == 555 and installation.u_id == a
        assert installation.account_login == "octo-login"
        assert (await db.get(Connection, c_id)).github_installation_id == installation.g_id

    assert [x["installation_id"] for x in (await client.get("/api/accounts/github", headers=auth_header(a))).json()] == [555]
    assert (await client.get("/api/accounts/github", headers=auth_header(b))).json() == []


# 이미 B 가 가진 installation_id 로 A 가 콜백 - 주인이 바뀌지 않고 github_taken, GitHub 조회도 하지 않는다
@pytest.mark.asyncio
async def test_github_callback_taken_by_other(client, monkeypatch):
    from features.accounts.models import Github_Installation

    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {777})
    _, g_b, _=await accounts_make(b, 777, "b")

    # Setup 레그에서 이미 막힌다 (authorize 로 보내지 않는다)
    state=await install_state(client, auth_header(a))
    location=await setup_leg(client, state, 777)
    assert location == "/accounts?connected=github_taken"

    async with AsyncSessionLocal() as db:
        installation=await db.get(Github_Installation, g_b)
        assert installation.u_id == b and installation.account_login == "login-b"

    assert client.calls == [] and fake.calls == 0


# 끔 모드 - 같은 서명 형식(u=None)으로 지금처럼 이어지고, state 없는 콜백(GitHub 쪽에서 바로 온 것)도 받는다
@pytest.mark.asyncio
async def test_github_callback_off_mode(client):
    from features.accounts.models import Github_Installation, Connection

    c_id=(await client.post("/api/accounts/connections", json={"label": "블록"})).json()["c_id"]
    state=await install_state(client, None, c_id)

    claims=pyjwt.decode(state, options={"verify_signature": False})
    assert claims["typ"] == "gh_state" and claims["u"] is None and claims["c"] == c_id
    assert claims["exp"] - claims["iat"] == 900

    response=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": state}, follow_redirects=False)
    assert response.headers["location"] == "/accounts?connected=github"

    response=await client.get("/api/accounts/github/callback", params={"installation_id": 556}, follow_redirects=False)
    assert response.headers["location"] == "/accounts?connected=github"

    # 옛 숫자 state 는 끔 모드에서도 거절
    response=await client.get("/api/accounts/github/callback", params={"installation_id": 557, "state": "5"}, follow_redirects=False)
    assert response.headers["location"] == "/accounts?connected=github_error"

    async with AsyncSessionLocal() as db:
        installations=(await db.execute(select(Github_Installation).order_by(Github_Installation.installation_id))).scalars().all()
        assert [(x.installation_id, x.u_id) for x in installations] == [(555, None), (556, None)]
        assert (await db.get(Connection, c_id)).github_installation_id == installations[0].g_id


# 끔 모드에서 AUTH_JWT_KEY 가 없으면 SECRET_KEY 에서 용도 이름으로 파생한 키로 서명한다 (새 환경변수 없이 동작)
@pytest.mark.asyncio
async def test_github_state_key_fallback(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_jwt_key", None)

    state=await install_state(client)
    with pytest.raises(pyjwt.InvalidSignatureError):
        pyjwt.decode(state, settings.secret_key, algorithms=["HS256"])

    response=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": state}, follow_redirects=False)
    assert response.headers["location"] == "/accounts?connected=github"


# 연결 정보는 DB 에 암호문으로 - raw SQL 로는 암호문, ORM·API 로는 평문
@pytest.mark.asyncio
async def test_accounts_fields_encrypted_at_rest(client):
    from features.accounts.models import Aws_Account, Github_Installation

    a_id=(await client.post("/api/accounts/aws", json={"label": "x"})).json()["a_id"]
    attached=await client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": ROLE_ARN})
    assert attached.status_code == 200, attached.text
    await client.get("/api/accounts/github/callback", params={"installation_id": 555}, follow_redirects=False)

    async with AsyncSessionLocal() as db:
        role_arn, account_id=(await db.execute(text("SELECT role_arn, aws_account_id FROM aws_accounts"))).one()
        (login,)=(await db.execute(text("SELECT account_login FROM github_installations"))).one()

        for raw, plain in ((role_arn, ROLE_ARN), (account_id, "222222222222"), (login, "octo-login")):
            assert raw.startswith("gAAAAA") and plain not in raw

        account=await db.get(Aws_Account, a_id)
        assert account.role_arn == ROLE_ARN and account.aws_account_id == "222222222222"
        assert (await db.execute(select(Github_Installation))).scalars().one().account_login == "octo-login"

    read=(await client.get(f"/api/accounts/aws/{a_id}")).json()
    assert read["role_arn"] == ROLE_ARN and read["aws_account_id"] == "222222222222"
    assert (await client.get("/api/accounts/github")).json()[0]["account_login"] == "octo-login"


# 이전 전 평문이 남은 DB - 조용히 섞어 읽지 않고 이전 스크립트를 안내하는 한국어 오류
@pytest.mark.asyncio
async def test_accounts_legacy_plaintext_clear_error(client):
    from features.accounts.models import Aws_Account
    from shared.secrets import Secret_Error

    async with AsyncSessionLocal() as db:
        await db.execute(text("INSERT INTO aws_accounts (label, role_arn, external_id_encrypted, status) VALUES ('old', :arn, 'x', 'verified')"),
                         {"arn": ROLE_ARN})
        await db.commit()

    async with AsyncSessionLocal() as db:
        with pytest.raises(Secret_Error) as exc:
            (await db.execute(select(Aws_Account))).scalars().all()

    assert "migrate_login.py" in str(exc.value)
    assert ROLE_ARN not in str(exc.value)


# 같은 새 installation_id 로 콜백 둘이 동시에 - 읽기 두 번(처음 확인·upsert 안)을 둘 다 마친 뒤 같이 저장하게 맞춘다 (진짜 경쟁)
def race_two_callbacks(monkeypatch):
    import asyncio

    barrier=asyncio.Barrier(2)
    seen={"count": 0}
    real_get=accounts_module.Github_Installation_Crud.crud_github_installation_get_by_installation_id

    async def synced_get(db, installation_id):
        found=await real_get(db, installation_id)
        seen["count"]+=1

        # 두 콜백의 앞선 읽기 두 번씩(모두 "없음")만 맞춰 세운다 - 지고 난 뒤 다시 읽을 때는 기다리지 않는다
        if seen["count"] <= 4:
            await barrier.wait()
        return found

    monkeypatch.setattr(accounts_module.Github_Installation_Crud, "crud_github_installation_get_by_installation_id", staticmethod(synced_get))


# 첫 콜백 경쟁 (같은 사용자) - 하나는 저장하고 하나는 유일 제약에 걸려도 500 이 아니라 둘 다 연결 완료로 돌아간다. 설치 줄은 하나
@pytest.mark.asyncio
async def test_github_callback_race_same_user(client, monkeypatch):
    import asyncio
    from features.accounts.models import Github_Installation

    a, _=await users_on(monkeypatch)
    fake_github_oauth(monkeypatch, {888})
    # 첫 왕복(Setup 레그)을 먼저 마치고, 저장하는 OAuth 레그 둘을 동시에 돌린다
    claim_one=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 888))
    claim_two=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 888))
    race_two_callbacks(monkeypatch)

    first, second=await asyncio.gather(
        client.get("/api/accounts/github/oauth-callback", params={"code": "c1", "state": claim_one}, headers=cookie_headers(client, claim_one, AUTO), follow_redirects=False),
        client.get("/api/accounts/github/oauth-callback", params={"code": "c2", "state": claim_two}, headers=cookie_headers(client, claim_two, AUTO), follow_redirects=False))

    assert first.status_code in (302, 307) and second.status_code in (302, 307)
    assert first.headers["location"] == "/accounts?connected=github" and second.headers["location"] == "/accounts?connected=github"

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        assert installation.installation_id == 888 and installation.u_id == a


# 첫 콜백 경쟁 (다른 사용자) - 먼저 저장한 쪽이 주인, 진 쪽은 500 이 아니라 github_taken. 주인은 바뀌지 않는다
@pytest.mark.asyncio
async def test_github_callback_race_different_users(client, monkeypatch):
    import asyncio
    from features.accounts.models import Github_Installation

    a, b=await users_on(monkeypatch)
    fake_github_oauth(monkeypatch, {889})
    claim_a=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 889))
    claim_b=claim_state_of(await setup_leg(client, await install_state(client, auth_header(b)), 889))
    race_two_callbacks(monkeypatch)

    first, second=await asyncio.gather(
        client.get("/api/accounts/github/oauth-callback", params={"code": "c1", "state": claim_a}, headers=cookie_headers(client, claim_a, AUTO), follow_redirects=False),
        client.get("/api/accounts/github/oauth-callback", params={"code": "c2", "state": claim_b}, headers=cookie_headers(client, claim_b, AUTO), follow_redirects=False))

    locations=sorted([first.headers["location"], second.headers["location"]])
    assert locations == ["/accounts?connected=github", "/accounts?connected=github_taken"]

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        winner=a if first.headers["location"] == "/accounts?connected=github" else b
        assert installation.u_id == winner


# 경쟁에서 진 쪽은 이긴 쪽의 행을 건드리지 않는다 (최종 수정 m1) - "남의 것인가" 확인 뒤 upsert 사이에 이긴 쪽이 저장하면, 진 쪽의 upsert 가 이긴 쪽 행의 계정 정보·상태·확인 시각을 덮어쓰지 않고 github_taken
@pytest.mark.asyncio
async def test_github_callback_race_loser_leaves_winner_row_untouched(client, monkeypatch):
    from datetime import datetime
    from features.accounts.models import Github_Installation

    a, b=await users_on(monkeypatch)
    fake_github_oauth(monkeypatch, {890})
    claim_b=claim_state_of(await setup_leg(client, await install_state(client, auth_header(b)), 890))
    verified_at=datetime(2026, 11, 1, 9, 0, 0)

    # B 의 확인(없음)이 끝난 뒤 A 가 먼저 저장을 마친 상황 - 앱 설치 조회 시점에 A 의 행을 커밋해 둔다
    async def fetch_after_winner_saved(installation_id):
        async with AsyncSessionLocal() as other:
            other.add(Github_Installation(installation_id=installation_id, account_login="winner-login", account_type="User",
                                          repository_selection="selected", status="active", u_id=a, claim_verified_at=verified_at))
            await other.commit()
        return {"account": {"login": "loser-login", "type": "Organization"}, "repository_selection": "all"}

    monkeypatch.setattr(accounts_module.Github_Service, "services_github_installation_fetch", staticmethod(fetch_after_winner_saved))

    response=await client.get("/api/accounts/github/oauth-callback", params={"code": "c1", "state": claim_b}, follow_redirects=False)
    assert response.headers["location"] == "/accounts?connected=github_taken"

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        assert installation.u_id == a and installation.account_login == "winner-login" and installation.account_type == "User"
        assert installation.repository_selection == "selected" and installation.claim_verified_at == verified_at


# 켬 모드에서 GitHub 가 설치를 바꾸고 돌려보낸 요청(setup_action=update, state 없음) - 오류가 아니라 /accounts 로 조용히 돌려보내고 아무것도 저장하지 않는다
@pytest.mark.asyncio
async def test_github_callback_update_without_state_is_neutral(client, monkeypatch):
    from features.accounts.models import Github_Installation

    await users_on(monkeypatch)

    response=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "setup_action": "update"}, follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/accounts"

    # 그 밖에 state 없는 콜백(install 등)은 여전히 오류
    for params in ({"installation_id": 555}, {"installation_id": 555, "setup_action": "install"}):
        response=await client.get("/api/accounts/github/callback", params=params, follow_redirects=False)
        assert response.headers["location"] == "/accounts?connected=github_error"

    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(Github_Installation))).scalars().all() == []
    assert client.calls == []


# 보안 관문 계획 Task 3 - 켬 모드 설치 연결은 두 왕복이다. Setup URL 레그는 저장하지 않고 GitHub authorize 로 보내며, OAuth Callback 레그가 접근을 확인한 뒤에만 저장한다

# GitHub 사용자 인증 쪽 상태를 한 번에 센다 - 설치 행 수
async def installations_count() -> int:
    from features.accounts.models import Github_Installation

    async with AsyncSessionLocal() as db:
        return len((await db.execute(select(Github_Installation))).scalars().all())


# Setup 레그 - 저장 없이 authorize 로 보내고, state 는 (사용자, 블록, installation_id)에 묶인다. GitHub 는 한 번도 부르지 않는다
@pytest.mark.asyncio
async def test_github_callback_setup_redirects_to_authorize(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    c_id=(await client.post("/api/accounts/connections", json={"label": "a 블록"}, headers=auth_header(a))).json()["c_id"]

    state=await install_state(client, auth_header(a), c_id)
    location=await setup_leg(client, state, 555)

    claim=claim_state_of(location)
    query=parse_qs(urlparse(location).query)
    assert sorted(query) == ["client_id", "state"]
    assert CLIENT_SECRET not in location and USER_CODE not in location
    assert accounts_module.Github_Service.services_github_claim_state_decode(claim) == (a, c_id, 555, pyjwt.decode(state, options={"verify_signature": False})["nh"])
    assert pyjwt.decode(claim, options={"verify_signature": False})["typ"] == "gh_claim"

    assert await installations_count() == 0
    assert fake.calls == 0 and client.calls == []


# Setup 레그의 막는 경우 - 모두 저장 0, 교환·목록·앱 설치 조회 0번
@pytest.mark.asyncio
async def test_github_callback_setup_guards(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    state=await install_state(client, auth_header(a))
    _, nh=nonce_make()
    now=int(time.time())
    claim_typ=pyjwt.encode({"typ": "gh_claim", "u": a, "c": None, "i": 555, "nh": nh, "iat": now, "exp": now + 900}, settings.auth_jwt_key, algorithm="HS256")
    no_user=pyjwt.encode({"typ": "gh_state", "u": None, "c": None, "nh": nh, "iat": now, "exp": now + 900}, settings.auth_jwt_key, algorithm="HS256")
    error="/accounts?connected=github_error"

    assert await setup_leg(client, "garbage", 555) == error
    assert await setup_leg(client, claim_typ, 555) == error
    assert await setup_leg(client, no_user, 555) == error
    assert await setup_leg(client, None, 555, setup_action="update") == "/accounts"
    assert await setup_leg(client, None, 555) == error
    assert await setup_leg(client, None, 555, setup_action="install") == error
    assert await setup_leg(client, state, 555, setup_action="request") == "/accounts?connected=github_requested"
    assert await setup_leg(client, state, None) == error

    monkeypatch.setattr(settings, "github_app_client_secret", None)
    assert await setup_leg(client, state, 555) == "/accounts?connected=github_unverified"

    assert await installations_count() == 0
    assert fake.calls == 0 and client.calls == []


# 이미 남이 가진 installation_id 는 authorize 로 보내기 전에 github_taken
@pytest.mark.asyncio
async def test_github_callback_setup_taken_before_authorize(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {777})
    await accounts_make(b, 777, "b")
    await accounts_make(None, 778, "old")

    state=await install_state(client, auth_header(a))
    assert await setup_leg(client, state, 777) == "/accounts?connected=github_taken"
    # 주인 없는 옛 설치도 남의 것으로 본다
    assert await setup_leg(client, state, 778) == "/accounts?connected=github_taken"
    assert fake.calls == 0 and client.calls == []


# OAuth 레그 - 목록에 있으면 저장: 주인 A, 확인 시각, 블록에 이어짐, 교환 1번(받은 code)·폐기 1번
@pytest.mark.asyncio
async def test_github_oauth_callback_verified_saves(client, monkeypatch):
    from features.accounts.models import Github_Installation, Connection

    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555, 556})
    c_id=(await client.post("/api/accounts/connections", json={"label": "a 블록"}, headers=auth_header(a))).json()["c_id"]

    first, second=await two_legs(client, await install_state(client, auth_header(a), c_id), 555, code="c1")
    assert first.startswith(AUTHORIZE_URL) and second == "/accounts?connected=github"

    assert fake.exchange_codes == ["c1"] and fake.list_tokens == [USER_TOKEN] and fake.revoked == [USER_TOKEN]
    assert client.calls == [("github", "https://api.github.com/app/installations/555")]

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        assert installation.installation_id == 555 and installation.u_id == a
        assert installation.claim_verified_at is not None
        assert (await db.get(Connection, c_id)).github_installation_id == installation.g_id

    assert [x["installation_id"] for x in (await client.get("/api/accounts/github", headers=auth_header(a))).json()] == [555]
    assert (await client.get("/api/accounts/github", headers=auth_header(b))).json() == []


# state 의 i 가 사용자 접근 목록에 없으면 저장 없음·앱 설치 조회 0번·토큰은 폐기
@pytest.mark.asyncio
async def test_github_oauth_callback_rejects_foreign_installation(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {999})

    first, second=await two_legs(client, await install_state(client, auth_header(a)), 555)
    assert second == "/accounts?connected=github_unverified"

    assert await installations_count() == 0
    assert client.calls == []
    assert fake.exchange_codes == [USER_CODE] and fake.revoked == [USER_TOKEN]


# gh_claim state 의 묶음 - 변조·만료·i 없음·다른 키·다른 종류는 github_error, 교환·목록 0번. 쿼리의 installation_id 는 무시한다
@pytest.mark.asyncio
async def test_github_oauth_callback_state_binding(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555, 666})
    now=int(time.time())
    key=settings.auth_jwt_key
    _, nh=nonce_make()

    # 모든 변형에 nonce 해시와 맞는 쿠키가 따라간다 - 막히는 이유가 쿠키가 아니라 state 의 서명·값임을 보이려고
    def claim(typ="gh_claim", u=a, c=None, key=key, exp=now + 900, **extra):
        claims={"typ": typ, "u": u, "c": c, "nh": nh, "iat": now, "exp": exp, **extra}
        return pyjwt.encode(claims, key, algorithm="HS256")

    good=claim(i=555)
    tampered=good[:-4] + ("AAAA" if not good.endswith("AAAA") else "BBBB")
    access=auth_header(a)["Authorization"].split(" ", 1)[1]
    bad_states=[tampered, claim(i=555, exp=now - 10), claim(), claim(i="555"), claim(i=True), claim(i=555, u=None), claim(i=555, u="1"),
                claim(i=555, key="wrong-key"), claim(typ="gh_state", i=555), access, await install_state(client, auth_header(a)), "garbage", None, ""]

    for bad in bad_states:
        assert await oauth_leg(client, bad) == "/accounts?connected=github_error", bad

    assert fake.calls == 0 and await installations_count() == 0 and client.calls == []

    # 서로 대신 쓰지 못한다
    service=accounts_module.Github_Service
    assert service.services_github_state_decode(good) is None
    assert service.services_github_claim_state_decode(await install_state(client, auth_header(a))) is None
    assert service.services_github_claim_state_decode(good) == (a, None, 555, nh)

    # 쿼리에 installation_id 를 붙여도 무시된다 - 저장되는 id 는 state 의 i
    location=await oauth_leg(client, good, installation_id=666)
    assert location == "/accounts?connected=github"
    assert client.calls == [("github", "https://api.github.com/app/installations/555")]

    from features.accounts.models import Github_Installation
    async with AsyncSessionLocal() as db:
        assert [x.installation_id for x in (await db.execute(select(Github_Installation))).scalars().all()] == [555]

    # 같은 state 는 새 code 가 있어야 다시 쓰인다 (code 없이는 안 됨), 같은 사용자의 같은 행을 다시 확인할 뿐
    assert await oauth_leg(client, good, code=None) == "/accounts?connected=github_unverified"
    assert await oauth_leg(client, good, code="c2") == "/accounts?connected=github"
    assert await installations_count() == 1


# code 없음·교환 실패·목록 실패·설정 없음 - 모두 github_unverified, 저장 없음. 토큰을 받았다면 폐기, 못 받았으면 폐기 0번
@pytest.mark.asyncio
async def test_github_oauth_callback_code_and_failures(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    claim=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 555))
    unverified="/accounts?connected=github_unverified"

    # code 없음 (사용자가 승인을 거절한 경우 포함)
    assert await oauth_leg(client, claim, code=None) == unverified
    assert await oauth_leg(client, claim, code="") == unverified
    assert await oauth_leg(client, claim, code=None, error="access_denied") == unverified
    assert fake.calls == 0

    # 교환 실패 - 폐기할 토큰이 없다
    for reason in ("exchange_failed", "not_configured"):
        fake.exchange_error=reason
        assert await oauth_leg(client, claim) == unverified
    assert len(fake.exchange_codes) == 2 and fake.list_tokens == [] and fake.revoked == []
    fake.exchange_error=None

    # 교환은 됐는데 목록이 실패 - 토큰은 폐기
    fake.list_error="list_failed"
    assert await oauth_leg(client, claim) == unverified
    assert fake.revoked == [USER_TOKEN]
    fake.list_error=None

    # 설정 없음 - GitHub 를 부르지 않는다
    before=fake.calls
    monkeypatch.setattr(settings, "github_app_client_secret", None)
    assert await oauth_leg(client, claim) == unverified
    assert fake.calls == before

    assert await installations_count() == 0 and client.calls == []


# 남이 가진 i 는 GitHub 를 부르기 전에 github_taken
@pytest.mark.asyncio
async def test_github_oauth_callback_taken_before_github_call(client, monkeypatch):
    from features.accounts.models import Github_Installation

    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {777})
    claim=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 777))

    # Setup 레그 뒤에 남이 먼저 저장한 경우를 만든다
    _, g_b, _=await accounts_make(b, 777, "b")
    assert await oauth_leg(client, claim) == "/accounts?connected=github_taken"
    assert fake.calls == 0 and client.calls == []

    async with AsyncSessionLocal() as db:
        installation=await db.get(Github_Installation, g_b)
        assert installation.u_id == b and installation.claim_verified_at is None


# 두 레그가 우리 화면으로 돌려보내는 주소에는 code·토큰·state 가 없다 (authorize 로 가는 주소의 state 만 예외). DB·로그에도 없다
@pytest.mark.asyncio
async def test_github_callback_never_leaks_code_or_token(client, monkeypatch, caplog):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    caplog.set_level("DEBUG")
    secrets=(USER_TOKEN, USER_CODE, CLIENT_SECRET)

    gh_state=await install_state(client, auth_header(a))
    first=await setup_leg(client, gh_state, 555)
    claim=claim_state_of(first)
    assert all(value not in first for value in secrets) and gh_state not in first

    screens=[]
    screens.append(await oauth_leg(client, claim))
    # 실패한 경우들 - 거절·교환 실패·목록에 없음·변조
    screens.append(await oauth_leg(client, claim, code=None))
    fake.exchange_error="exchange_failed"
    screens.append(await oauth_leg(client, claim, code=USER_CODE + "-2"))
    fake.exchange_error=None
    fake.accessible={999}
    screens.append(await oauth_leg(client, claim, code=USER_CODE + "-3"))
    screens.append(await oauth_leg(client, claim + "x", code=USER_CODE + "-4"))
    screens.append(await setup_leg(client, "garbage", 555))
    screens.append(await setup_leg(client, gh_state, 555, setup_action="request"))

    for location in screens:
        assert location.startswith("/accounts"), location
        assert "?" not in location or location.count("=") == 1, location
        for value in (*secrets, claim, gh_state, "code", "token", "state"):
            assert value not in location, (value, location)

    async with AsyncSessionLocal() as db:
        raw=str((await db.execute(text("SELECT * FROM github_installations"))).all()) + str((await db.execute(text("SELECT * FROM deploy_logs"))).all())
    for value in secrets:
        assert value not in raw

    # 시험용 클라이언트(httpx)가 자기 요청 주소를 적는 줄은 서버 쪽 로그가 아니다 - 서버·앱 로그만 본다
    server_log=chr(10).join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    for value in secrets:
        assert value not in server_log


# 끔 모드는 지금 그대로 - Setup 레그가 authorize 로 보내지 않고 바로 저장(확인 시각 없음), code 는 무시, 새 OAuth 콜백은 아무것도 하지 않는다
@pytest.mark.asyncio
async def test_github_callback_off_mode_unchanged(client, monkeypatch):
    from features.accounts.models import Github_Installation

    fake=fake_github_oauth(monkeypatch, {555})
    c_id=(await client.post("/api/accounts/connections", json={"label": "블록"})).json()["c_id"]
    state=await install_state(client, None, c_id)

    assert await setup_leg(client, state, 555, code=USER_CODE) == "/accounts?connected=github"
    assert await setup_leg(client, None, 556, code=USER_CODE) == "/accounts?connected=github"
    assert await setup_leg(client, None, None) == "/accounts?connected=github_error"
    assert fake.calls == 0

    async with AsyncSessionLocal() as db:
        installations=(await db.execute(select(Github_Installation).order_by(Github_Installation.installation_id))).scalars().all()
        assert [(x.installation_id, x.u_id, x.claim_verified_at) for x in installations] == [(555, None, None), (556, None, None)]

    claim=pyjwt.encode({"typ": "gh_claim", "u": 1, "c": None, "i": 557, "iat": int(time.time()), "exp": int(time.time()) + 900}, settings.auth_jwt_key, algorithm="HS256")
    assert await oauth_leg(client, claim) == "/accounts?connected=github_error"
    assert await oauth_leg(client, None, code=None) == "/accounts?connected=github_error"
    assert fake.calls == 0 and await installations_count() == 2


# 켬 모드에서 GitHub 사용자 인증 설정이 없으면 설치 주소를 만들지 않는다 (503, 한국어). 끔 모드는 지금처럼 된다
@pytest.mark.asyncio
async def test_github_install_url_requires_oauth_config_on_mode(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    monkeypatch.setattr(settings, "github_app_client_secret", None)

    response=await client.get("/api/accounts/github/install-url", headers=auth_header(a))
    assert response.status_code == 503
    assert "GITHUB_APP_CLIENT_ID" in response.json()["detail"] and "GITHUB_APP_CLIENT_SECRET" in response.json()["detail"]
    assert "Client secret" in response.json()["detail"]

    monkeypatch.setattr(settings, "github_app_client_secret", CLIENT_SECRET)
    assert (await client.get("/api/accounts/github/install-url", headers=auth_header(a))).status_code == 200

    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.setattr(settings, "github_app_client_secret", None)
    assert (await client.get("/api/accounts/github/install-url")).status_code == 200



# 서명 state 의 사용자가 그 사이 탈퇴(deleted)했거나 없는 사용자면 저장 없이 github_error - 교환·목록·앱 설치 조회 0번 (fail closed)
@pytest.mark.asyncio
async def test_github_oauth_callback_requires_active_user(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    claim_a=claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 555))
    claim_b=claim_state_of(await setup_leg(client, await install_state(client, auth_header(b)), 555))

    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET status='deleted' WHERE u_id=:u"), {"u": a})
        await db.commit()

    error="/accounts?connected=github_error"
    assert await oauth_leg(client, claim_a) == error

    ghost=accounts_module.Github_Service.services_github_claim_state_issue(a + b + 1000, None, 555, nonce_make()[1])
    assert await oauth_leg(client, ghost) == error

    assert fake.calls == 0 and client.calls == [] and await installations_count() == 0

    # 살아 있는 사용자는 그대로 통과한다
    assert await oauth_leg(client, claim_b) == "/accounts?connected=github"
    assert await installations_count() == 1


# 확인 뒤 설치 조회·저장이 실패하면 JSON 500 대신 github_error 로 돌려보낸다 - 저장 없음, 토큰은 폐기, 오류 문구는 주소에 싣지 않는다
@pytest.mark.asyncio
async def test_github_oauth_callback_persist_failure_redirects(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})

    async def broken(installation_id):
        raise RuntimeError("boom " + USER_TOKEN)

    monkeypatch.setattr(accounts_module.Github_Service, "services_github_installation_fetch", staticmethod(broken))

    location=await oauth_leg(client, claim_state_of(await setup_leg(client, await install_state(client, auth_header(a)), 555)))
    assert location == "/accounts?connected=github_error"
    assert "boom" not in location and USER_TOKEN not in location
    assert await installations_count() == 0
    assert fake.exchange_codes == [USER_CODE] and fake.revoked == [USER_TOKEN]


# 보안 관문 계획 Task 5 - 서버 계정 허락 확인과 리소스가 남은 계정 연결 해제 막기

# 배포 행을 바로 만든다 - 반환: d_id
async def deploy_with(u_id:int|None, a_id:int|None, **values) -> int:
    from features.deploys.models import Deploy

    async with AsyncSessionLocal() as db:
        deploy=Deploy(repo_url="https://github.com/o/r", status=values.pop("status", "stopped"), u_id=u_id, aws_account_id=a_id,
                      aws_binding="account" if a_id is not None else "server", **values)
        db.add(deploy)
        await db.commit()
        return deploy.d_id


# 켬 모드 - 리소스(서비스·이미지)가 남은 배포가 쓰는 AWS 계정은 못 뗀다(409). 리소스가 없으면 떼고 배포는 account 묶음으로 남는다. 끔 모드는 리소스가 있어도 지금처럼 뗀다
@pytest.mark.asyncio
async def test_aws_account_delete_blocked_with_resources_on_mode(client, monkeypatch):
    from features.deploys.models import Deploy
    from features.accounts.models import Aws_Account

    a, b=await users_on(monkeypatch)
    blocked_id, _, blocked_c=await accounts_make(a, 111, "blocked")
    free_id, _, free_c=await accounts_make(a, 222, "free")
    off_id, _, _=await accounts_make(a, 333, "off")

    held=await deploy_with(a, blocked_id, status="running", service_arn="arn:aws:ecs:x:2:service/s")
    image_only=await deploy_with(a, blocked_id, status="stopped", repository_name="deploy-wizard/r-1")
    gone=await deploy_with(a, free_id, status="deleted", service_arn="arn:leftover", repository_name="deploy-wizard/r-2")
    clean=await deploy_with(a, free_id, status="stopped")

    # 계정 삭제도 블록 삭제도 막힌다 - 계정·배포의 연결은 그대로
    for method, url in (("DELETE", f"/api/accounts/aws/{blocked_id}"), ("DELETE", f"/api/accounts/connections/{blocked_c}")):
        response=await client.request(method, url, headers=auth_header(a))
        assert response.status_code == 409, response.text
        assert "AWS 리소스(서비스·이미지)가 남아 있습니다" in response.json()["detail"]

    async with AsyncSessionLocal() as db:
        assert await db.get(Aws_Account, blocked_id) is not None
        assert (await db.get(Deploy, held)).aws_account_id == blocked_id
        assert (await db.get(Deploy, image_only)).aws_account_id == blocked_id
    assert client.calls == []

    # 리소스가 없거나 이미 지운(deleted) 배포뿐이면 뗀다 - 배포는 account 묶음으로 남는다
    freed=await client.delete(f"/api/accounts/aws/{free_id}", headers=auth_header(a))
    assert freed.status_code == 200, freed.text

    async with AsyncSessionLocal() as db:
        assert await db.get(Aws_Account, free_id) is None
        for d_id in (gone, clean):
            row=await db.get(Deploy, d_id)
            assert (row.aws_account_id, row.aws_binding) == (None, "account")

    # 끔 모드는 리소스가 있어도 지금처럼 뗀다
    monkeypatch.setattr(settings, "auth_enabled", False)
    off_deploy=await deploy_with(a, off_id, status="running", service_arn="arn:aws:ecs:x:2:service/off")
    assert (await client.delete(f"/api/accounts/aws/{off_id}")).status_code == 200

    async with AsyncSessionLocal() as db:
        row=await db.get(Deploy, off_deploy)
        assert (row.aws_account_id, row.aws_binding) == (None, "account")


# GET /api/accounts/server-aws - 끔 모드 항상 true, 켬 모드는 사용자의 허락 플래그, 토큰이 없으면 401
@pytest.mark.asyncio
async def test_server_aws_endpoint(client, monkeypatch):
    off=await client.get("/api/accounts/server-aws")
    assert off.status_code == 200 and off.json() == {"allowed": True}

    a, b=await users_on(monkeypatch)
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET server_aws_allowed=1 WHERE u_id=:u"), {"u": a})
        await db.commit()

    assert (await client.get("/api/accounts/server-aws", headers=auth_header(a))).json() == {"allowed": True}
    assert (await client.get("/api/accounts/server-aws", headers=auth_header(b))).json() == {"allowed": False}
    assert (await client.get("/api/accounts/server-aws")).status_code == 401
    assert client.calls == []
