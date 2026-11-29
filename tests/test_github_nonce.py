import hmac
import time
from urllib.parse import urlparse, parse_qs

import jwt as pyjwt
import pytest
from sqlalchemy import select

from shared.database import AsyncSessionLocal
from shared.settings import settings

from features.accounts import services as accounts_module

from auth_helpers import auth_header

from test_ownership_accounts import (client, users_on, accounts_make, fake_github_oauth, install_start, setup_leg, setup_raw, oauth_leg, oauth_raw,
                                     claim_state_of, nonce_make, NONCE_COOKIES, NONCE_COOKIE, installations_count,
                                     CLIENT_SECRET, USER_CODE, USER_TOKEN, AUTHORIZE_URL)


# D7 - 설치 시작 티켓 + 브라우저 nonce 쿠키. 공격자가 만든 authorize·콜백 주소를 피해자가 열어도 그 state 를 시작한 브라우저가 아니면 저장되지 않는다

ERROR="/accounts?connected=github_error"
Service=accounts_module.Github_Service


# 응답의 Set-Cookie 줄들
def set_cookies(response) -> list[str]:
    return response.headers.get_list("set-cookie")


# nonce 쿠키를 굽는 줄의 속성들(소문자) - 없으면 None
def nonce_cookie_parts(response) -> list[str]|None:
    for line in set_cookies(response):
        if line.startswith(NONCE_COOKIE + "="):
            return [part.strip().lower() for part in line.split(";")]

    return None


# 응답이 nonce 쿠키를 지우라고 했는가 (같은 경로, Max-Age=0)
def nonce_cookie_cleared(response) -> bool:
    parts=nonce_cookie_parts(response)
    return parts is not None and "max-age=0" in parts and "path=/api/accounts/github" in parts


# 서명한 임의 JWT - 키를 바꾸면 위조
def signed(claims:dict, key:str|None=None) -> str:
    return pyjwt.encode(claims, key or settings.auth_jwt_key, algorithm="HS256")


# 티켓 - 만들고 확인하는 값, 5분, nonce 는 싣지 않는다. 다른 종류의 토큰과 서로 대신 못 쓴다
def test_github_ticket_roundtrip_and_typ_confusion():
    from features.auth.services import Auth_Service

    ticket=Service.services_github_ticket_issue(7, 3)
    claims=pyjwt.decode(ticket, settings.auth_jwt_key, algorithms=["HS256"])
    assert claims["typ"] == "gh_ticket" and claims["u"] == 3 and claims["c"] == 7
    assert claims["exp"] - claims["iat"] == 300
    assert set(claims) == {"typ", "u", "c", "iat", "exp"}
    assert Service.services_github_ticket_decode(ticket) == (3, 7)
    assert Service.services_github_ticket_decode(Service.services_github_ticket_issue(None, None)) == (None, None)

    # 티켓은 state 로도 주장 state 로도 액세스 토큰으로도 못 쓴다
    _, nh=nonce_make()
    state=Service.services_github_state_issue(7, 3, nh)
    claim=Service.services_github_claim_state_issue(3, 7, 555, nh)
    access=Auth_Service.services_auth_access_issue(3)

    assert Service.services_github_state_decode(ticket) is None
    assert Service.services_github_claim_state_decode(ticket) is None

    # 반대로 다른 종류도 티켓 자리에 못 온다
    for other in (state, claim, access):
        assert Service.services_github_ticket_decode(other) is None


