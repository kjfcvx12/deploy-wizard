import pytest

from shared.database import AsyncSessionLocal
from shared.settings import settings

from features.accounts.limiter import AWS_CONNECT_LIMITER, Aws_Connect_Limiter
from features.accounts.models import Aws_Account
from features.accounts.services import CFN_CROSS_ROLE_NAME

from auth_helpers import make_user, auth_header
from test_aws_quickcreate import aws, account_create, user_on, access_denied, Fake_Aws, USER_ACCOUNT  # noqa: F401


# 같은 AWS 계정 번호 안내 + 연결 시도 제한 (docs/api-spec.md) - AWS 는 가짜, 시계는 시험이 쥔다

OTHER_ACCOUNT="444444444444"


# 내 행을 직접 심는다 - 번호는 확인된 번호(aws_account_id)나 역할 ARN 으로만 알려진다
async def row_insert(u_id:int|None, label:str, status:str, number:str|None=None, role_number:str|None=None) -> int:
    from shared.secrets import encrypt_secret

    async with AsyncSessionLocal() as db:
        role_arn=f"arn:aws:iam::{role_number}:role/{CFN_CROSS_ROLE_NAME}" if role_number else None
        account=Aws_Account(u_id=u_id, label=label, status=status, aws_account_id=number, role_arn=role_arn, external_id_encrypted=encrypt_secret("ext-secret-value"))
        db.add(account)
        await db.commit()
        return account.a_id


async def lookup(aws:Fake_Aws, number, headers:dict|None=None):
    return await aws.client.post("/api/accounts/aws/lookup", json={"aws_account_id": number}, headers=headers or {})


