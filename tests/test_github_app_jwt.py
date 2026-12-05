import time

import httpx
import pytest

from features.accounts import services as accounts_services
from features.accounts.services import Github_Service


# 앱 JWT 의 exp 는 GitHub 한도(10분)보다 여유 있게 짧아야 한다 - 딱 600초면 시계가 조금만 빨라도 401
def test_github_app_jwt_exp_leaves_margin(monkeypatch):
    captured={}
    monkeypatch.setattr(accounts_services.jwt, "encode", lambda payload, key, algorithm: captured.update(payload) or "jwt")
    now=int(time.time())
    Github_Service.services_github_app_jwt()
    assert captured["iat"] <= now - 60
    assert captured["exp"] - now <= 540


# 설치 토큰 실패 문구에 GitHub 응답 코드가 붙는다 - 401·403·404 를 구분해야 원인을 찾는다
@pytest.mark.asyncio
async def test_github_installation_token_error_has_status(monkeypatch):
    monkeypatch.setattr(Github_Service, "services_github_app_jwt", staticmethod(lambda: "jwt"))
    transport=httpx.MockTransport(lambda request: httpx.Response(401, json={"message": "bad"}))
    real_client=httpx.AsyncClient
    monkeypatch.setattr(accounts_services.httpx, "AsyncClient", lambda *a, **k: real_client(transport=transport))

    with pytest.raises(ValueError) as e:
        await Github_Service.services_github_installation_token(1)

    assert "GitHub 응답 401" in str(e.value)