# 티켓 확인 - 위조·변조·만료·종류 없음·값 모양 불량은 전부 None (원문을 어디에도 남기지 않는다)
def test_github_ticket_decode_rejects_bad_values():
    now=int(time.time())
    good=Service.services_github_ticket_issue(7, 3)
    tampered=good[:-4] + ("AAAA" if not good.endswith("AAAA") else "BBBB")

    def ticket(typ="gh_ticket", u=3, c=7, exp=now + 300, key=None, **extra):
        return signed({"typ": typ, "u": u, "c": c, "iat": now, "exp": exp, **extra}, key)

    bad=[tampered, ticket(exp=now - 1), ticket(key="wrong-key"), ticket(typ="gh_state"), ticket(typ="gh_claim"), ticket(typ=None),
         ticket(u=True), ticket(u="3"), ticket(c=True), ticket(c="7"), ticket(u=3.5), "garbage", "", None, "a.b.c",
         signed({"u": 3, "c": 7, "iat": now, "exp": now + 300}), signed({"typ": "gh_ticket", "u": 3, "c": 7})]

    for value in bad:
        assert Service.services_github_ticket_decode(value) is None, value

    assert Service.services_github_ticket_decode(ticket()) == (3, 7)
    assert Service.services_github_ticket_decode(ticket(u=None, c=None)) == (None, None)


# 서명 키가 아예 없으면 티켓을 만들지 못하고 확인도 None (fail closed)
def test_github_ticket_needs_signing_key(monkeypatch):
    ticket=Service.services_github_ticket_issue(None, None)
    monkeypatch.setattr(settings, "auth_jwt_key", None)
    monkeypatch.setattr(settings, "secret_key", None)

    assert Service.services_github_ticket_decode(ticket) is None
    assert Service.services_github_nonce_hash("abc") is None

    with pytest.raises(Exception) as caught:
        Service.services_github_ticket_issue(None, None)
    assert getattr(caught.value, "status_code", None) == 503


# nonce 해시 - 같은 nonce 는 같은 값, 32자 소문자 16진수, 원문이 들어 있지 않다. 비교는 모양이 틀리면 False
def test_github_nonce_hash_and_match():
    nonce, nh=nonce_make()

    assert Service.services_github_nonce_hash(nonce) == nh
    assert len(nh) == 32 and nh == nh.lower() and nonce not in nh
    assert Service.services_github_nonce_hash(nonce + "x") != nh
    assert Service.services_github_nonce_match(nonce, nh) is True
    assert Service.services_github_nonce_match(nonce + "x", nh) is False

    for bad_nonce in (None, "", "x" * 129, 5, b"bytes"):
        assert Service.services_github_nonce_match(bad_nonce, nh) is False

    for bad_nh in (None, "", nh.upper(), nh[:-1], nh + "0", "z" * 32, 5, [nh], nonce):
        assert Service.services_github_nonce_match(nonce, bad_nh) is False


# 비교는 hmac.compare_digest(상수 시간)로 하고, 모양이 틀린 nh 는 비교까지 가지도 않는다
def test_github_nonce_match_uses_constant_time_compare(monkeypatch):
    nonce, nh=nonce_make()
    calls=[]
    real=hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(accounts_module.hmac, "compare_digest", spy)

    assert Service.services_github_nonce_match(nonce, nh) is True
    assert Service.services_github_nonce_match("other", nh) is False
    assert calls == [(nh.encode(), nh.encode()), (Service.services_github_nonce_hash("other").encode(), nh.encode())]

    calls.clear()
    assert Service.services_github_nonce_match(nonce, "not-a-hash") is False
    assert calls == []