# 내 확인된 연결이 있으면 이름·상태만 돌려준다 - 번호·ARN·ExternalId 는 응답에 없다
@pytest.mark.asyncio
async def test_lookup_returns_own_verified_account_without_secrets(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    a_id=await row_insert(u_id, "운영 계정", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)

    response=await lookup(aws, USER_ACCOUNT, auth_header(u_id))
    assert response.status_code == 200, response.text
    assert response.json() == {"existing": {"a_id": a_id, "label": "운영 계정", "status": "verified"}}
    assert USER_ACCOUNT not in response.text and "arn:aws" not in response.text and "ext-secret-value" not in response.text
    assert aws.assumed == []


# 번호가 비었어도 역할 ARN 이 있으면 (invalid 포함) 그 번호로 본다 - 아직 아무 번호도 모르는 pending 은 세지 않는다
@pytest.mark.asyncio
async def test_lookup_uses_role_arn_and_ignores_pending_rows(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    arn_only=await row_insert(u_id, "ARN 만", "invalid", number=None, role_number=OTHER_ACCOUNT)
    await row_insert(u_id, "대기", "pending")

    found=(await lookup(aws, OTHER_ACCOUNT, auth_header(u_id))).json()
    assert found["existing"] == {"a_id": arn_only, "label": "ARN 만", "status": "invalid"}
    assert (await lookup(aws, USER_ACCOUNT, auth_header(u_id))).json() == {"existing": None}


# 같은 번호의 행이 여럿이면 verified 를 먼저, 같으면 최신
@pytest.mark.asyncio
async def test_lookup_prefers_verified_then_newest(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    verified=await row_insert(u_id, "확인됨", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    await row_insert(u_id, "나중에 깨진 것", "invalid", number=None, role_number=USER_ACCOUNT)

    assert (await lookup(aws, USER_ACCOUNT, auth_header(u_id))).json()["existing"]["a_id"] == verified

    newest=await row_insert(u_id, "더 새 verified", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    assert (await lookup(aws, USER_ACCOUNT, auth_header(u_id))).json()["existing"]["a_id"] == newest


# 남의 번호는 드러나지 않는다 - 다른 사용자의 행에는 같은 번호가 있어도 "없음"
@pytest.mark.asyncio
async def test_lookup_never_reveals_other_users_account(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        owner=await make_user(db, "owner@example.com")
        other=await make_user(db, "other@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)
    await row_insert(owner, "남의 계정", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    await row_insert(None, "주인 없는 옛 행", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)

    response=await lookup(aws, USER_ACCOUNT, auth_header(other))
    assert response.status_code == 200
    assert response.json() == {"existing": None}
    assert "남의 계정" not in response.text and "옛 행" not in response.text


# 없는 번호는 existing null
@pytest.mark.asyncio
async def test_lookup_no_match_is_null(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    await row_insert(u_id, "다른 계정", "verified", number=OTHER_ACCOUNT, role_number=OTHER_ACCOUNT)

    response=await lookup(aws, USER_ACCOUNT, auth_header(u_id))
    assert response.status_code == 200 and response.json() == {"existing": None}


# 끔 모드 - 주인 없는 행(u_id None)끼리만 본다
@pytest.mark.asyncio
async def test_lookup_login_off_sees_only_ownerless_rows(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        someone=await make_user(db, "someone@example.com")
    mine=await row_insert(None, "내 개발 계정", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    await row_insert(someone, "주인 있는 행", "verified", number=OTHER_ACCOUNT, role_number=OTHER_ACCOUNT)

    assert (await lookup(aws, USER_ACCOUNT)).json() == {"existing": {"a_id": mine, "label": "내 개발 계정", "status": "verified"}}
    assert (await lookup(aws, OTHER_ACCOUNT)).json() == {"existing": None}


# 12자리 숫자가 아니면 422, 켬 모드에서 로그인이 없으면 401
@pytest.mark.asyncio
async def test_lookup_bad_number_is_422_and_unauthenticated_is_401(aws, monkeypatch):
    u_id=await user_on(monkeypatch)

    for bad in ("12345678901", "1234567890123", "12345678901a", "1234-5678-9012", " 33333333333", "٣٣٣٣٣٣٣٣٣٣٣٣", "333333333333\n", "", 333333333333, None):
        assert (await lookup(aws, bad, auth_header(u_id))).status_code == 422, bad

    assert (await aws.client.post("/api/accounts/aws/lookup", json={})).status_code == 401
    assert (await lookup(aws, USER_ACCOUNT)).status_code == 401
    assert (await lookup(aws, USER_ACCOUNT, {"Authorization": "Bearer nope"})).status_code == 401


# 한 행이 해독되지 않아도(평문 잔재·손상된 암호문) 조회는 500 이 아니라 그 행만 건너뛴다 - 오류 문구·값은 응답에 없다
@pytest.mark.asyncio
async def test_lookup_skips_undecryptable_rows_without_500(aws, monkeypatch):
    from sqlalchemy import text

    u_id=await user_on(monkeypatch)
    good=await row_insert(u_id, "정상 행", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    plain=await row_insert(u_id, "평문 잔재", "verified", number=OTHER_ACCOUNT, role_number=OTHER_ACCOUNT)
    broken=await row_insert(u_id, "손상 행", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)

    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE aws_accounts SET aws_account_id=:v WHERE a_id=:a"), {"v": "secret-plain-value", "a": plain})
        await db.execute(text("UPDATE aws_accounts SET role_arn=:v WHERE a_id=:a"), {"v": "gAAAAAnot-a-real-token", "a": broken})
        await db.commit()

    response=await lookup(aws, USER_ACCOUNT, auth_header(u_id))
    assert response.status_code == 200, response.text
    assert response.json()["existing"] == {"a_id": good, "label": "정상 행", "status": "verified"}
    assert "secret-plain-value" not in response.text and "해독" not in response.text and "Secret" not in response.text

    # 번호를 가진 행이 해독 불가뿐이면 그냥 없음
    nothing=await lookup(aws, OTHER_ACCOUNT, auth_header(u_id))
    assert nothing.status_code == 200 and nothing.json() == {"existing": None}


# 번호는 로그로 나가지 않는다
@pytest.mark.asyncio
async def test_lookup_does_not_log_the_number(aws, monkeypatch, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    u_id=await user_on(monkeypatch)
    await row_insert(u_id, "운영", "verified", number=USER_ACCOUNT, role_number=USER_ACCOUNT)
    await lookup(aws, USER_ACCOUNT, auth_header(u_id))

    assert USER_ACCOUNT not in caplog.text


# --- 연결 시도 제한 ---


# 시험이 흘려보내는 시계
class Fake_Clock:
    def __init__(self):
        self.now=1000.0

    def __call__(self) -> float:
        return self.now


async def connect(aws:Fake_Aws, a_id:int, number:str, headers:dict|None=None):
    return await aws.client.post(f"/api/accounts/aws/{a_id}/connect", json={"aws_account_id": number}, headers=headers or {})


def numbers(count:int) -> list[str]:
    return [f"{100000000000 + i}" for i in range(count)]


def throttling():
    from botocore.exceptions import ClientError

    return ClientError({"Error": {"Code": "Throttling", "Message": "Rate exceeded"}}, "AssumeRole")


# 서로 다른 번호 11번째는 429 - AWS(STS)를 부르지 않는다. 한국어 문구에 번호·ExternalId 는 없다
@pytest.mark.asyncio
async def test_connect_eleventh_distinct_number_is_429_without_sts_call(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, body=await account_create(aws, headers)
    aws.assume_error=access_denied()
    tried=numbers(11)

    for number in tried[:10]:
        assert (await connect(aws, a_id, number, headers)).status_code == 200

    assert len(aws.assumed) == 10
    response=await connect(aws, a_id, tried[10], headers)
    assert response.status_code == 429
    assert len(aws.assumed) == 10
    assert "분 뒤" in response.json()["detail"]
    assert tried[10] not in response.text and body["external_id"] not in response.text
    assert int(response.headers["retry-after"]) > 0


# 같은 번호를 몇 번이고 불러도(5초 폴링) 한 번으로 센다 - 제한에 걸리지 않고, 이미 받아들인 번호는 다 찬 뒤에도 계속 된다
@pytest.mark.asyncio
async def test_connect_same_number_repeated_never_counts_twice(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)
    aws.assume_error=access_denied()

    for _ in range(40):
        assert (await connect(aws, a_id, USER_ACCOUNT, headers)).status_code == 200

    for number in numbers(9):
        assert (await connect(aws, a_id, number, headers)).status_code == 200

    assert (await connect(aws, a_id, numbers(10)[9], headers)).status_code == 429
    assert (await connect(aws, a_id, USER_ACCOUNT, headers)).status_code == 200


# 제한은 사용자마다 따로 센다
@pytest.mark.asyncio
async def test_connect_limit_is_per_user(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        first=await make_user(db, "first@example.com")
        second=await make_user(db, "second@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)
    a_first, _=await account_create(aws, auth_header(first))
    a_second, _=await account_create(aws, auth_header(second))
    aws.assume_error=access_denied()

    for number in numbers(10):
        assert (await connect(aws, a_first, number, auth_header(first))).status_code == 200

    assert (await connect(aws, a_first, USER_ACCOUNT, auth_header(first))).status_code == 429
    assert (await connect(aws, a_second, USER_ACCOUNT, auth_header(second))).status_code == 200


# 창이 지나면 다시 된다 - 시계를 주입해 흘려보낸다
@pytest.mark.asyncio
async def test_connect_limit_window_expires_with_injected_clock(aws, monkeypatch):
    clock=Fake_Clock()
    monkeypatch.setattr(AWS_CONNECT_LIMITER, "clock", clock)
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)
    aws.assume_error=access_denied()
    tried=numbers(11)

    for number in tried[:10]:
        assert (await connect(aws, a_id, number, headers)).status_code == 200

    assert (await connect(aws, a_id, tried[10], headers)).status_code == 429

    clock.now+=3599
    blocked=await connect(aws, a_id, tried[10], headers)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["retry-after"]) <= 2

    clock.now+=2
    assert (await connect(aws, a_id, tried[10], headers)).status_code == 200


# 남의 a_id 는 제한을 쓰기 전에 404 - 남의 블록으로 내 시도를 소진시키지도, 존재를 드러내지도 않는다. 잘못된 번호(422)도 세지 않는다
@pytest.mark.asyncio
async def test_connect_limit_runs_after_ownership_404_and_validation(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        owner=await make_user(db, "owner@example.com")
        other=await make_user(db, "other@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)
    a_id, _=await account_create(aws, auth_header(owner))
    mine, _=await account_create(aws, auth_header(other))
    aws.assume_error=access_denied()
    aws.assumed.clear()

    for number in numbers(15):
        assert (await connect(aws, a_id, number, auth_header(other))).status_code == 404

    assert (await connect(aws, 99999, USER_ACCOUNT, auth_header(other))).status_code == 404
    assert (await connect(aws, mine, "12345", auth_header(other))).status_code == 422
    assert AWS_CONNECT_LIMITER.users == {}
    assert aws.assumed == []

    for number in numbers(10):
        assert (await connect(aws, mine, number, auth_header(other))).status_code == 200


# 일시 오류(503)·거절(400)도 AWS 를 불렀으니 시도로 센다 - 11번째는 막힌다
@pytest.mark.asyncio
async def test_connect_failed_attempts_count_toward_the_limit(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)
    aws.assume_error=throttling()

    for number in numbers(10):
        assert (await connect(aws, a_id, number, headers)).status_code == 503

    assert (await connect(aws, a_id, USER_ACCOUNT, headers)).status_code == 429


# 끔 모드는 사용자 None 하나로 센다
@pytest.mark.asyncio
async def test_connect_limit_login_off_counts_as_one_user(aws):
    a_id, _=await account_create(aws)
    aws.assume_error=access_denied()

    for number in numbers(10):
        assert (await connect(aws, a_id, number)).status_code == 200

    assert (await connect(aws, a_id, USER_ACCOUNT)).status_code == 429


# --- 역할 ARN 등록(PATCH)도 같은 제한 ---


async def patch_role(aws:Fake_Aws, a_id:int, number:str, headers:dict|None=None):
    return await aws.client.patch(f"/api/accounts/aws/{a_id}/role-arn", json={"role_arn": f"arn:aws:iam::{number}:role/{CFN_CROSS_ROLE_NAME}"}, headers=headers or {})


# PATCH 로 서로 다른 번호 11번째는 429 - STS 를 부르지 않고, 문구에 번호·ExternalId 는 없다
@pytest.mark.asyncio
async def test_patch_role_arn_eleventh_distinct_number_is_429_without_sts_call(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, body=await account_create(aws, headers)
    aws.assume_error=access_denied()
    tried=numbers(11)

    for number in tried[:10]:
        assert (await patch_role(aws, a_id, number, headers)).status_code == 400

    assert len(aws.assumed) == 10
    response=await patch_role(aws, a_id, tried[10], headers)
    assert response.status_code == 429
    assert len(aws.assumed) == 10
    assert "분 뒤" in response.json()["detail"]
    assert tried[10] not in response.text and body["external_id"] not in response.text
    assert int(response.headers["retry-after"]) > 0


# 같은 번호를 PATCH 로 되풀이해도 한 번으로 센다
@pytest.mark.asyncio
async def test_patch_role_arn_same_number_repeated_is_fine(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)
    aws.assume_error=access_denied()

    for _ in range(25):
        assert (await patch_role(aws, a_id, USER_ACCOUNT, headers)).status_code == 400

    for number in numbers(9):
        assert (await patch_role(aws, a_id, number, headers)).status_code == 400

    assert (await patch_role(aws, a_id, numbers(10)[9], headers)).status_code == 429
    assert (await patch_role(aws, a_id, USER_ACCOUNT, headers)).status_code == 400


# connect 와 PATCH 는 사용자별 같은 기록을 쓴다 - 한쪽으로 채우면 다른 쪽의 새 번호도 막히고, 이미 받아들인 번호는 어느 쪽이든 계속 된다
@pytest.mark.asyncio
async def test_patch_and_connect_share_one_counter(aws, monkeypatch):
    u_id=await user_on(monkeypatch)
    headers=auth_header(u_id)
    a_id, _=await account_create(aws, headers)
    aws.assume_error=access_denied()
    tried=numbers(12)

    for number in tried[:5]:
        assert (await connect(aws, a_id, number, headers)).status_code == 200

    for number in tried[5:10]:
        assert (await patch_role(aws, a_id, number, headers)).status_code == 400

    assert (await connect(aws, a_id, tried[10], headers)).status_code == 429
    assert (await patch_role(aws, a_id, tried[11], headers)).status_code == 429
    assert (await connect(aws, a_id, tried[7], headers)).status_code == 200
    assert (await patch_role(aws, a_id, tried[2], headers)).status_code == 400


# 남의 a_id 는 제한 전에 404 - 기록도 쓰지 않는다. ARN 모양이 아니면(번호를 못 꺼냄) 제한을 거치지 않고 예전 그대로
@pytest.mark.asyncio
async def test_patch_role_arn_ownership_404_first_and_malformed_arn_skips_limiter(aws, monkeypatch):
    async with AsyncSessionLocal() as db:
        owner=await make_user(db, "owner@example.com")
        other=await make_user(db, "other@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)
    a_id, _=await account_create(aws, auth_header(owner))
    mine, _=await account_create(aws, auth_header(other))
    aws.assume_error=access_denied()
    aws.assumed.clear()

    for number in numbers(15):
        assert (await patch_role(aws, a_id, number, auth_header(other))).status_code == 404

    assert (await patch_role(aws, 99999, USER_ACCOUNT, auth_header(other))).status_code == 404
    assert aws.assumed == [] and AWS_CONNECT_LIMITER.users == {}

    for bad in ("not-an-arn", "arn:aws:iam::12345:role/x", "arn:aws:iam::123456789012:user/x", "arn:aws:iam::12345678901a:role/x", "arn:aws:iam::123456789012:role/"):
        for _ in range(3):
            response=await aws.client.patch(f"/api/accounts/aws/{mine}/role-arn", json={"role_arn": bad}, headers=auth_header(other))
            assert response.status_code != 429, bad

    assert AWS_CONNECT_LIMITER.users == {}


# --- 제한기 단위: 메모리 상한 ---


# 번호는 사용자당 10개까지만 들고 있고, 창이 지난 번호는 부를 때 치운다
def test_limiter_keeps_at_most_ten_numbers_per_user_and_drops_expired():
    clock=Fake_Clock()
    limiter=Aws_Connect_Limiter(clock=clock)

    for number in numbers(10):
        assert limiter.limiter_attempt_allow(1, number) == 0

    for number in numbers(50)[10:]:
        assert limiter.limiter_attempt_allow(1, number) > 0

    assert len(limiter.users[1]) == 10

    clock.now+=3600
    assert limiter.limiter_attempt_allow(1, USER_ACCOUNT) == 0
    assert list(limiter.users[1]) == [USER_ACCOUNT]


# 사용자 수에도 상한이 있다 - 넘치면 창이 지난 사용자부터, 그래도 넘치면 가장 오래 안 쓴 사용자부터 버린다
def test_limiter_user_count_is_bounded(monkeypatch):
    clock=Fake_Clock()
    monkeypatch.setattr(Aws_Connect_Limiter, "MAX_USERS", 5)
    limiter=Aws_Connect_Limiter(clock=clock)

    for u_id in range(1, 6):
        limiter.limiter_attempt_allow(u_id, USER_ACCOUNT)

    clock.now+=3600
    limiter.limiter_attempt_allow(6, USER_ACCOUNT)
    assert list(limiter.users) == [6]

    for u_id in range(7, 20):
        limiter.limiter_attempt_allow(u_id, USER_ACCOUNT)

    assert len(limiter.users) == 5
    assert list(limiter.users) == [15, 16, 17, 18, 19]


# 거절한 시도는 기록하지 않는다 - 거절만 반복해도 창이 밀리지 않는다
def test_limiter_rejected_attempts_do_not_extend_the_window():
    clock=Fake_Clock()
    limiter=Aws_Connect_Limiter(clock=clock)

    for number in numbers(10):
        limiter.limiter_attempt_allow(1, number)

    clock.now+=1800
    assert limiter.limiter_attempt_allow(1, USER_ACCOUNT) == 1800
    clock.now+=1800
    assert limiter.limiter_attempt_allow(1, USER_ACCOUNT) == 0
