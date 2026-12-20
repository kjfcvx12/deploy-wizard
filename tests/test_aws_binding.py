import re
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, text

from shared.database import Base, async_engine, AsyncSessionLocal
from shared.settings import settings

from features.accounts import services as accounts_module
from features.accounts.services import (Aws_Account_Service, Aws_Binding_Error, AWS_BINDING_SERVER, AWS_BINDING_ACCOUNT,
                                        MESSAGE_AWS_UNLINKED, MESSAGE_SERVER_AWS_DENIED, OPERATOR_HINT_SERVER_AWS)
from features.deploys.pipeline import Deploy_Pipeline

from auth_helpers import make_user


# 보안 관문 계획 Task 4 - 배포의 AWS 묶음(aws_binding)과 세션 판정 함수. AWS·파이프라인은 가짜, 어느 쪽 세션이 불렸는지만 적는다

ROLE_ARN="arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole"


@pytest_asyncio.fixture
async def env(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", False)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    calls=[]

    def fake_server_session():
        calls.append("server")
        return "SERVER_SESSION"

    def fake_assume(role_arn, external_id):
        calls.append("assume")
        return "ASSUMED_SESSION"

    def fake_start(d_id, start_step=None):
        calls.append("pipeline")
        return True

    monkeypatch.setattr(accounts_module, "get_aws_session", fake_server_session)
    monkeypatch.setattr(accounts_module, "get_assumed_session", fake_assume)
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(fake_start))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.calls=calls
        yield client


# 사용자 만들기 - 서버 계정 허락 플래그는 allowed 일 때만 켠다
async def user_make(email:str, allowed:bool=False) -> int:
    async with AsyncSessionLocal() as db:
        u_id=await make_user(db, email)
        if allowed:
            await db.execute(text("UPDATE users SET server_aws_allowed=1 WHERE u_id=:u"), {"u": u_id})
            await db.commit()
        return u_id


# 역할 등록이 끝난 AWS 계정 하나 - 반환: a_id
async def account_make(u_id:int|None=None) -> int:
    from features.accounts.models import Aws_Account
    from shared.secrets import encrypt_secret

    async with AsyncSessionLocal() as db:
        account=Aws_Account(label="mine", external_id_encrypted=encrypt_secret("ext"), u_id=u_id, role_arn=ROLE_ARN,
                            aws_account_id="222222222222", status="verified")
        db.add(account)
        await db.commit()
        return account.a_id


# 판정 함수 한 번 호출
async def session_for(aws_account_id, aws_binding, u_id, cleanup:bool=False):
    async with AsyncSessionLocal() as db:
        return await Aws_Account_Service.services_aws_account_session_for_deploy(db, aws_account_id, aws_binding, u_id, cleanup)


# 끔 모드는 지금과 똑같다 - 연결 없는 (없음, account/server/NULL) 모두 서버 세션, 예외 없음
@pytest.mark.asyncio
async def test_binding_off_mode_unchanged(env):
    for binding in (AWS_BINDING_ACCOUNT, AWS_BINDING_SERVER, None):
        for cleanup in (False, True):
            assert await session_for(None, binding, None, cleanup) == "SERVER_SESSION"

    async with AsyncSessionLocal() as db:
        await Aws_Account_Service.services_aws_account_binding_check(db, None, AWS_BINDING_ACCOUNT, 7)

    assert env.calls == ["server"] * 6


# 켬 모드에서 연결이 끊긴 배포는 항상 실패 - 정리(cleanup)여도, 서버 허락이 있는 사용자여도. 서버 세션은 한 번도 안 부른다
@pytest.mark.asyncio
async def test_binding_unlinked_fails_closed_on_mode(env, monkeypatch):
    allowed=await user_make("allowed@example.com", allowed=True)
    other=await user_make("other@example.com")
    monkeypatch.setattr(settings, "auth_enabled", True)

    for u_id in (allowed, other, None):
        for cleanup in (False, True):
            with pytest.raises(Aws_Binding_Error) as raised:
                await session_for(None, AWS_BINDING_ACCOUNT, u_id, cleanup)
            assert str(raised.value) == MESSAGE_AWS_UNLINKED and "연결이 해제됐습니다" in str(raised.value)
            assert isinstance(raised.value, ValueError)

    assert env.calls == []


