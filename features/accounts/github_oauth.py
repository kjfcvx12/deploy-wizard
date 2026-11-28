from urllib.parse import urlencode

import httpx

from shared.settings import settings


# GitHub 사용자 인증(웹 애플리케이션 흐름) - 주소·인자는 docs/github-notes.md G3·G4·G5·G10 의 "확인됨"만 쓴다
GITHUB_AUTHORIZE_URL="https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL="https://github.com/login/oauth/access_token"
GITHUB_INSTALLATIONS_URL="https://api.github.com/user/installations"
GITHUB_APP_TOKEN_URL="https://api.github.com/applications/{client_id}/token"
GITHUB_OAUTH_TIMEOUT_SECONDS=10
GITHUB_INSTALLATIONS_PER_PAGE=100
GITHUB_INSTALLATIONS_MAX_PAGES=10

# 이유 코드별 고정 문구 - 응답 본문·토큰·code 는 절대 싣지 않는다 (Hard rule 6)
GITHUB_OAUTH_MESSAGES={
    "exchange_failed": "GitHub 사용자 인증을 확인하지 못했습니다",
    "list_failed": "GitHub 설치 목록을 확인하지 못했습니다",
    "not_configured": "GitHub 사용자 인증이 설정되지 않았습니다 (GITHUB_APP_CLIENT_ID·GITHUB_APP_CLIENT_SECRET 확인)",
}


# GitHub 사용자 인증 실패 - reason 은 exchange_failed|list_failed|not_configured
class Github_Oauth_Error(Exception):

    # 이유 코드로 고정 한국어 문구를 만든다
    def __init__(self, reason:str):
        super().__init__(GITHUB_OAUTH_MESSAGES.get(reason, GITHUB_OAUTH_MESSAGES["exchange_failed"]))
        self.reason=reason


# GitHub 사용자 인증(authorize 주소·코드 교환·설치 목록·토큰 폐기) 묶음
class Github_Oauth:

    # 설정이 갖춰졌는지 확인 - 아니면 not_configured
    @staticmethod
    def github_oauth_require_ready() -> None:
        if not settings.github_oauth_ready:
            raise Github_Oauth_Error("not_configured")

    # GitHub 로 보낼 authorize 주소 - client_id·state(·redirect_uri) 만 싣고 secret 은 넣지 않는다 (G10a)
    @staticmethod
    def github_oauth_authorize_url(state:str) -> str:
        Github_Oauth.github_oauth_require_ready()
        params={"client_id": settings.github_app_client_id, "state": state}
        if settings.github_app_oauth_redirect_uri:
            params["redirect_uri"]=settings.github_app_oauth_redirect_uri
        return f"{GITHUB_AUTHORIZE_URL}?{urlencode(params)}"

    # code → 사용자 토큰 (한 번만 보낸다, 재시도 없음 - G3f). HTTP 상태보다 본문 error 를 먼저 본다 (G3d)
    @staticmethod
    async def github_oauth_exchange_code(code:str, transport:httpx.AsyncBaseTransport | None=None) -> str:
        Github_Oauth.github_oauth_require_ready()
        body={"client_id": settings.github_app_client_id, "client_secret": settings.github_app_client_secret, "code": code}
        if settings.github_app_oauth_redirect_uri:
            body["redirect_uri"]=settings.github_app_oauth_redirect_uri
        failed=False
        try:
            async with httpx.AsyncClient(transport=transport, timeout=GITHUB_OAUTH_TIMEOUT_SECONDS) as client:
                response=await client.post(GITHUB_TOKEN_URL, data=body, headers={"Accept": "application/json"})
            data=response.json()
        except Exception:
            failed=True
        # except 밖에서 올린다 - __context__ 에 httpx 오류(요청 본문의 secret·code)가 남지 않게
        if failed:
            raise Github_Oauth_Error("exchange_failed")

        if not isinstance(data, dict) or data.get("error") or response.status_code >= 400:
            raise Github_Oauth_Error("exchange_failed")
        token=data.get("access_token")
        if not isinstance(token, str) or not token:
            raise Github_Oauth_Error("exchange_failed")
        return token

    # 사용자가 접근할 수 있는 이 앱의 설치 id 모음 - 100개씩 최대 10쪽 (G4a)
    @staticmethod
    async def github_oauth_installation_ids(token:str, transport:httpx.AsyncBaseTransport | None=None) -> set[int]:
        ids:set[int]=set()
        seen=0
        failed=False
        try:
            async with httpx.AsyncClient(transport=transport, timeout=GITHUB_OAUTH_TIMEOUT_SECONDS) as client:
                for page in range(1, GITHUB_INSTALLATIONS_MAX_PAGES + 1):
                    response=await client.get(
                        GITHUB_INSTALLATIONS_URL,
                        params={"per_page": GITHUB_INSTALLATIONS_PER_PAGE, "page": page},
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    )
                    if response.status_code >= 400:
                        raise ValueError("status")
                    data=response.json()
                    items=data["installations"]
                    total=data["total_count"]
                    if not isinstance(items, list) or not isinstance(total, int):
                        raise ValueError("shape")
                    for item in items:
                        ids.add(int(item["id"]))
                    seen+=len(items)
                    if len(items) < GITHUB_INSTALLATIONS_PER_PAGE or seen >= total:
                        break
        except Exception:
            failed=True
        # except 밖에서 올린다 - __context__ 에 httpx 오류(Bearer 토큰이 든 요청)가 남지 않게
        if failed:
            raise Github_Oauth_Error("list_failed")
        return ids

    # 사용자 토큰 폐기 - Basic 인증, 본문 access_token (G5). 실패해도 예외를 내지 않는다
    @staticmethod
    async def github_oauth_revoke(token:str, transport:httpx.AsyncBaseTransport | None=None) -> None:
        if not settings.github_oauth_ready:
            return None
        try:
            async with httpx.AsyncClient(transport=transport, timeout=GITHUB_OAUTH_TIMEOUT_SECONDS) as client:
                await client.request(
                    "DELETE",
                    GITHUB_APP_TOKEN_URL.format(client_id=settings.github_app_client_id),
                    auth=(settings.github_app_client_id, settings.github_app_client_secret),
                    json={"access_token": token},
                )
        except Exception:
            return None
        return None
