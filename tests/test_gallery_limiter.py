import inspect

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from starlette.requests import Request

from shared.database import AsyncSessionLocal
from shared.settings import settings

from auth_helpers import make_user
from gallery_helpers import db_reset, deploy_make, listing_make


# M11 Task 4 - 공개 GET 상한 (IP당 분당 60회, 메모리) 과 클라이언트 키


# 흐르는 가짜 시계 - ["now"] 를 바꾸면 시간이 간다
class Fake_Clock:
    def __init__(self, now:float=1000.0):
        self.now=now

    def __call__(self) -> float:
        return self.now


@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 요청 하나 흉내 - 직접 주소와 헤더만 있다
def request_make(host:str|None="9.9.9.9", headers:dict[str, str]|None=None) -> Request:
    scope={"type": "http", "headers": [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()],
           "client": (host, 1234) if host is not None else None}
    return Request(scope)


# 60초에 60번까지 허락하고 61번째는 남은 초를 돌려준다
def test_limiter_blocks_after_limit_and_reports_wait():
    from features.gallery.limiter import Gallery_Public_Limiter

    clock=Fake_Clock()
    limiter=Gallery_Public_Limiter(clock=clock)

    for _ in range(60):
        assert limiter.limiter_allow("1.1.1.1") == 0

    wait=limiter.limiter_allow("1.1.1.1")
    assert 1 <= wait <= 60
    # 거절한 시도는 세지 않는다 - 다른 키는 영향이 없다
    assert limiter.limiter_allow("2.2.2.2") == 0


# 창이 지나면 풀린다 (가짜 시계) - 남은 초만큼 지나면 다시 허락
def test_limiter_window_expires():
    from features.gallery.limiter import Gallery_Public_Limiter

    clock=Fake_Clock()
    limiter=Gallery_Public_Limiter(clock=clock)

    for _ in range(60):
        assert limiter.limiter_allow("k") == 0

    wait=limiter.limiter_allow("k")
    assert wait > 0

    clock.now+=wait - 1
    assert limiter.limiter_allow("k") > 0

    clock.now+=1
    assert limiter.limiter_allow("k") == 0


# 창은 미끄러진다 - 일부만 지나면 지난 만큼만 풀린다
def test_limiter_window_slides():
    from features.gallery.limiter import Gallery_Public_Limiter

    clock=Fake_Clock()
    limiter=Gallery_Public_Limiter(clock=clock)

    for _ in range(30):
        assert limiter.limiter_allow("k") == 0

    clock.now+=30

    for _ in range(30):
        assert limiter.limiter_allow("k") == 0

    assert limiter.limiter_allow("k") > 0
    clock.now+=31
    # 앞의 30번은 창을 벗어났고 뒤의 30번은 남아 있다
    for _ in range(30):
        assert limiter.limiter_allow("k") == 0
    assert limiter.limiter_allow("k") > 0


# 키 수 상한 - 넘치면 가장 오래 안 쓴 키부터 버린다 (버려진 키는 새로 시작)
def test_limiter_evicts_oldest_key_at_cap(monkeypatch):
    from features.gallery.limiter import Gallery_Public_Limiter

    clock=Fake_Clock()
    limiter=Gallery_Public_Limiter(clock=clock)
    monkeypatch.setattr(limiter, "MAX_KEYS", 2)

    for _ in range(60):
        assert limiter.limiter_allow("a") == 0
    assert limiter.limiter_allow("a") > 0

    assert limiter.limiter_allow("b") == 0
    assert limiter.limiter_allow("c") == 0
    assert len(limiter.keys) == 2 and "a" not in limiter.keys

    # a 는 버려졌으니 다시 허락된다
    assert limiter.limiter_allow("a") == 0
    assert len(limiter.keys) == 2


# 창이 지난 키는 먼저 치운다 - 쓰던 키를 밀어내지 않는다
def test_limiter_drops_expired_keys_before_live_ones(monkeypatch):
    from features.gallery.limiter import Gallery_Public_Limiter

    clock=Fake_Clock()
    limiter=Gallery_Public_Limiter(clock=clock)
    monkeypatch.setattr(limiter, "MAX_KEYS", 2)

    assert limiter.limiter_allow("old") == 0
    clock.now+=100
    assert limiter.limiter_allow("live") == 0
    assert limiter.limiter_allow("new") == 0
    assert set(limiter.keys) == {"live", "new"}


# 모두 비우기
def test_limiter_reset():
    from features.gallery.limiter import Gallery_Public_Limiter

    limiter=Gallery_Public_Limiter(clock=Fake_Clock())
    limiter.limiter_allow("k")
    limiter.limiter_reset()
    assert len(limiter.keys) == 0