# 거절 문구는 서버 운영자가 할 일(허락 명령)을 알려 준다 (최종 수정 m5)
def test_server_aws_denied_message_hides_operator_command():
    # 사용자에게 보이는 문장에는 운영자 명령이 없고, 그 안내는 서버 로그용 상수에 있다
    assert "python" not in MESSAGE_SERVER_AWS_DENIED and "scripts/" not in MESSAGE_SERVER_AWS_DENIED
    assert "server-aws --email" in OPERATOR_HINT_SERVER_AWS and "--allow --yes" in OPERATOR_HINT_SERVER_AWS
    assert "AWS 계정을 연결한 블록을 골라 주세요" in MESSAGE_SERVER_AWS_DENIED


# 켬 모드에서 서버 계정은 허락 플래그가 있는 사용자만 - 플래그 거짓은 거절, 참이면 서버 세션. binding NULL 도 같다. 없는 사용자·탈퇴한 사용자는 거절
@pytest.mark.asyncio
async def test_binding_server_requires_flag_on_mode(env, monkeypatch):
    allowed=await user_make("allowed@example.com", allowed=True)
    other=await user_make("other@example.com")
    gone=await user_make("gone@example.com", allowed=True)
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE users SET status='deleted' WHERE u_id=:u"), {"u": gone})
        await db.commit()
    monkeypatch.setattr(settings, "auth_enabled", True)

    for binding in (AWS_BINDING_SERVER, None):
        with pytest.raises(Aws_Binding_Error) as raised:
            await session_for(None, binding, other)
        assert str(raised.value) == MESSAGE_SERVER_AWS_DENIED

        for denied in (gone, allowed + gone + 1000):
            with pytest.raises(Aws_Binding_Error):
                await session_for(None, binding, denied)

        assert await session_for(None, binding, allowed) == "SERVER_SESSION"

    assert env.calls == ["server", "server"]

    async with AsyncSessionLocal() as db:
        from features.auth.services import Auth_Service
        assert await Auth_Service.services_auth_server_aws_allowed(db, allowed) is True
        assert await Auth_Service.services_auth_server_aws_allowed(db, other) is False
        assert await Auth_Service.services_auth_server_aws_allowed(db, gone) is False
        assert await Aws_Account_Service.services_aws_account_server_allowed(db, allowed) is True
        assert await Aws_Account_Service.services_aws_account_server_allowed(db, None) is False


# 주인 없는 행(u_id NULL)은 켬 모드에서 만들기·갱신(cleanup 거짓)은 거절, 요금을 줄이는 정리(cleanup 참)만 통과
@pytest.mark.asyncio
async def test_binding_ownerless_denied_except_cleanup(env, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)

    for binding in (AWS_BINDING_SERVER, None):
        with pytest.raises(Aws_Binding_Error) as raised:
            await session_for(None, binding, None)
        assert str(raised.value) == MESSAGE_SERVER_AWS_DENIED

        assert await session_for(None, binding, None, cleanup=True) == "SERVER_SESSION"

    # 허락 없는 사용자의 서버 계정 배포도 정리(멈춤·삭제)는 된다 - 서버 계정에 떠 있는 것은 서버 계정에서만 내릴 수 있다
    other=await user_make("other@example.com")
    assert await session_for(None, AWS_BINDING_SERVER, other, cleanup=True) == "SERVER_SESSION"
    assert env.calls == ["server", "server", "server"]


# 연결된 계정이 있으면 두 모드 모두 위임 세션 - 서버 세션은 0번 (binding 이 무엇이든)
@pytest.mark.asyncio
async def test_binding_linked_uses_assumed(env, monkeypatch):
    other=await user_make("other@example.com")
    a_id=await account_make(other)

    for on in (False, True):
        monkeypatch.setattr(settings, "auth_enabled", on)
        for binding in (AWS_BINDING_ACCOUNT, AWS_BINDING_SERVER, None):
            for u_id in (other, None):
                assert await session_for(a_id, binding, u_id) == "ASSUMED_SESSION"

    assert env.calls == ["assume"] * 12