# 설치 주소 API - 우리 서버의 /start 상대 주소와 티켓만 준다 (GitHub 주소도 nonce 도 없다). 응답은 url 하나
@pytest.mark.asyncio
async def test_github_install_url_returns_start_url(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    c_id=(await client.post("/api/accounts/connections", json={"label": "블록"}, headers=auth_header(a))).json()["c_id"]

    response=await client.get("/api/accounts/github/install-url", params={"c_id": c_id}, headers=auth_header(a))
    assert response.status_code == 200
    body=response.json()
    assert list(body) == ["url"]

    parsed=urlparse(body["url"])
    assert parsed.scheme == "" and parsed.netloc == "" and parsed.path == "/api/accounts/github/start"
    assert list(parse_qs(parsed.query)) == ["t"]
    assert "github.com" not in body["url"] and "state" not in body["url"]

    claims=pyjwt.decode(parse_qs(parsed.query)["t"][0], settings.auth_jwt_key, algorithms=["HS256"])
    assert claims["typ"] == "gh_ticket" and claims["u"] == a and claims["c"] == c_id
    assert set_cookies(response) == []

    # 끔 모드 - 같은 모양, 사용자 없음(u=None)
    monkeypatch.setattr(settings, "auth_enabled", False)
    off=(await client.get("/api/accounts/github/install-url")).json()["url"]
    assert off.startswith("/api/accounts/github/start?t=")
    assert pyjwt.decode(off.split("t=", 1)[1], settings.auth_jwt_key, algorithms=["HS256"])["u"] is None


# /start - 쿠키(HttpOnly·SameSite=Lax·경로·15분, Secure 는 설정대로)를 굽고 GitHub 설치 화면으로 302. state 의 nh 는 쿠키 nonce 의 해시이고 nonce 원문은 주소·본문에 없다
@pytest.mark.asyncio
async def test_github_start_sets_cookie_and_redirects(client, monkeypatch):
    c_id=(await client.post("/api/accounts/connections", json={"label": "블록"})).json()["c_id"]
    url=(await client.get("/api/accounts/github/install-url", params={"c_id": c_id})).json()["url"]
    ticket=parse_qs(urlparse(url).query)["t"][0]

    response=await client.get(url, follow_redirects=False)
    assert response.status_code == 302
    assert response.content == b""

    location=response.headers["location"]
    assert location.startswith("https://github.com/apps/deploy-wizard-test/installations/new?state=")
    state=parse_qs(urlparse(location).query)["state"][0]
    claims=pyjwt.decode(state, settings.auth_jwt_key, algorithms=["HS256"])
    assert claims["typ"] == "gh_state" and claims["u"] is None and claims["c"] == c_id
    assert claims["exp"] - claims["iat"] == 900

    parts=nonce_cookie_parts(response)
    nonce=response.cookies.get(NONCE_COOKIE)
    assert parts is not None and nonce
    assert "httponly" in parts and "samesite=lax" in parts and "path=/api/accounts/github" in parts and "max-age=900" in parts
    assert "secure" not in parts and "domain" not in " ".join(parts)

    # nh 는 쿠키 nonce 의 해시 - 원문은 state·주소·티켓·응답 머리 어디에도 없다
    assert claims["nh"] == Service.services_github_nonce_hash(nonce)
    assert nonce not in location and nonce not in state and nonce not in ticket and nonce not in url
    for name, value in response.headers.items():
        if name.lower() != "set-cookie":
            assert nonce not in value, name

    assert response.headers["cache-control"] == "no-store" and response.headers["referrer-policy"] == "no-referrer"

    # 같은 티켓을 다시 열면 새 nonce 가 구워진다 (티켓은 5분 동안 다시 쓸 수 있지만 쿠키는 열 때마다 새로)
    again=await client.get(url, follow_redirects=False)
    assert again.cookies.get(NONCE_COOKIE) != nonce
    assert pyjwt.decode(parse_qs(urlparse(again.headers["location"]).query)["state"][0], settings.auth_jwt_key, algorithms=["HS256"])["nh"] != claims["nh"]

    # AUTH_COOKIE_SECURE 면 Secure 가 붙는다
    monkeypatch.setattr(settings, "auth_cookie_secure", True)
    secure=await client.get(url, follow_redirects=False)
    assert "secure" in nonce_cookie_parts(secure)


# /start 는 티켓이 틀리면 쿠키를 굽지 않고 github_error 화면으로 - 위조·만료·다른 종류·티켓 없음
@pytest.mark.asyncio
async def test_github_start_rejects_bad_ticket(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    now=int(time.time())
    good=Service.services_github_ticket_issue(None, a)
    _, nh=nonce_make()

    bad=[None, "", "garbage", good[:-3] + "AAA",
         signed({"typ": "gh_ticket", "u": a, "c": None, "iat": now - 400, "exp": now - 100}),
         signed({"typ": "gh_ticket", "u": a, "c": None, "iat": now, "exp": now + 300}, "wrong-key"),
         Service.services_github_state_issue(None, a, nh), Service.services_github_claim_state_issue(a, None, 555, nh),
         auth_header(a)["Authorization"].split(" ", 1)[1]]

    for value in bad:
        params={} if value is None else {"t": value}
        response=await client.get("/api/accounts/github/start", params=params, follow_redirects=False)
        assert response.status_code == 302 and response.headers["location"] == ERROR, value
        assert set_cookies(response) == [] and response.content == b""

    # 켬 모드에서 사용자 없는 티켓(끔 모드에서 받은 것)은 못 쓴다
    off_ticket=Service.services_github_ticket_issue(None, None)
    response=await client.get("/api/accounts/github/start", params={"t": off_ticket}, follow_redirects=False)
    assert response.headers["location"] == ERROR and set_cookies(response) == []

    # 진짜 티켓은 통한다
    response=await client.get("/api/accounts/github/start", params={"t": good}, follow_redirects=False)
    assert response.headers["location"].startswith("https://github.com/apps/") and nonce_cookie_parts(response) is not None


# /start 가 지키는 관문 - 앱 등록·GitHub 인증 설정이 없거나 티켓 사용자가 그 사이 탈퇴했으면 쿠키 없이 github_error
@pytest.mark.asyncio
async def test_github_start_keeps_gates(client, monkeypatch):
    from sqlalchemy import text

    a, _=await users_on(monkeypatch)
    ticket=Service.services_github_ticket_issue(None, a)

    async def start():
        return await client.get("/api/accounts/github/start", params={"t": ticket}, follow_redirects=False)

    assert (await start()).headers["location"].startswith("https://github.com/")

    monkeypatch.setattr(settings, "github_app_client_secret", None)
    response=await start()
    assert response.headers["location"] == ERROR and set_cookies(response) == []
    monkeypatch.setattr(settings, "github_app_client_secret", CLIENT_SECRET)

    monkeypatch.setattr(settings, "github_app_slug", None)
    response=await start()
    assert response.headers["location"] == ERROR and set_cookies(response) == []
    monkeypatch.setattr(settings, "github_app_slug", "deploy-wizard-test")

    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET status='deleted' WHERE u_id=:u"), {"u": a})
        await db.commit()

    response=await start()
    assert response.headers["location"] == ERROR and set_cookies(response) == []


# Setup 레그 (켬 모드) - 쿠키가 없거나 다르거나 다른 흐름의 것이면 저장도 authorize 이동도 없이 github_error. 맞는 쿠키만 authorize 로 가고 claim 에 nh 가 이어진다
@pytest.mark.asyncio
async def test_github_setup_leg_requires_matching_cookie(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    state1, nonce1=await install_start(client, auth_header(a))
    state2, nonce2=await install_start(client, auth_header(b))
    assert nonce1 != nonce2

    for cookie in (None, "", "wrong", nonce1 + "x", nonce1[:-1], nonce1.swapcase(), "x" * 500, "nonce-é", nonce2):
        assert await setup_leg(client, state1, 555, cookie=cookie) == ERROR, cookie

    # 다른 사용자의 흐름에서 받은 state 에 자기 쿠키를 붙여도 안 된다
    assert await setup_leg(client, state2, 555, cookie=nonce1) == ERROR
    assert await installations_count() == 0 and fake.calls == 0 and client.calls == []

    location=await setup_leg(client, state1, 555, cookie=nonce1)
    claim=claim_state_of(location)
    claims=pyjwt.decode(claim, settings.auth_jwt_key, algorithms=["HS256"])
    assert claims["typ"] == "gh_claim" and claims["nh"] == Service.services_github_nonce_hash(nonce1)
    assert nonce1 not in location and nonce1 not in claim
    assert await installations_count() == 0 and fake.calls == 0


# OAuth 레그 - 쿠키가 없거나 다르거나 다른 흐름의 것이면 GitHub 를 부르기 전에 github_error, 맞는 쿠키만 저장
@pytest.mark.asyncio
async def test_github_oauth_leg_requires_matching_cookie(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    state1, nonce1=await install_start(client, auth_header(a))
    _, nonce2=await install_start(client, auth_header(b))
    claim=claim_state_of(await setup_leg(client, state1, 555))

    for cookie in (None, "", "wrong", nonce1 + "x", "x" * 500, "nonce-é", nonce2):
        assert await oauth_leg(client, claim, cookie=cookie) == ERROR, cookie

    assert fake.calls == 0 and client.calls == [] and await installations_count() == 0

    assert await oauth_leg(client, claim, cookie=nonce1) == "/accounts?connected=github"
    assert await installations_count() == 1
    assert fake.exchange_codes == [USER_CODE] and fake.revoked == [USER_TOKEN]


# 핵심 시나리오 - 공격자가 자기 브라우저로 Setup 레그까지 가서 얻은 authorize 주소(gh_claim state)를 피해자에게 열게 한다. 피해자 브라우저에는 그 nonce 가 없다
@pytest.mark.asyncio
async def test_github_attacker_claim_state_is_useless_in_victim_browser(client, monkeypatch):
    attacker, victim=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})

    # 피해자의 설치 555 를 공격자가 자기 흐름에 넣는다 (installation_id 는 짐작할 수 있다)
    attacker_state, attacker_nonce=await install_start(client, auth_header(attacker))
    claim=claim_state_of(await setup_leg(client, attacker_state, 555, cookie=attacker_nonce))

    # 피해자는 자기 흐름 쿠키가 있는 경우와 아예 없는 경우 둘 다 막힌다
    _, victim_nonce=await install_start(client, auth_header(victim))
    assert await oauth_leg(client, claim, code="victim-code", cookie=victim_nonce) == ERROR
    assert await oauth_leg(client, claim, code="victim-code", cookie=None) == ERROR

    assert fake.calls == 0 and fake.exchange_codes == [] and client.calls == []
    assert await installations_count() == 0

    # 훔친 gh_state 로 만든 Setup 주소도 마찬가지
    assert await setup_leg(client, attacker_state, 555, cookie=victim_nonce) == ERROR
    assert await setup_leg(client, attacker_state, 555, cookie=None) == ERROR
    assert fake.calls == 0 and await installations_count() == 0


# nh 없는 옛 state·모양이 틀린 nh 는 (서명이 맞아도, 어떤 쿠키를 붙여도) 두 레그 모두 github_error - GitHub 호출 0번
@pytest.mark.asyncio
async def test_github_state_without_valid_nh_is_rejected(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    now=int(time.time())
    nonce, nh=nonce_make()

    def state(typ="gh_state", **extra):
        return signed({"typ": typ, "u": a, "c": None, "iat": now, "exp": now + 900, **extra})

    def claim(**extra):
        return state("gh_claim", i=555, **extra)

    bad_nh=[None, "", 5, True, [nh], {"x": nh}, nh.upper(), nh[:-1], nh + "0", "g" * 32, " " + nh[1:], nonce]

    for value in bad_nh:
        assert await setup_leg(client, state(nh=value), 555, cookie=nonce) == ERROR, value
        assert await oauth_leg(client, claim(nh=value), cookie=nonce) == ERROR, value

    # nh 키 자체가 없는 옛 형식
    assert await setup_leg(client, state(), 555, cookie=nonce) == ERROR
    assert await oauth_leg(client, claim(), cookie=nonce) == ERROR

    # 같은 값에 맞는 nh 를 넣으면 통한다 (서명·종류·쿠키가 맞는 경우)
    assert (await setup_leg(client, state(nh=nh), 555, cookie=nonce)).startswith(AUTHORIZE_URL)
    assert await oauth_leg(client, claim(nh=nh), cookie=nonce) == "/accounts?connected=github"

    assert fake.exchange_codes == [USER_CODE] and await installations_count() == 1


# 만료된 state 는 쿠키가 맞아도 안 된다 (gh_state 15분, gh_claim 15분)
@pytest.mark.asyncio
async def test_github_expired_state_is_rejected_even_with_cookie(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    now=int(time.time())
    nonce, nh=nonce_make()

    old_state=signed({"typ": "gh_state", "u": a, "c": None, "nh": nh, "iat": now - 1000, "exp": now - 100})
    old_claim=signed({"typ": "gh_claim", "u": a, "c": None, "i": 555, "nh": nh, "iat": now - 1000, "exp": now - 100})

    assert await setup_leg(client, old_state, 555, cookie=nonce) == ERROR
    assert await oauth_leg(client, old_claim, cookie=nonce) == ERROR
    assert fake.calls == 0 and await installations_count() == 0


# 티켓·gh_state·gh_claim·액세스 토큰은 서로 자리를 못 바꾼다 - 콜백 자리에 티켓을 넣어도, /start 자리에 state 를 넣어도 github_error. 티켓은 Bearer 로도 안 된다
@pytest.mark.asyncio
async def test_github_token_types_do_not_substitute(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    state, nonce=await install_start(client, auth_header(a))
    claim=claim_state_of(await setup_leg(client, state, 555, cookie=nonce))
    ticket=Service.services_github_ticket_issue(None, a)
    nh=pyjwt.decode(state, options={"verify_signature": False})["nh"]
    ticket_with_nh=signed({"typ": "gh_ticket", "u": a, "c": None, "nh": nh, "iat": int(time.time()), "exp": int(time.time()) + 300})

    for wrong in (ticket, ticket_with_nh, claim):
        assert await setup_leg(client, wrong, 555, cookie=nonce) == ERROR
    for wrong in (ticket, ticket_with_nh, state):
        assert await oauth_leg(client, wrong, cookie=nonce) == ERROR

    for wrong in (state, claim):
        response=await client.get("/api/accounts/github/start", params={"t": wrong}, follow_redirects=False)
        assert response.headers["location"] == ERROR and set_cookies(response) == []

    assert (await client.get("/api/accounts/github", headers={"Authorization": f"Bearer {ticket}"})).status_code == 401
    assert fake.calls == 0 and await installations_count() == 0


# 쿠키 정리 - 흐름이 끝나는 응답(저장·거절·taken·unverified·error)은 쿠키를 지우고, authorize 로 이어지는 중간 응답은 지우지 않는다
@pytest.mark.asyncio
async def test_github_nonce_cookie_cleared_when_flow_ends(client, monkeypatch):
    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    await accounts_make(b, 777, "b")

    # 중간 레그 - 지우지 않는다
    state, nonce=await install_start(client, auth_header(a))
    first=await setup_raw(client, state, 555, cookie=nonce)
    assert first.headers["location"].startswith(AUTHORIZE_URL) and nonce_cookie_parts(first) is None
    assert first.headers["cache-control"] == "no-store" and first.headers["referrer-policy"] == "no-referrer"
    claim=claim_state_of(first.headers["location"])

    # 끝나는 레그 - 각각 지운다
    ends=[await setup_raw(client, state, 777, cookie=nonce),                       # github_taken
          await setup_raw(client, state, None, cookie=nonce),                      # installation_id 없음 -> github_error
          await setup_raw(client, state, 555, cookie="wrong"),                     # nonce 불일치
          await setup_raw(client, "garbage", 555),                                 # state 불량
          await setup_raw(client, None, 555, setup_action="update"),               # 조용히 목록으로
          await oauth_raw(client, claim, cookie="wrong"),                          # nonce 불일치
          await oauth_raw(client, claim, code=None, cookie=nonce),                 # 사용자가 승인을 거절 -> github_unverified
          await oauth_raw(client, "garbage", cookie=nonce)]                        # github_error
    for response in ends:
        assert nonce_cookie_cleared(response), response.headers["location"]
        assert response.headers["location"].startswith("/accounts")

    fake.accessible=set()
    unverified=await oauth_raw(client, claim, cookie=nonce)
    assert unverified.headers["location"] == "/accounts?connected=github_unverified" and nonce_cookie_cleared(unverified)

    fake.accessible={555}
    saved=await oauth_raw(client, claim, cookie=nonce)
    assert saved.headers["location"] == "/accounts?connected=github" and nonce_cookie_cleared(saved)
    cookie_line=[line for line in set_cookies(saved) if line.startswith(NONCE_COOKIE + "=")][0].lower()
    assert "httponly" in cookie_line and "samesite=lax" in cookie_line


# 진짜 쿠키 통으로 끝까지 - install-url -> /start -> Setup 레그 -> OAuth 레그. 중간에는 쿠키가 남고 끝나면 지워져서 같은 요청을 다시 보내도 안 된다
@pytest.mark.asyncio
async def test_github_full_flow_with_cookie_jar(client, monkeypatch):
    from features.accounts.models import Github_Installation, Connection

    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})
    c_id=(await client.post("/api/accounts/connections", json={"label": "a 블록"}, headers=auth_header(a))).json()["c_id"]

    url=(await client.get("/api/accounts/github/install-url", params={"c_id": c_id}, headers=auth_header(a))).json()["url"]
    started=await client.get(url, follow_redirects=False)
    state=parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    assert client.cookies.get(NONCE_COOKIE)

    # 명시적 Cookie 머리 없이 - 클라이언트 쿠키 통이 경로(/api/accounts/github)를 보고 알아서 싣는다
    first=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": state}, follow_redirects=False)
    claim=claim_state_of(first.headers["location"])
    assert client.cookies.get(NONCE_COOKIE)

    last_params={"code": USER_CODE, "state": claim}
    last=await client.get("/api/accounts/github/oauth-callback", params=last_params, follow_redirects=False)
    assert last.headers["location"] == "/accounts?connected=github"
    assert client.cookies.get(NONCE_COOKIE) is None

    async with AsyncSessionLocal() as db:
        installation=(await db.execute(select(Github_Installation))).scalars().one()
        assert installation.installation_id == 555 and installation.u_id == a
        assert (await db.get(Connection, c_id)).github_installation_id == installation.g_id

    # 흐름이 끝나 쿠키가 지워졌으니 같은 콜백을 다시 보내도 (code 만 새로) 저장·교환이 일어나지 않는다
    exchanged=len(fake.exchange_codes)
    again=await client.get("/api/accounts/github/oauth-callback", params={"code": "new-code", "state": claim}, follow_redirects=False)
    assert again.headers["location"] == ERROR
    assert len(fake.exchange_codes) == exchanged


# 흐름을 두 번 열면 쿠키는 하나라 나중 것이 이긴다 - 먼저 연 흐름은 github_error 이고 그 실패가 쿠키도 지운다 (안전한 쪽으로 닫힘, 다시 [계정 추가])
@pytest.mark.asyncio
async def test_github_second_start_replaces_first_flow(client, monkeypatch):
    a, _=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555})

    first_state, _=await install_start(client, auth_header(a))
    second_state, _=await install_start(client, auth_header(a))

    fresh=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": second_state}, follow_redirects=False)
    assert fresh.headers["location"].startswith(AUTHORIZE_URL) and client.cookies.get(NONCE_COOKIE)

    stale=await client.get("/api/accounts/github/callback", params={"installation_id": 555, "state": first_state}, follow_redirects=False)
    assert stale.headers["location"] == ERROR and nonce_cookie_cleared(stale)
    assert client.cookies.get(NONCE_COOKIE) is None
    assert fake.calls == 0 and await installations_count() == 0


# 끔 모드 - state 가 있으면 쿠키가 있어야 한다(없으면 github_error, 저장 없음). state 없는 콜백은 지금처럼. 끝나면 쿠키 지움
@pytest.mark.asyncio
async def test_github_off_mode_state_needs_cookie(client):
    from features.accounts.models import Github_Installation, Connection

    c_id=(await client.post("/api/accounts/connections", json={"label": "블록"})).json()["c_id"]
    state, nonce=await install_start(client, None, c_id)
    now=int(time.time())
    old_format=signed({"typ": "gh_state", "u": None, "c": c_id, "iat": now, "exp": now + 900})

    assert await setup_leg(client, state, 555, cookie=None) == ERROR
    assert await setup_leg(client, state, 555, cookie="wrong") == ERROR
    assert await setup_leg(client, old_format, 555, cookie=nonce) == ERROR
    assert await installations_count() == 0

    saved=await setup_raw(client, state, 555, cookie=nonce)
    assert saved.headers["location"] == "/accounts?connected=github" and nonce_cookie_cleared(saved)

    # state 없는 콜백(GitHub 쪽에서 바로 온 것)은 그대로 받는다
    assert await setup_leg(client, None, 556, cookie=None) == "/accounts?connected=github"

    async with AsyncSessionLocal() as db:
        installations=(await db.execute(select(Github_Installation).order_by(Github_Installation.installation_id))).scalars().all()
        assert [(x.installation_id, x.u_id) for x in installations] == [(555, None), (556, None)]
        assert (await db.get(Connection, c_id)).github_installation_id == installations[0].g_id


# nonce 가 확인된 뒤에도 기존 관문은 그대로 - 사용자가 그 사이 탈퇴했으면 github_error(교환 0번), 남의 설치는 github_taken(교환 0번), 설정 없으면 github_unverified
@pytest.mark.asyncio
async def test_github_existing_gates_still_apply_after_nonce(client, monkeypatch):
    from sqlalchemy import text

    a, b=await users_on(monkeypatch)
    fake=fake_github_oauth(monkeypatch, {555, 777})
    await accounts_make(b, 777, "b")

    state, nonce=await install_start(client, auth_header(a))
    assert await setup_leg(client, state, 777, cookie=nonce) == "/accounts?connected=github_taken"

    claim=claim_state_of(await setup_leg(client, state, 555, cookie=nonce))
    monkeypatch.setattr(settings, "github_app_client_secret", None)
    assert await oauth_leg(client, claim, cookie=nonce) == "/accounts?connected=github_unverified"
    monkeypatch.setattr(settings, "github_app_client_secret", CLIENT_SECRET)

    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET status='deleted' WHERE u_id=:u"), {"u": a})
        await db.commit()

    assert await oauth_leg(client, claim, cookie=nonce) == ERROR
    assert fake.calls == 0 and client.calls == []


# 비밀이 새지 않는다 - 티켓·nonce·state·claim 은 본문·로그·최종 주소에 없고, nonce 는 Set-Cookie 에만 있다
@pytest.mark.asyncio
async def test_github_flow_never_leaks_ticket_nonce_or_state(client, monkeypatch, caplog):
    a, _=await users_on(monkeypatch)
    fake_github_oauth(monkeypatch, {555})
    caplog.set_level("DEBUG")

    install=await client.get("/api/accounts/github/install-url", headers=auth_header(a))
    url=install.json()["url"]
    ticket=parse_qs(urlparse(url).query)["t"][0]

    started=await client.get(url, follow_redirects=False)
    nonce=started.cookies.get(NONCE_COOKIE)
    state=parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    NONCE_COOKIES[pyjwt.decode(state, options={"verify_signature": False})["nh"]]=nonce

    first=await setup_raw(client, state, 555, cookie=nonce)
    claim=claim_state_of(first.headers["location"])
    last=await oauth_raw(client, claim, cookie=nonce)
    wrong=await oauth_raw(client, claim, cookie="wrong-cookie-value")

    # 응답 본문·머리(Set-Cookie 제외)에 무엇이 있는지 - 본문은 모두 비어 있고, nonce 는 어디에도 없다
    def visible(response, *skip:str) -> str:
        return response.text + chr(10).join(value for name, value in response.headers.items() if name.lower() not in ("set-cookie", *skip))

    assert ticket in install.text and nonce not in install.text and state not in install.text
    assert started.content == first.content == last.content == wrong.content == b""

    assert nonce not in visible(started) and ticket not in visible(started) and claim not in visible(started)
    assert nonce not in visible(first) and ticket not in visible(first) and state not in visible(first)
    for response in (last, wrong):
        for value in (nonce, ticket, state, claim, CLIENT_SECRET, USER_CODE, USER_TOKEN, "wrong-cookie-value"):
            assert value not in visible(response), value

    # nonce 는 Set-Cookie 에만 있다
    assert nonce in "".join(set_cookies(started))

    server_log=chr(10).join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    for value in (nonce, ticket, state, claim, "wrong-cookie-value", CLIENT_SECRET, USER_CODE, USER_TOKEN):
        assert value not in server_log
