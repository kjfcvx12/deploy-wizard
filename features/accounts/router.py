from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import FileResponse, RedirectResponse

from sqlalchemy.ext.asyncio import AsyncSession

from shared.database import get_db
from shared.settings import settings

from features.auth.scheme import Current_User
from features.auth.services import Auth_Service
from features.accounts.scheme import (Aws_Account_Create, Aws_Account_Setup, Aws_Account_Role_Attach, Aws_Account_Connect, Aws_Account_Read,
                                      Aws_Account_Lookup, Aws_Account_Lookup_Read, Aws_Account_Callback, Aws_Account_Template_Status, Github_Installation_Read, Github_Installation_Check, Github_Repository_Read,
                                      Connection_Create, Connection_Update, Connection_Read)
from features.accounts.services import (Aws_Account_Service, Github_Service, Connection_Service,
                                        GH_NONCE_COOKIE, GH_NONCE_COOKIE_PATH, GH_NONCE_COOKIE_SECONDS, GH_CALLBACK_ERROR)


router=APIRouter(prefix='/api/accounts', tags=['Accounts'])

TEMPLATE_PATH=Path(__file__).parent / "cloudformation" / "deploy_wizard_role.yaml"

# 설치 시작·콜백 응답 머리 - 주소의 티켓·state·code 가 캐시에 남거나 다음 페이지의 Referer 로 새지 않게 한다
GITHUB_FLOW_HEADERS={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


# nonce 쿠키 굽기 - 자바스크립트가 읽지 못하고(httponly) 콜백 경로에만 실린다. SameSite=Lax: GitHub 가 돌려보내는 교차 사이트 최상위 GET 에도 실려야 한다
def router_github_nonce_cookie_set(response:Response, nonce:str) -> None:
    response.set_cookie(GH_NONCE_COOKIE, nonce, max_age=GH_NONCE_COOKIE_SECONDS, path=GH_NONCE_COOKIE_PATH,
                        secure=settings.auth_cookie_secure, httponly=True, samesite="lax")


# nonce 쿠키 지우기 - 굽을 때와 같은 경로·속성으로
def router_github_nonce_cookie_clear(response:Response) -> None:
    response.delete_cookie(GH_NONCE_COOKIE, path=GH_NONCE_COOKIE_PATH, secure=settings.auth_cookie_secure, httponly=True, samesite="lax")


# 콜백 응답 만들기 - 흐름이 GitHub authorize 로 이어지는 중간 레그가 아니면(저장했든 거절했든 끝난 것) nonce 쿠키를 지운다
def router_github_flow_redirect(location:str) -> RedirectResponse:
    response=RedirectResponse(url=location, headers=GITHUB_FLOW_HEADERS)

    if not Github_Service.services_github_flow_continues(location):
        router_github_nonce_cookie_clear(response)

    return response


# POST AWS 계정 등록 시작 - external_id 발급
@router.post('/aws', response_model=Aws_Account_Setup, status_code=status.HTTP_201_CREATED)
async def router_aws_account_create(payload:Aws_Account_Create, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_create(db, payload, user.u_id)


# GET 전 AWS 계정 조회
@router.get('/aws', response_model=list[Aws_Account_Read])
async def router_aws_account_get_all(db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_get_all(db, user.u_id)


# GET CloudFormation 템플릿 다운로드
@router.get('/aws/template', include_in_schema=False)
async def router_aws_account_template():
    return FileResponse(TEMPLATE_PATH, filename="deploy_wizard_role.yaml", media_type="application/x-yaml")


# POST 계정 번호로 내 기존 연결 찾기 - 새로 만들기 전에 이미 연결한 계정인지 알린다. 내 행만 보고 번호·ARN·ExternalId 는 돌려주지 않는다
@router.post('/aws/lookup', response_model=Aws_Account_Lookup_Read)
async def router_aws_account_lookup(payload:Aws_Account_Lookup, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_lookup(db, payload.aws_account_id, user.u_id)


# GET AWS 계정 a_id 조회
@router.get('/aws/{a_id}', response_model=Aws_Account_Read)
async def router_aws_account_get_by_id(a_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, user.u_id)


# PATCH 역할 ARN 등록 + 검증
@router.patch('/aws/{a_id}/role-arn', response_model=Aws_Account_Read)
async def router_aws_account_attach_role(a_id:int, payload:Aws_Account_Role_Attach, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_role_register(db, a_id, payload.role_arn, user.u_id)


# POST 계정 번호로 연결 확인 - 퀵 생성 뒤 번호로 역할 ARN 을 만들어 검증. 스택이 아직 없으면 200 으로 pending 그대로
@router.post('/aws/{a_id}/connect', response_model=Aws_Account_Read)
async def router_aws_account_connect(a_id:int, payload:Aws_Account_Connect, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_connect(db, a_id, payload.aws_account_id, user.u_id)


# POST 스택의 함수가 알려 주는 계정 번호 (인증 없음, 서명 대신 ExternalId) - 번호는 힌트로 보관만 하고 항상 204. 본문 크기는 1KB 까지
@router.post('/aws/callback', status_code=status.HTTP_204_NO_CONTENT)
async def router_aws_account_callback(request:Request, db:AsyncSession=Depends(get_db)):
    body=await request.body()

    if len(body) > 1024:
        return Response(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    try:
        payload=Aws_Account_Callback.model_validate_json(body)
    except ValueError:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    client_ip=request.client.host if request.client and request.client.host else "unknown"
    await Aws_Account_Service.services_aws_account_callback(db, payload.setup_id, payload.external_id, payload.account_id, client_ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# POST 다시 확인 - 저장된 role_arn 으로 재검증
@router.post('/aws/{a_id}/reverify', response_model=Aws_Account_Read)
async def router_aws_account_reverify(a_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_reverify(db, a_id, user.u_id)


# GET 스택 업데이트가 필요한지 - 사용자 계정에 깔린 템플릿 버전과 최신 버전 비교
@router.get('/aws/{a_id}/template-status', response_model=Aws_Account_Template_Status)
async def router_aws_account_template_status(a_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_template_status(db, a_id, user.u_id)


# DELETE 콘솔에 올린 템플릿 파일 삭제 - 사용자 계정 S3 의 deploy_wizard_role.yaml 만
@router.delete('/aws/{a_id}/template-files', response_model=dict)
async def router_aws_account_template_cleanup(a_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_template_cleanup(db, a_id, user.u_id)


# DELETE AWS 계정 연결 삭제
@router.delete('/aws/{a_id}', response_model=dict)
async def router_aws_account_delete(a_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Aws_Account_Service.services_aws_account_delete(db, a_id, user.u_id)


# GET 서버의 AWS 계정으로 배포해도 되는 사용자인가 - 끔 모드는 항상 true. 새 배포 폼·MCP 가 연결 없는 배포를 미리 막는 데 쓴다
@router.get('/server-aws', response_model=dict)
async def router_aws_account_server_allowed(db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return {"allowed": await Aws_Account_Service.services_aws_account_server_allowed(db, user.u_id)}


# GET GitHub App 설치 시작 주소 - 우리 서버의 /start 상대 주소(5분짜리 티켓 포함)를 돌려준다. 클라이언트는 설치를 할 브라우저로 이 주소를 열기만 한다. c_id 를 주면 설치가 끝난 뒤 그 블록에 이어진다 (남의 블록 404)
@router.get('/github/install-url', response_model=dict)
async def router_github_install_url(c_id:int|None=None, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return {"url": await Github_Service.services_github_install_url_owned(db, c_id, user.u_id)}


# GET GitHub App 설치 시작 (공개, 브라우저가 연다) - 티켓을 확인해 이 브라우저에 nonce 쿠키를 굽고 GitHub 설치 화면으로 보낸다. 티켓이 틀리면 github_error 화면으로
@router.get('/github/start', include_in_schema=False)
async def router_github_start(t:str|None=None, db:AsyncSession=Depends(get_db)):
    started=await Github_Service.services_github_start(db, t)

    if started is None:
        return RedirectResponse(url=GH_CALLBACK_ERROR, status_code=status.HTTP_302_FOUND, headers=GITHUB_FLOW_HEADERS)

    location, nonce=started
    response=RedirectResponse(url=location, status_code=status.HTTP_302_FOUND, headers=GITHUB_FLOW_HEADERS)
    router_github_nonce_cookie_set(response, nonce)
    return response


# GET GitHub App 설치 콜백 (공개) - 서명된 state 와 nonce 쿠키를 확인해 설치를 그 사용자에게 저장하고(그 블록에 잇고) 화면으로 돌려보낸다
@router.get('/github/callback', include_in_schema=False)
async def router_github_callback(request:Request, installation_id:int|None=None, setup_action:str|None=None, state:str|None=None,
                                 db:AsyncSession=Depends(get_db)):
    location=await Github_Service.services_github_callback(db, installation_id, state, setup_action, request.cookies.get(GH_NONCE_COOKIE))
    return router_github_flow_redirect(location)


# GET GitHub 사용자 인증 콜백 (공개) - 켬 모드에서 Setup URL 레그가 보낸 authorize 가 돌아오는 곳. code 와 서명된 gh_claim state·nonce 쿠키로 설치 접근을 확인해 저장하고 화면으로 돌려보낸다
@router.get('/github/oauth-callback', include_in_schema=False)
async def router_github_oauth_callback(request:Request, code:str|None=None, state:str|None=None, db:AsyncSession=Depends(get_db)):
    location=await Github_Service.services_github_oauth_callback(db, code, state, request.cookies.get(GH_NONCE_COOKIE))
    return router_github_flow_redirect(location)


# GET 전 연결 블록 조회 - 블록마다 AWS 계정과 GitHub 설치를 함께
@router.get('/connections', response_model=list[Connection_Read])
async def router_connection_get_all(db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Connection_Service.services_connection_get_all(db, user.u_id)


# POST 연결 블록 생성 ([+] 버튼) - 빈 블록
@router.post('/connections', response_model=Connection_Read, status_code=status.HTTP_201_CREATED)
async def router_connection_create(payload:Connection_Create, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Connection_Service.services_connection_create(db, payload, user.u_id)


# POST 블록의 AWS 연결 시작 - external_id 발급
@router.post('/connections/{c_id}/aws', response_model=Aws_Account_Setup, status_code=status.HTTP_201_CREATED)
async def router_connection_create_aws(c_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Connection_Service.services_connection_create_aws(db, c_id, user.u_id)


# PATCH 블록에 GitHub 설치를 잇거나 뗀다
@router.patch('/connections/{c_id}', response_model=Connection_Read)
async def router_connection_update(c_id:int, payload:Connection_Update, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Connection_Service.services_connection_update(db, c_id, payload, user.u_id)


# DELETE 연결 블록 삭제 (이 블록의 AWS 계정 연결 포함, GitHub 설치는 남긴다)
@router.delete('/connections/{c_id}', response_model=dict)
async def router_connection_delete(c_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Connection_Service.services_connection_delete(db, c_id, user.u_id)


# GET GitHub 연결 확인 - 설치 토큰을 실제로 받아 접근 가능한 레포 수를 돌려준다
@router.get('/github/{g_id}/check', response_model=Github_Installation_Check)
async def router_github_installation_check(g_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Github_Service.services_github_installation_check(db, g_id, user.u_id)


# GET GitHub 설치가 읽을 수 있는 레포 목록 - 새 배포 폼의 주소 목록
@router.get('/github/{g_id}/repositories', response_model=list[Github_Repository_Read])
async def router_github_installation_repositories(g_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Github_Service.services_github_installation_repositories(db, g_id, user.u_id)


# GET 전 GitHub 설치 조회
@router.get('/github', response_model=list[Github_Installation_Read])
async def router_github_installation_get_all(db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Github_Service.services_github_installation_get_all(db, user.u_id)


# DELETE GitHub 연결 삭제
@router.delete('/github/{g_id}', response_model=dict)
async def router_github_installation_delete(g_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return await Github_Service.services_github_installation_delete(db, g_id, user.u_id)