# 계정 연결을 떼면 binding 이 account 로 남는다 - NULL 이던 옛 행도, 계정 하나·여러 계정 모두
@pytest.mark.asyncio
async def test_unlink_marks_account_binding(env):
    from features.deploys.models import Deploy
    from features.deploys.services import Deploy_Service

    one=await account_make()
    two=await account_make()
    keep=await account_make()

    async with AsyncSessionLocal() as db:
        rows=[Deploy(repo_url="https://github.com/o/r", status="stopped", aws_account_id=one),
              Deploy(repo_url="https://github.com/o/r", status="stopped", aws_account_id=two, aws_binding=AWS_BINDING_ACCOUNT),
              Deploy(repo_url="https://github.com/o/r", status="stopped", aws_account_id=keep, aws_binding=None),
              Deploy(repo_url="https://github.com/o/r", status="stopped", aws_account_id=None, aws_binding=AWS_BINDING_SERVER)]
        db.add_all(rows)
        await db.commit()

        assert await Deploy_Service.services_deploy_unlink_aws_account(db, one) == 1
        assert await Deploy_Service.services_deploy_unlink_aws_accounts(db, [two]) == 1
        await db.commit()

    async with AsyncSessionLocal() as db:
        got=[(row.aws_account_id, row.aws_binding) for row in (await db.execute(select(Deploy).order_by(Deploy.d_id))).scalars().all()]

    assert got == [(None, AWS_BINDING_ACCOUNT), (None, AWS_BINDING_ACCOUNT), (keep, None), (None, AWS_BINDING_SERVER)]


# 끔 모드 API 로 만들면 연결 없음은 server, 연결 있음은 account. 응답에도 값이 실린다
@pytest.mark.asyncio
async def test_deploy_create_sets_binding(env):
    from features.deploys.models import Deploy

    a_id=await account_make()

    plain=await env.post("/api/deploys", json={"repo_url": "https://github.com/o/r"})
    linked=await env.post("/api/deploys", json={"repo_url": "https://github.com/o/r", "aws_account_id": a_id})
    assert plain.status_code == 201 and linked.status_code == 201, (plain.text, linked.text)

    async with AsyncSessionLocal() as db:
        assert (await db.get(Deploy, plain.json()["d_id"])).aws_binding == AWS_BINDING_SERVER
        assert (await db.get(Deploy, linked.json()["d_id"])).aws_binding == AWS_BINDING_ACCOUNT

    assert plain.json()["aws_binding"] == AWS_BINDING_SERVER and linked.json()["aws_binding"] == AWS_BINDING_ACCOUNT
    assert env.calls == ["pipeline", "pipeline"]


# 세션 판정은 build_session 을 바꾸지 않는다 - 계정 화면·session_end 의 "개발 계정" 점검용 함수는 켬 모드에서도 그대로
@pytest.mark.asyncio
async def test_binding_build_session_unchanged(env, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)

    async with AsyncSessionLocal() as db:
        assert await Aws_Account_Service.services_aws_account_build_session(db, None) == "SERVER_SESSION"

    assert env.calls == ["server"]


# 구조 시험 - features/ 에서 배포의 세션은 판정 함수(서비스 services_deploy_session)로만 만든다. 서버 세션·위임 세션·boto3 세션을 직접 만드는 곳은 accounts/services.py 뿐이다
# 호출 모양이 아니라 이름 참조를 본다 (import ... as 별칭, fn=X.method 로 옮겨 담기, boto3.session.Session, from boto3 import session, c=boto3.client 별칭도 잡힌다)
# 잡지 못하는 것: getattr(module, "client") 같은 문자열 이름, importlib.import_module("boto3"), 그 반환값을 거친 호출 - 실수를 막는 장치이지 악의적 우회까지 막는 증명은 아니다
SESSION_ONLY_ACCOUNTS=("get_aws_session", "get_assumed_session", "services_aws_account_build_session")
SESSION_FOR_DEPLOY_USERS=("accounts/services.py", "deploys/services.py")
BOTO3_BUILDERS=("Session", "client", "resource", "setup_default_session", "get_session")
AWS_SDK_ROOTS=("boto3", "botocore")


