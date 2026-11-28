import base64
from urllib.parse import urlparse, parse_qs

import httpx
import pytest

from features.accounts.github_oauth import Github_Oauth, Github_Oauth_Error
from shared.masking import mask_text
from shared.settings import settings


# 보안 관문 계획 Task 2 - GitHub 사용자 인증 클라이언트 (httpx.MockTransport, 네트워크 0번)

CLIENT_ID="Iv1.testclientid"
CLIENT_SECRET="secret-value-abcdef0123456789"
CODE="code-value-0123456789abcd"
TOKEN="ghu_"+"a"*36
REDIRECT="https://wizard.example.com/api/accounts/github/oauth-callback"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "github_app_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "github_app_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", None)


# 요청을 모아 두고 handler 가 정한 응답을 돌려주는 가짜 전송
def make_transport(handler):
    requests=[]

    def wrapper(request:httpx.Request):
        requests.append(request)
        return handler(request)

    return httpx.MockTransport(wrapper), requests


# 본문(form)을 dict 로
def form_of(request:httpx.Request) -> dict:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


def assert_no_secrets(text:str):
    for value in (TOKEN, CODE, CLIENT_SECRET):
        assert value not in text


def test_github_oauth_authorize_url(configured, monkeypatch):
    url=Github_Oauth.github_oauth_authorize_url("signed.state.value")
    parsed=urlparse(url)
    query=parse_qs(parsed.query)
    assert url.startswith("https://github.com/login/oauth/authorize?")
    assert query["client_id"] == [CLIENT_ID]
    assert query["state"] == ["signed.state.value"]
    assert "redirect_uri" not in query
    assert CLIENT_SECRET not in url

    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", REDIRECT)
    query=parse_qs(urlparse(Github_Oauth.github_oauth_authorize_url("s")).query)
    assert query["redirect_uri"] == [REDIRECT]

    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", "")
    query=parse_qs(urlparse(Github_Oauth.github_oauth_authorize_url("s")).query)
    assert "redirect_uri" not in query

    monkeypatch.setattr(settings, "github_app_client_secret", None)
    with pytest.raises(Github_Oauth_Error) as exc:
        Github_Oauth.github_oauth_authorize_url("s")
    assert exc.value.reason == "not_configured"


@pytest.mark.asyncio
async def test_github_oauth_exchange_code_ok(configured, monkeypatch):
    transport, requests=make_transport(lambda r: httpx.Response(200, json={"access_token": TOKEN, "token_type": "bearer"}))
    token=await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
    assert token == TOKEN
    assert len(requests) == 1
    request=requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://github.com/login/oauth/access_token"
    assert request.headers["accept"] == "application/json"
    body=form_of(request)
    assert body["client_id"] == CLIENT_ID and body["client_secret"] == CLIENT_SECRET and body["code"] == CODE
    assert "redirect_uri" not in body
    assert request.url.query == b""

    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", REDIRECT)
    transport, requests=make_transport(lambda r: httpx.Response(200, json={"access_token": TOKEN}))
    await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
    assert form_of(requests[0])["redirect_uri"] == REDIRECT

    monkeypatch.setattr(settings, "github_app_oauth_redirect_uri", "")
    transport, requests=make_transport(lambda r: httpx.Response(200, json={"access_token": TOKEN}))
    await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
    assert "redirect_uri" not in form_of(requests[0])


def exchange_failure_cases():
    def connect_error(request):
        raise httpx.ConnectError("boom "+CODE+" "+CLIENT_SECRET, request=request)

    return [
        lambda r: httpx.Response(200, json={"error": "bad_verification_code", "error_description": CODE}),
        lambda r: httpx.Response(400, json={"error": "bad_verification_code"}),
        lambda r: httpx.Response(401, json={"error": "incorrect_client_credentials"}),
        lambda r: httpx.Response(500, content=b"<html>oops "+CODE.encode()+b"</html>"),
        lambda r: httpx.Response(200, json={"token_type": "bearer"}),
        lambda r: httpx.Response(200, json={"error": "bad_verification_code", "access_token": TOKEN}),
        connect_error,
    ]


@pytest.mark.asyncio
async def test_github_oauth_exchange_code_errors(configured, monkeypatch):
    for handler in exchange_failure_cases():
        transport, requests=make_transport(handler)
        with pytest.raises(Github_Oauth_Error) as exc:
            await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
        assert exc.value.reason == "exchange_failed"
        assert exc.value.__context__ is None and exc.value.__cause__ is None

    monkeypatch.setattr(settings, "github_app_client_id", None)
    transport, requests=make_transport(lambda r: httpx.Response(200, json={"access_token": TOKEN}))
    with pytest.raises(Github_Oauth_Error) as exc:
        await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
    assert exc.value.reason == "not_configured"
    assert requests == []


@pytest.mark.asyncio
async def test_github_oauth_exchange_never_retries(configured):
    for handler in exchange_failure_cases():
        transport, requests=make_transport(handler)
        with pytest.raises(Github_Oauth_Error):
            await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
        assert len(requests) == 1