# 기본으로는 전달 헤더를 믿지 않는다 - 직접 연결 주소만
def test_client_key_ignores_forwarded_header_by_default(monkeypatch):
    from features.gallery.services import Gallery_Service

    monkeypatch.setattr(settings, "trusted_proxy_header", "")
    request=request_make("9.9.9.9", {"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
    assert Gallery_Service.services_gallery_client_key(request) == "9.9.9.9"


# 설정한 헤더가 있으면 그 헤더의 첫 쉼표 앞 값 (공백은 뗀다)
def test_client_key_uses_configured_header_first_value(monkeypatch):
    from features.gallery.services import Gallery_Service

    monkeypatch.setattr(settings, "trusted_proxy_header", "X-Forwarded-For")
    request=request_make("9.9.9.9", {"X-Forwarded-For": " 1.2.3.4 , 5.6.7.8"})
    assert Gallery_Service.services_gallery_client_key(request) == "1.2.3.4"


# 설정했어도 헤더가 없으면 직접 주소, 직접 주소도 없으면 고정 문자열
def test_client_key_falls_back_to_direct_address(monkeypatch):
    from features.gallery.services import Gallery_Service

    monkeypatch.setattr(settings, "trusted_proxy_header", "X-Forwarded-For")
    assert Gallery_Service.services_gallery_client_key(request_make("9.9.9.9")) == "9.9.9.9"
    assert Gallery_Service.services_gallery_client_key(request_make(None)) == "unknown"
    # 헤더가 비어 있어도 직접 주소
    assert Gallery_Service.services_gallery_client_key(request_make("9.9.9.9", {"X-Forwarded-For": "  "})) == "9.9.9.9"


# 전달 헤더에서 꺼낸 키는 64자까지만 쓴다 (메모리 상한)
def test_client_key_truncated_to_64_chars(monkeypatch):
    from features.gallery.services import Gallery_Service

    monkeypatch.setattr(settings, "trusted_proxy_header", "X-Forwarded-For")
    request=request_make("9.9.9.9", {"X-Forwarded-For": "a" * 500 + ", 5.6.7.8"})
    assert Gallery_Service.services_gallery_client_key(request) == "a" * 64


# 공개 GET 상한 의존성은 코루틴이어야 한다 - 동기 def 면 스레드풀에서 돌아 공유 기록을 잠금 없이 동시에 바꾼다
def test_public_limit_dependency_is_coroutine():
    from features.gallery.services import Gallery_Service

    assert inspect.iscoroutinefunction(Gallery_Service.services_gallery_public_limit)


# 목록 GET 이 한도를 넘으면 429 + Retry-After + 한국어
@pytest.mark.asyncio
async def test_list_get_429_with_retry_after(client, monkeypatch):
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    clock=Fake_Clock()
    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "clock", clock)
    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "MAX_REQUESTS", 3)

    for _ in range(3):
        assert (await client.get("/api/gallery")).status_code == 200

    response=await client.get("/api/gallery")
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1
    assert "요청" in response.json()["detail"] and str(response.headers["retry-after"]) in response.json()["detail"]

    # 창이 지나면 다시 열린다
    clock.now+=int(response.headers["retry-after"])
    assert (await client.get("/api/gallery")).status_code == 200


# 상세 GET 도 같은 한도를 센다 (목록과 한 몫)
@pytest.mark.asyncio
async def test_detail_get_shares_limit_and_returns_429(client, monkeypatch):
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    async with AsyncSessionLocal() as db:
        a=await make_user(db, "a@example.com")

    d_id=await deploy_make(a)
    g_l_id=await listing_make(d_id, a)

    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "clock", Fake_Clock())
    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "MAX_REQUESTS", 2)

    assert (await client.get(f"/api/gallery/{g_l_id}")).status_code == 200
    assert (await client.get("/api/gallery")).status_code == 200

    response=await client.get(f"/api/gallery/{g_l_id}")
    assert response.status_code == 429 and "retry-after" in response.headers


# 전달 헤더를 켜면 주소마다 따로 센다 - 헤더를 꺼 두면 헤더를 바꿔도 한 몫
@pytest.mark.asyncio
async def test_limit_counts_per_client_key(client, monkeypatch):
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "clock", Fake_Clock())
    monkeypatch.setattr(GALLERY_PUBLIC_LIMITER, "MAX_REQUESTS", 1)

    # 기본(꺼짐): 헤더를 바꿔도 같은 직접 주소라 두 번째는 막힌다
    assert (await client.get("/api/gallery", headers={"X-Forwarded-For": "1.1.1.1"})).status_code == 200
    assert (await client.get("/api/gallery", headers={"X-Forwarded-For": "2.2.2.2"})).status_code == 429

    GALLERY_PUBLIC_LIMITER.limiter_reset()
    monkeypatch.setattr(settings, "trusted_proxy_header", "X-Forwarded-For")
    assert (await client.get("/api/gallery", headers={"X-Forwarded-For": "1.1.1.1"})).status_code == 200
    assert (await client.get("/api/gallery", headers={"X-Forwarded-For": "2.2.2.2"})).status_code == 200
    assert (await client.get("/api/gallery", headers={"X-Forwarded-For": "1.1.1.1, 9.9.9.9"})).status_code == 429


# 시험 사이에 한도가 새지 않는다 - 앞 시험이 한도를 다 쓰고 끝나도 다음 시험은 새로 시작 (conftest 의 자동 초기화)
@pytest.mark.asyncio
async def test_limiter_state_does_not_leak_between_tests_a(client):
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    assert len(GALLERY_PUBLIC_LIMITER.keys) == 0
    for _ in range(61):
        await client.get("/api/gallery")
    assert len(GALLERY_PUBLIC_LIMITER.keys) == 1


@pytest.mark.asyncio
async def test_limiter_state_does_not_leak_between_tests_b(client):
    from features.gallery.limiter import GALLERY_PUBLIC_LIMITER

    assert len(GALLERY_PUBLIC_LIMITER.keys) == 0
    assert (await client.get("/api/gallery")).status_code == 200