# 한 파일에서 금지된 이름 참조를 모은다 - 이름·속성·import 이름·boto3(botocore) 별칭과 session 모듈 별칭 (타입 표기 안의 boto3.Session 은 제외)
def find_session_violations(source:str, name:str) -> list[str]:
    import ast
    tree=ast.parse(source)
    found=[]
    sdk_names=set()
    session_modules=set()
    annotation_ids=set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root, _, rest=alias.name.partition(".")
                if root in AWS_SDK_ROOTS and not rest:
                    sdk_names.add(alias.asname or alias.name)
                elif root in AWS_SDK_ROOTS and rest == "session":
                    if alias.asname:
                        session_modules.add(alias.asname)
                    else:
                        sdk_names.add(root)
        elif isinstance(node, ast.ImportFrom) and node.module in AWS_SDK_ROOTS:
            session_modules|={alias.asname or alias.name for alias in node.names if alias.name == "session"}
        for annotated in ([node.annotation] if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation else []) + ([node.returns] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns else []):
            annotation_ids|={id(child) for child in ast.walk(annotated)}

    for node in ast.walk(tree):
        referenced=[]
        if isinstance(node, ast.Name):
            referenced=[node.id]
        elif isinstance(node, ast.Attribute):
            referenced=[node.attr]
        elif isinstance(node, ast.ImportFrom):
            referenced=[alias.name for alias in node.names]
            if node.module in AWS_SDK_ROOTS or node.module in ("boto3.session", "botocore.session"):
                found+=[f"{name}: from {node.module} import {alias.name}" for alias in node.names if alias.name in BOTO3_BUILDERS or alias.name == "session"]

        for reference in referenced:
            if reference in SESSION_ONLY_ACCOUNTS and name != "accounts/services.py":
                found.append(f"{name}: {reference}")
            if reference == "services_aws_account_session_for_deploy" and name not in SESSION_FOR_DEPLOY_USERS:
                found.append(f"{name}: {reference}")

        if isinstance(node, ast.Attribute) and node.attr in BOTO3_BUILDERS and id(node) not in annotation_ids:
            owner=node.value
            direct=isinstance(owner, ast.Name) and (owner.id in sdk_names or owner.id in session_modules)
            nested=isinstance(owner, ast.Attribute) and owner.attr == "session" and isinstance(owner.value, ast.Name) and owner.value.id in sdk_names
            if direct or nested:
                found.append(f"{name}: boto3.{node.attr}")

    return found


def test_no_direct_deploy_session_build():
    root=Path(__file__).resolve().parent.parent / "features"
    violations=[]

    for path in root.rglob("*.py"):
        violations+=find_session_violations(path.read_text(encoding="utf-8"), path.relative_to(root).as_posix())

    assert violations == [], violations


# 구조 시험이 실제로 우회를 잡는지 - 별칭 import·옮겨 담기·boto3 세션 직접 생성(session 모듈 경유 포함)은 걸리고, 타입 표기와 비슷한 이름은 안 걸린다
@pytest.mark.parametrize("code, expected", [
    ("from shared.aws_session import get_aws_session as g\ng()", 1),
    ("from shared.aws_session import get_assumed_session\n", 1),
    ("fn=Aws_Account_Service.services_aws_account_build_session\nfn(db, None)", 1),
    ("x=Aws_Account_Service.services_aws_account_session_for_deploy", 1),
    ("import boto3 as b\nb.Session()", 1),
    ("import boto3\nboto3.client('ecs')", 1),
    ("from boto3 import Session as S", 1),
    ("import boto3\nboto3.session.Session()", 1),
    ("import boto3.session\nboto3.session.Session()", 1),
    ("from boto3 import session\nsession.Session()", 2),
    ("import botocore.session as bs\nbs.get_session()", 1),
    ("import boto3\nc=boto3.client\nc('ecs')", 1),
    ("import boto3\nboto3.setup_default_session()", 1),
    ("class Fake:\n    def client(self): return 1\nFake().client()", 0),
    ("import boto3\ndef f(session:boto3.Session): return pipeline_get_aws_session", 0),
])
def test_session_structure_check_catches_bypass(code, expected):
    assert len(find_session_violations(code, "features/x/services.py")) == expected