@pytest.mark.asyncio
async def test_github_oauth_installation_ids_paginates(configured):
    def handler(request):
        page=int(request.url.params["page"])
        assert request.url.params["per_page"] == "100"
        if page == 1:
            return httpx.Response(200, json={"total_count": 101, "installations": [{"id": i} for i in range(1, 101)]})
        return httpx.Response(200, json={"total_count": 101, "installations": [{"id": 777}]})

    transport, requests=make_transport(handler)
    ids=await Github_Oauth.github_oauth_installation_ids(TOKEN, transport=transport)
    assert ids == set(range(1, 101)) | {777}
    assert len(requests) == 2
    for request in requests:
        assert request.method == "GET"
        assert request.url.path == "/user/installations"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert [r.url.params["page"] for r in requests] == ["1", "2"]


@pytest.mark.asyncio
async def test_github_oauth_installation_ids_stops_at_total_count(configured):
    transport, requests=make_transport(lambda r: httpx.Response(200, json={"total_count": 100, "installations": [{"id": i} for i in range(1, 101)]}))
    ids=await Github_Oauth.github_oauth_installation_ids(TOKEN, transport=transport)
    assert ids == set(range(1, 101))
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_github_oauth_installation_ids_caps_at_ten_pages(configured):
    def handler(request):
        page=int(request.url.params["page"])
        return httpx.Response(200, json={"total_count": 100000, "installations": [{"id": page*1000+i} for i in range(100)]})

    transport, requests=make_transport(handler)
    ids=await Github_Oauth.github_oauth_installation_ids(TOKEN, transport=transport)
    assert len(requests) == 10
    assert [r.url.params["page"] for r in requests] == [str(n) for n in range(1, 11)]
    assert len(ids) == 1000


@pytest.mark.asyncio
async def test_github_oauth_installation_ids_fail(configured):
    handlers=[
        lambda r: httpx.Response(401, json={"message": "Bad credentials"}),
        lambda r: httpx.Response(500, content=b"error"),
        lambda r: httpx.Response(200, content=b"{not json"),
        lambda r: httpx.Response(200, json={"installations": "x"}),
    ]
    for handler in handlers:
        transport, requests=make_transport(handler)
        with pytest.raises(Github_Oauth_Error) as exc:
            await Github_Oauth.github_oauth_installation_ids(TOKEN, transport=transport)
        assert exc.value.reason == "list_failed"
        assert exc.value.__context__ is None and exc.value.__cause__ is None


@pytest.mark.asyncio
async def test_github_oauth_errors_never_carry_secrets(configured):
    for handler in exchange_failure_cases():
        transport, requests=make_transport(handler)
        with pytest.raises(Github_Oauth_Error) as exc:
            await Github_Oauth.github_oauth_exchange_code(CODE, transport=transport)
        assert_no_secrets(str(exc.value))
        assert_no_secrets(repr(exc.value))

    def connect_error(request):
        raise httpx.ConnectError("boom "+TOKEN, request=request)

    for handler in (lambda r: httpx.Response(500, content=TOKEN.encode()), connect_error):
        transport, requests=make_transport(handler)
        with pytest.raises(Github_Oauth_Error) as exc:
            await Github_Oauth.github_oauth_installation_ids(TOKEN, transport=transport)
        assert_no_secrets(str(exc.value))
        assert_no_secrets(repr(exc.value))

    leaked="token=ghu_"+"b"*36
    assert "b"*36 not in mask_text(leaked)

    settings_off=Github_Oauth_Error("not_configured")
    assert_no_secrets(str(settings_off)+repr(settings_off))


@pytest.mark.asyncio
async def test_github_oauth_revoke_swallows_errors(configured):
    def connect_error(request):
        raise httpx.ConnectError("boom", request=request)

    for handler in (lambda r: httpx.Response(500), lambda r: httpx.Response(422, json={"message": "x"}), connect_error):
        transport, requests=make_transport(handler)
        assert await Github_Oauth.github_oauth_revoke(TOKEN, transport=transport) is None
        request=requests[0]
        assert request.method == "DELETE"
        assert request.url.path == f"/applications/{CLIENT_ID}/token"
        expected="Basic "+base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        assert request.headers["authorization"] == expected
        assert "Bearer" not in request.headers["authorization"]
        assert TOKEN in request.content.decode()
        assert TOKEN not in str(request.url)

    transport, requests=make_transport(lambda r: httpx.Response(204))
    assert await Github_Oauth.github_oauth_revoke(TOKEN, transport=transport) is None
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_github_oauth_revoke_skips_when_not_configured(configured, monkeypatch):
    monkeypatch.setattr(settings, "github_app_client_secret", None)
    transport, requests=make_transport(lambda r: httpx.Response(204))
    assert await Github_Oauth.github_oauth_revoke(TOKEN, transport=transport) is None
    assert requests == []
