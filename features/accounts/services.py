import asyncio
import hashlib
import hmac
import re
import time
import secrets as py_secrets
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import logging

import boto3
import httpx
import jwt
from botocore.exceptions import BotoCoreError, ClientError, ParamValidationError
from fastapi import HTTPException, status

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from shared.settings import settings
from shared.aws_session import get_aws_session, get_assumed_session, get_account_id
from shared.secrets import encrypt_secret, decrypt_secret
from shared.masking import mask_text

from features.accounts.crud import Aws_Account_Crud, Github_Installation_Crud, Connection_Crud
from features.accounts.limiter import AWS_CONNECT_LIMITER, AWS_CALLBACK_REGISTRY
from features.accounts.github_oauth import Github_Oauth, Github_Oauth_Error, GITHUB_AUTHORIZE_URL
from features.accounts.scheme import (Aws_Account_Create, Aws_Account_Setup, Aws_Account_Template_Status, Aws_Account_Lookup_Read, Aws_Account_Existing_Read,
                                      Github_Installation_Check, Github_Repository_Read, Connection_Create, Connection_Update, Connection_Read)

# 계정 연결 (M6 기획서 03장) - 액세스 키·PAT를 받지 않는다. AWS는 CloudFormation+AssumeRole, GitHub는 App 설치

# 위임 역할(사용자 계정에 만들어지는 역할)의 이름 - 계정 번호만 받아 ARN 을 만드는 데 쓴다. 템플릿의 DeployWizardTrustRole 의 RoleName 과 같아야 한다 (테스트가 확인)
CFN_CROSS_ROLE_NAME="DeployWizardCrossAccountRole"

# cloudformation/deploy_wizard_role.yaml 의 RoleName 과 같아야 한다
# 흔한 이름(ecsTaskExecutionRole)을 쓰면 사용자 계정에 이미 있을 때 스택 생성이 이름 충돌로 실패한다 - 우리 접두어를 붙인다
CFN_EXECUTION_ROLE_NAME="DeployWizardEcsTaskExecutionRole"
CFN_INFRASTRUCTURE_ROLE_NAME="DeployWizardEcsInfrastructureRole"

REGION_PATTERN=re.compile(r"[a-z]{2}(?:-[a-z]+)+-\d")
ACCOUNT_ID_PATTERN=re.compile(r"[0-9]{12}")
# 저장된 역할 ARN 에서 계정 번호를 꺼낸다 (번호 조회가 aws_account_id 가 비어 있는 행도 알아보게)
ROLE_ARN_ACCOUNT_PATTERN=re.compile(r"arn:aws:iam::([0-9]{12}):role/.+")
# 번호로 연결을 시도하는 횟수 제한(시간당 서로 다른 번호 10개)에 걸렸을 때 - 번호는 싣지 않는다
MESSAGE_CONNECT_LIMIT="짧은 시간에 서로 다른 AWS 계정 번호를 너무 많이 시도했습니다. 번호를 잘못 넣은 것은 아닌지 확인하고, 약 {minutes}분 뒤에 다시 시도해 주세요"

# 퀵 생성 링크가 만들 스택 이름 (영문자로 시작, 영숫자·하이픈) - 이미 있으면 콘솔이 "이미 존재" 오류를 낸다 (기존 스택 업데이트 안내가 받는다)
QUICK_CREATE_STACK_NAME="deploy-wizard"

# 콘솔에서 "템플릿 파일 업로드"를 하면 AWS가 cf-templates-<해시>-<리전> 버킷을 만들고 <시각><난수>-<파일명> 으로 저장한다 (2026-10-06 실제 계정에서 확인)
TEMPLATE_BUCKET_PREFIX="cf-templates-"
TEMPLATE_FILE_NAME="deploy_wizard_role.yaml"

# 템플릿의 권한을 바꿀 때마다 올린다. 템플릿의 template-version 태그 값과 같아야 한다 (테스트가 확인)
# 사용자 계정의 스택은 사용자만 바꿀 수 있다 - 낮은 버전이면 화면이 "스택 업데이트 필요"를 띄운다
# 2: 역할 이름 접두어, S3 템플릿 파일 정리, ecr:DeleteRepository, 버전 태그 (2026-10-06)
# 3: ecs:CreateCluster(cluster/default 만), tag:GetResources (2026-12-06)
# 4: ecs:RegisterTaskDefinition, ecs:CreateGateway, ecs:AssociateGatewayWithCluster - Express Mode 가 호출한 쪽 권한으로 부르는 동작 (2026-12-06)
# 5: cloudwatch:DescribeAlarms, ecs:DescribeServices (읽기 전용) - 자동 복구의 배포 경보 대기, 연결된 계정의 INACTIVE 서비스 거르기 (2026-12-06)
# 6: RDS·EC2 보안그룹·Secrets Manager 권한(우리 이름 접두어·태그로 좁힘), 실행 역할의 우리 비밀 읽기 - DB 기능 (2026-12-07)
# 7: ec2:RevokeSecurityGroupIngress - keep 삭제 때 DB 보안그룹 규칙 회수 (2026-12-09)
# 8: iam:CreateServiceLinkedRole - ECS·로드밸런서·오토스케일링 서비스 연결 역할(새 계정 첫 배포용) (2026-12-15)
TEMPLATE_VERSION=9
# DB 를 만들 수 있는 가장 낮은 템플릿 버전 - 이보다 낮은 연결 계정은 DB 단계에서 멈춘다
DB_TEMPLATE_VERSION=6
TEMPLATE_VERSION_TAG="template-version"

# GitHub 설치 state (로그인 계획 Task 6) - 공개 콜백이 믿을 수 있게 (사용자, 블록)을 서명한 짧은 JWT. 액세스 토큰과 종류(typ)로 구분한다
GH_STATE_TYPE="gh_state"
GH_STATE_SECONDS=900
GH_STATE_ALGORITHM="HS256"
# AUTH_JWT_KEY 가 없을 때(인증 끔) SECRET_KEY 에서 키를 파생하는 용도 이름 - SECRET_KEY 그대로 서명하지 않는다
GH_STATE_KEY_LABEL=b"deploy-wizard:github-install-state"
# 콜백이 돌려보낼 화면 주소 - state·토큰은 싣지 않는다
GH_CALLBACK_OK="/accounts?connected=github"
GH_CALLBACK_ERROR="/accounts?connected=github_error"
GH_CALLBACK_TAKEN="/accounts?connected=github_taken"
# 켬 모드에서 GitHub 사용자 인증으로 설치 접근을 확인하지 못함 / 조직 관리자 승인을 기다리는 중
GH_CALLBACK_UNVERIFIED="/accounts?connected=github_unverified"
GH_CALLBACK_REQUESTED="/accounts?connected=github_requested"
# 설치 주장 state (보안 관문 계획 Task 3) - Setup URL 콜백이 installation_id 를 (사용자, 블록)에 묶어 GitHub authorize 로 보내는 서명 JWT. gh_state·액세스 토큰과 종류(typ)로 서로 대신 못 쓴다
GH_CLAIM_STATE_TYPE="gh_claim"
GH_CLAIM_STATE_SECONDS=900
# GitHub 쪽에서 설치를 바꾸고 돌아온 요청(setup_action=update, state 없음) - 오류가 아니라 조용히 목록 화면으로
GH_CALLBACK_NEUTRAL="/accounts"
GH_SETUP_ACTION_UPDATE="update"
# 조직 소유자 승인을 기다리는 설치 요청 (값 자체는 G6a 확인 안 됨 - 달라도 installation_id 없음으로 닫힌다)
GH_SETUP_ACTION_REQUEST="request"

# 설치 시작 티켓·브라우저 nonce (D7) - 설치 주소 API 는 우리 서버의 시작 주소(/start)만 돌려주고, 설치를 여는 브라우저가 그 주소를 열 때 nonce 쿠키가 구워진다
# 두 콜백은 쿠키의 nonce 를 해시해 state 의 nh 와 맞을 때만 일한다 - state 만 훔치거나 남이 만든 주소를 열게 해도 다른 브라우저에서는 저장되지 않는다
# 티켓 종류(typ)는 gh_state·gh_claim·액세스 토큰과 달라 서로 대신 못 쓴다. 티켓은 URL 에 실리므로 짧게(5분) 둔다
GH_TICKET_TYPE="gh_ticket"
GH_TICKET_SECONDS=300
GH_START_PATH="/api/accounts/github/start"
# 쿠키는 GitHub 가 우리 콜백으로 돌려보내는 교차 사이트 최상위 GET 에도 실려야 해서 SameSite=Lax (Strict 는 안 실린다). 콜백 경로에만 보낸다
GH_NONCE_COOKIE="dw_gh_nonce"
GH_NONCE_COOKIE_PATH="/api/accounts/github"
GH_NONCE_COOKIE_SECONDS=900
GH_NONCE_HASH_LABEL=b"deploy-wizard:github-install-nonce"
GH_NONCE_HASH_PATTERN=re.compile(r"[0-9a-f]{32}")
GH_NONCE_MAX_LENGTH=128

# 배포의 AWS 묶음 (보안 관문 계획 Task 4) - deploys.aws_binding. server = 처음부터 서버 자신의 AWS 계정(소유자 개발 배포), account = AWS 계정 연결이 있었다(끊겨도 그대로)
AWS_BINDING_SERVER="server"
AWS_BINDING_ACCOUNT="account"
MESSAGE_AWS_UNLINKED="이 배포가 쓰던 AWS 계정 연결이 해제됐습니다. 서버 계정으로 대신 실행하지 않습니다 - 리소스가 남아 있다면 그 AWS 계정의 콘솔에서 직접 정리하고, 새 연결로 배포를 새로 만들어 주세요"
MESSAGE_AWS_DATABASES_LEFT="연결을 지웠어요. 이 계정에 남은 DB 자원({names})은 요금이 나갈 수 있어요. 연결을 끊으면 마법사가 지울 수 없으니 AWS 콘솔의 RDS·Secrets Manager 에서 직접 확인하고 지워 주세요"
MESSAGE_AWS_RESOURCES_LEFT="이 AWS 계정을 쓰는 배포에 아직 AWS 리소스(서비스·이미지)가 남아 있습니다. 배포를 먼저 삭제한 뒤 연결을 해제하세요"
# 서버 자신의 AWS 자격이 끊겼을 때 (aws login 12시간 만료, 자격 없음 등) - 사용자가 할 수 있는 일이 아니라 운영자 일이다. 영어 원문(터미널 명령 안내)을 사용자에게 보이지 않는다
SERVER_AWS_CREDENTIAL_PATTERN=re.compile(r"reauthenticate|aws login|LoginRefreshRequired|ExpiredToken|Unable to locate credentials|NoCredentialsError|InvalidClientTokenId", re.I)
logger=logging.getLogger(__name__)

MESSAGE_SERVER_AWS_UNAVAILABLE="서버의 AWS 연결이 잠시 끊겨 지금은 계정을 등록할 수 없습니다. 잠시 뒤 다시 시도해 주세요. 계속되면 서비스 운영자에게 알려 주세요"
MESSAGE_SERVER_AWS_DENIED="이 서버에서는 AWS 계정을 연결해야 배포할 수 있습니다. 계정 화면에서 AWS 계정을 연결한 블록을 골라 주세요"
# 운영자용 안내 - 사용자에게 보이지 않고 서버 로그에만 남긴다 (소유자 본인이 연결 없이 배포하려는 경우)
OPERATOR_HINT_SERVER_AWS="서버 계정 사용이 허락되지 않은 사용자가 연결 없이 배포하려 했습니다. 서버 운영자 본인이면 python scripts/migrate_login.py server-aws --email <본인> --allow --yes 로 허락하세요"

# 역할 등록 관문 (최종 수정 I2) - 켬 모드에서만. 서버 자격증명으로 assume 되는 역할이 사용자 배포에 쓰이면 서버 계정 허락 플래그를 우회한다
MESSAGE_CALLBACK_LIMIT="너무 자주 호출했습니다. 잠시 뒤 다시 시도해 주세요"
MESSAGE_ROLE_NO_EXTERNAL_ID="이 역할은 ExternalId 를 요구하지 않아 연결할 수 없습니다. 역할의 신뢰 정책(Trust policy)이 sts:ExternalId 조건으로 화면이 보여준 ExternalId 를 요구해야 합니다. 배포 마법사 템플릿으로 만든 역할을 쓰세요"
MESSAGE_ROLE_SERVER_ACCOUNT="이 역할은 서버 자신의 AWS 계정에 있어 연결할 수 없습니다. 본인의 AWS 계정에 템플릿으로 만든 역할을 쓰세요"
MESSAGE_ROLE_SERVER_UNKNOWN="서버 AWS 계정을 확인하지 못해 역할을 연결할 수 없습니다. 잠시 뒤 [다시 확인]을 눌러 주세요"
MESSAGE_ROLE_PROBE_FAILED="역할이 ExternalId 를 요구하는지 확인하지 못해 연결할 수 없습니다. 잠시 뒤 [다시 확인]을 눌러 주세요"
ROLE_ASSUME_DENIED_CODES=("AccessDenied", "AccessDeniedException")
# 첫 assume 의 확정 거절 - 위 거절 코드에 더해 STS 가 형식이 틀린 ARN 을 돌려주는 ValidationError (관문의 시험 assume 은 위 코드만 증거로 친다)
ROLE_ASSUME_REJECTED_CODES=ROLE_ASSUME_DENIED_CODES + ("ValidationError",)
# 역할 전환이 거부됐을 때 붙이는 안내 - 신뢰 계정·ExternalId·역할 없음은 AWS 가 같은 문구로 거절하므로 사용자가 원인을 가를 수 있게 세 가지를 모두 적는다
MESSAGE_ASSUME_DENIED_HINT=" / 확인할 것 - (1) 스택의 TrustedAwsAccountId 가 화면에 보인 서버 계정 번호와 같은지 (2) 스택의 ExternalId 가 이 블록 화면에 보인 값과 같은지 (다른 블록이나 예전 링크로 만들었다면 다릅니다) (3) 입력한 번호가 스택을 만든 AWS 계정인지, 스택이 CREATE_COMPLETE 인지"
MESSAGE_ROLE_ASSUME_UNKNOWN="역할을 확인하는 중 AWS 가 일시적으로 응답하지 못했습니다. 연결은 바꾸지 않았습니다. 잠시 뒤 다시 시도하세요"
# 켬 모드에서 verified 가 아닌 계정은 새 작업(배포·갱신·템플릿 정리)에 쓰지 않는다 - 멈춤·삭제만 전에 확인된 적 있는 계정에 한해 예외 (build_session 의 cleanup)
MESSAGE_AWS_NOT_VERIFIED="이 AWS 계정 연결이 확인되지 않은 상태입니다. 연결 화면에서 [다시 확인]을 눌러 확인한 뒤 다시 시도하세요"


# 연결된 계정의 스택이 DB 권한이 들어오기 전 버전일 때 - ValueError 의 하위형이라 파이프라인이 한국어 메시지를 그대로 실패 사유로 쓴다
class Aws_Template_Outdated(ValueError):
    pass


# 켬 모드에서 배포가 쓸 AWS 세션을 정할 수 없을 때 - ValueError 의 하위형이라 파이프라인·기존 except ValueError 가 한국어 메시지를 그대로 보여준다
class Aws_Binding_Error(ValueError):
    pass


class Aws_Account_Service:

    # 전 AWS 계정 조회 - u_id 를 주면 그 사용자 것만 (라우터가 현재 사용자를 넘긴다. 세션 종료 스크립트는 주지 않는다)
    @staticmethod
    async def services_aws_account_get_all(db:AsyncSession, u_id:int|None=None):
        return await Aws_Account_Crud.crud_aws_account_get_all(db, u_id)


    # AWS 계정 a_id 조회 - 없거나 남의 것이면 404 (존재를 숨긴다). u_id 가 None(인증 끔)이면 있는지만 본다
    @staticmethod
    async def services_aws_account_get_by_id(db:AsyncSession, a_id:int, u_id:int|None=None):
        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, a_id, u_id)

        if not account:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail='해당 id의 AWS 계정이 없습니다')

        return account


    # AWS 계정 소유 확인 - 없거나 남의 것이면 404 (존재를 숨긴다). u_id 가 None(인증 끔)이면 있는지만 본다. 다른 기능(deploys, advice)이 부른다
    @staticmethod
    async def services_aws_account_assert_owned(db:AsyncSession, a_id:int, u_id:int|None):
        return await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)


    # 콘솔 CloudFormation 주소 - 사용자가 메뉴를 찾아 들어가지 않게 바로 연다. 리전은 사용자 입력이라 형식이 맞을 때만 쓴다
    @staticmethod
    def services_aws_account_console_url(region:str|None, page:str="stacks") -> str:
        if not region or not REGION_PATTERN.fullmatch(region):
            region=settings.aws_region

        return f"https://{region}.console.aws.amazon.com/cloudformation/home?region={region}#/{page}"


    # 콘솔의 스택 생성 화면 주소
    @staticmethod
    def services_aws_account_stack_create_url(region:str|None) -> str:
        return Aws_Account_Service.services_aws_account_console_url(region, "stacks/create")


    # 퀵 생성 링크가 쓸 템플릿 주소 - https 이고 호스트가 .amazonaws.com 으로 끝나는 S3 주소만. 아니면 없는 것으로 본다
    @staticmethod
    def services_aws_account_template_url() -> str|None:
        url=(settings.aws_template_url or "").strip()

        if not url or "\\" in url or re.search(r"\s", url):
            return None

        try:
            parsed=urlparse(url)
            host=parsed.hostname
            parsed.port  # 잘못된 포트는 읽을 때 ValueError 가 난다
        except ValueError:
            return None

        if parsed.scheme != "https" or not host or not host.endswith(".amazonaws.com") or parsed.username or parsed.password:
            return None

        return url


    # 스택의 함수가 계정 번호를 알려 줄 우리 서버 주소 - https 이고 공백·백슬래시·계정 정보·쿼리가 없을 때만. 아니면 None (기능 꺼짐)
    @staticmethod
    def services_aws_account_callback_url() -> str|None:
        url=(settings.aws_callback_url or "").strip()

        if not url or len(url) > 200 or "\\" in url or re.search(r"\s", url):
            return None

        try:
            parsed=urlparse(url)
            host=parsed.hostname
            parsed.port  # 잘못된 포트는 읽을 때 ValueError 가 난다
        except ValueError:
            return None

        if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
            return None

        return url


    # 콘솔의 퀵 생성 링크 - 템플릿·스택 이름·두 파라미터를 미리 채운 스택 생성 확인 화면. 템플릿 주소가 없으면 None
    # 파라미터는 NoEcho 이면 링크가 무시하므로 템플릿의 두 파라미터는 NoEcho 가 아니다 (테스트가 지킨다). external_id 는 이 주소에만 들어가고 로그에 남기지 않는다
    @staticmethod
    def services_aws_account_quick_create_url(region:str|None, external_id:str, our_account_id:str, a_id:int|None=None) -> str|None:
        template_url=Aws_Account_Service.services_aws_account_template_url()

        if not template_url:
            return None

        query=(f"templateURL={quote(template_url, safe='')}&stackName={QUICK_CREATE_STACK_NAME}"
               f"&param_TrustedAwsAccountId={quote(our_account_id, safe='')}&param_ExternalId={quote(external_id, safe='')}")

        # 콜백을 켠 서버 - 스택의 함수가 이 진행 번호로 계정 번호를 알려 준다 (템플릿 v9 부터. 꺼져 있으면 파라미터를 싣지 않는다)
        callback_url=Aws_Account_Service.services_aws_account_callback_url()
        if callback_url and a_id is not None:
            query+=f"&param_CallbackUrl={quote(callback_url, safe='')}&param_SetupId={a_id}"

        return Aws_Account_Service.services_aws_account_console_url(region, f"stacks/create/review?{query}")


    # 사용자 계정에 깔린 템플릿 버전 - 위임 역할의 태그로 읽는다. 태그가 없거나 읽을 권한이 없으면(버전 표시 전 템플릿) 0
    @staticmethod
    def services_aws_account_template_version(session:boto3.Session, role_arn:str) -> int:
        iam=session.client("iam")

        try:
            role=iam.get_role(RoleName=role_arn.rsplit("/", 1)[-1])["Role"]

        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("AccessDenied", "AccessDeniedException"):
                return 0
            raise

        for tag in role.get("Tags", []):
            if tag["Key"] == TEMPLATE_VERSION_TAG and tag["Value"].isdigit():
                return int(tag["Value"])

        return 0


    # DB 를 만들기 전 관문 - 연결된 계정의 템플릿이 DB 권한 버전보다 낮으면 Aws_Template_Outdated. 연결이 없는 서버 계정(개발·소유자)은 버전이 없어 묻지 않는다
    # 버전을 읽지 못한 일시 오류는 막지 않는다 - 진짜 권한 부족은 DB 호출의 AccessDenied 가 같은 안내로 받는다
    @staticmethod
    async def services_aws_account_assert_db_template(db:AsyncSession, session:boto3.Session, aws_account_id:int|None) -> None:
        if aws_account_id is None:
            return

        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, aws_account_id)

        if not account or not account.role_arn:
            return

        try:
            current=await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_version, session, account.role_arn)
        except (ClientError, BotoCoreError):
            return

        if current < DB_TEMPLATE_VERSION:
            shown=f"v{current}" if current else "버전 표시 전"
            raise Aws_Template_Outdated(f"이 계정은 DB 권한이 없는 옛 템플릿({shown})이에요. [스택 업데이트] 후 다시 시도하세요 (설정 > 계정 연결 > 스택 업데이트)")


    # 스택 업데이트가 필요한지 - 화면이 연결된 계정마다 물어보고, 필요하면 안내와 버튼을 띄운다. 남의 계정은 AWS 에 묻기 전에 404
    @staticmethod
    async def services_aws_account_template_status(db:AsyncSession, a_id:int, u_id:int|None=None) -> Aws_Account_Template_Status:
        try:
            account=await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)

            if not account.role_arn:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail='아직 등록된 역할 ARN이 없습니다')

            session=await Aws_Account_Service.services_aws_account_build_session(db, a_id)
            current=await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_version, session, account.role_arn)

            # 남은 템플릿 파일 수 - 목록 권한은 버전 2부터 있다. 못 세면 0 (버튼을 안 보여준다)
            file_count=0
            if current >= 2:
                try:
                    file_count=len(await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_files_list, session))
                except ClientError:
                    file_count=0

            return Aws_Account_Template_Status(
                a_id=a_id, current_version=current, latest_version=TEMPLATE_VERSION, update_needed=current < TEMPLATE_VERSION,
                template_file_count=file_count,
                template_download_url="/api/accounts/aws/template",
                stack_list_url=Aws_Account_Service.services_aws_account_console_url(account.region))

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"템플릿 버전을 확인하지 못했습니다 :{mask_text(str(e))}")


    # AWS 계정 등록 시작 - external_id 를 만들고, 사용자가 CFN 스택을 만들 때 쓸 값을 한 번만 보여준다. 주인은 u_id
    @staticmethod
    async def services_aws_account_create(db:AsyncSession, payload:Aws_Account_Create, u_id:int|None=None) -> Aws_Account_Setup:
        try:
            external_id=py_secrets.token_urlsafe(24)
            our_account_id=await asyncio.to_thread(get_account_id, get_aws_session())

            new_account=await Aws_Account_Crud.crud_aws_account_create(
                db, payload.label, payload.region, encrypt_secret(external_id), u_id)

            await db.commit()
            await db.refresh(new_account)

            return Aws_Account_Setup(a_id=new_account.a_id, label=new_account.label, external_id=external_id,
                                     our_account_id=our_account_id, template_download_url="/api/accounts/aws/template",
                                     stack_create_url=Aws_Account_Service.services_aws_account_stack_create_url(payload.region),
                                     quick_create_url=Aws_Account_Service.services_aws_account_quick_create_url(payload.region, external_id, our_account_id, new_account.a_id),
                                     auto_connect=Aws_Account_Service.services_aws_account_auto_connect())

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()

            # 서버 자격이 끊긴 것 - 일시 오류(503)로 닫고 안내는 사용자용 문장만 쓴다 (운영자는 서버 로그·check_aws.py 로 본다)
            if SERVER_AWS_CREDENTIAL_PATTERN.search(f"{type(e).__name__} {e}"):
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                    detail=MESSAGE_SERVER_AWS_UNAVAILABLE)

            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"AWS 계정 등록 실패 :{mask_text(str(e))[:200]}")


    # 계정을 써도 되는가 (켬 모드, 다중 방어) - verified 면 항상. 아니면 cleanup(멈춤·삭제)이고 역할이 남아 있고 전에 확인된 적(last_verified_at)이 있을 때만. 끔 모드는 상태를 보지 않는다(지금처럼)
    # 확인된 적 없는 계정(관문을 못 거친 역할이 저장된 옛 행 포함)은 멈춤·삭제여도 쓰지 않는다
    @staticmethod
    def services_aws_account_usable(account, cleanup:bool=False) -> bool:
        if not settings.auth_enabled or account.status == "verified":
            return True

        return cleanup and bool(account.role_arn) and account.last_verified_at is not None


    # 파이프라인이 쓸 세션 - 연결된 계정 없으면 개발 세션 그대로 (M1~M5 동작 유지). HTTPException 은 던지지 않는다
    # 켬 모드에서 verified 가 아닌 계정은 거절(cleanup=True 인 멈춤·삭제·작업 종료만 위 예외). 역할 전환이 거부되면 블록을 invalid 로 바꾸고 그대로 올린다
    @staticmethod
    async def services_aws_account_build_session(db:AsyncSession, aws_account_id:int|None, cleanup:bool=False) -> boto3.Session:
        if aws_account_id is None:
            return get_aws_session()

        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, aws_account_id)

        if not account or not account.role_arn:
            raise ValueError("AWS 계정 연결이 완료되지 않았습니다")

        if not Aws_Account_Service.services_aws_account_usable(account, cleanup):
            raise Aws_Binding_Error(MESSAGE_AWS_NOT_VERIFIED)

        external_id=decrypt_secret(account.external_id_encrypted)

        try:
            return await asyncio.to_thread(get_assumed_session, account.role_arn, external_id)

        except ClientError as e:
            # 확정 거절(스택이 지워졌거나 신뢰 계정·ExternalId 가 바뀜) - 블록을 invalid 로 바꿔 화면이 [다시 확인]을 안내하게 한다. 일시 오류(스로틀·만료·5xx)는 건드리지 않는다
            if e.response.get("Error", {}).get("Code") in ROLE_ASSUME_DENIED_CODES and account.status == "verified":
                await Aws_Account_Crud.crud_aws_account_update(db, aws_account_id, {"status": "invalid", "last_error": Aws_Account_Service.services_aws_account_assume_error_text(e)})
                await db.commit()

            raise


    # 원격 빌더 전용 서버 세션 - 서버 자신의 계정으로 빌드 인스턴스(EC2)·작업 파일(S3)·STS 만 다룬다. 사용자 배포 세션과는 다르다
    @staticmethod
    def services_aws_account_builder_server_session() -> boto3.Session:
        return get_aws_session()


    # 원격 빌더 작업 역할 세션 - 서버 세션으로 작업 역할을 맡는다 (외부 ID 없음, 우리 계정 안의 역할)
    @staticmethod
    def services_aws_account_builder_job_session(base_session:boto3.Session, role_arn:str) -> boto3.Session:
        return get_assumed_session(role_arn, None, base_session)


    # 서버 자신의 AWS 계정으로 배포해도 되는 사용자인가 - 끔 모드는 항상 True(지금처럼), 켬 모드는 주인 없는 행(None)이면 False, 아니면 사용자의 허락 플래그
    @staticmethod
    async def services_aws_account_server_allowed(db:AsyncSession, u_id:int|None) -> bool:
        if not settings.auth_enabled:
            return True

        if u_id is None:
            return False

        from features.auth.services import Auth_Service
        return await Auth_Service.services_auth_server_aws_allowed(db, u_id)


    # AWS 를 부르지 않는 세션 판정 - 막아야 하면 Aws_Binding_Error. cleanup 은 요금을 줄이는 동작(멈춤·삭제·session_end)만 쓴다: 서버 계정에 떠 있는 것은 서버 계정에서만 내릴 수 있기 때문
    # 연결 있음 -> 통과 / 끔 모드 -> 통과(지금처럼 서버 세션) / 켬 모드: 끊긴 연결(없음+account)은 cleanup 이어도 실패, 서버 계정(없음+server·NULL)은 cleanup 이거나 허락된 사용자만
    @staticmethod
    async def services_aws_account_binding_check(db:AsyncSession, aws_account_id:int|None, aws_binding:str|None, u_id:int|None, cleanup:bool=False) -> None:
        if not settings.auth_enabled:
            return

        # 연결이 있으면 그 계정이 쓸 수 있는 상태인지만 본다 - verified 가 아니면 새 작업은 거절, 멈춤·삭제는 build_session 이 판정한다 (AWS 는 부르지 않는다)
        # cleanup 도 같은 판정(usable)을 거친다 - 작업 종료 미리보기가 실제 실행(build_session)과 같은 결과를 내도록
        if aws_account_id is not None:
            account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, aws_account_id)

            if account is not None and not Aws_Account_Service.services_aws_account_usable(account, cleanup):
                raise Aws_Binding_Error(MESSAGE_AWS_NOT_VERIFIED)

            return

        if aws_binding == AWS_BINDING_ACCOUNT:
            raise Aws_Binding_Error(MESSAGE_AWS_UNLINKED)

        if cleanup or await Aws_Account_Service.services_aws_account_server_allowed(db, u_id):
            return

        logger.warning("%s (u_id=%s)", OPERATOR_HINT_SERVER_AWS, u_id)
        raise Aws_Binding_Error(MESSAGE_SERVER_AWS_DENIED)


    # 배포가 AWS 를 부를 때 쓸 세션 - 판정 뒤 연결이 있으면 위임 세션, 없으면 서버 세션 (배포의 세션은 모두 여기로 모은다)
    @staticmethod
    async def services_aws_account_session_for_deploy(db:AsyncSession, aws_account_id:int|None, aws_binding:str|None, u_id:int|None, cleanup:bool=False) -> boto3.Session:
        await Aws_Account_Service.services_aws_account_binding_check(db, aws_account_id, aws_binding, u_id, cleanup)

        # cleanup 은 True 일 때만 인자로 넘긴다 - 다른 호출·시험의 호출 모양을 바꾸지 않는다
        if cleanup and aws_account_id is not None:
            return await Aws_Account_Service.services_aws_account_build_session(db, aws_account_id, cleanup=True)

        return await Aws_Account_Service.services_aws_account_build_session(db, aws_account_id)


    # 연결된 계정의 ECS 실행·인프라 역할 ARN - CFN 템플릿이 그 계정에 고정 이름으로 만든다. 연결 없으면 None (.env 값 사용)
    @staticmethod
    async def services_aws_account_role_arns(db:AsyncSession, aws_account_id:int|None) -> tuple[str, str]|None:
        if aws_account_id is None:
            return None

        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, aws_account_id)

        if not account or not account.role_arn:
            raise ValueError("AWS 계정 연결이 완료되지 않았습니다")

        if not Aws_Account_Service.services_aws_account_usable(account):
            raise Aws_Binding_Error(MESSAGE_AWS_NOT_VERIFIED)

        prefix=account.role_arn.rsplit("/", 1)[0]
        return f"{prefix}/{CFN_EXECUTION_ROLE_NAME}", f"{prefix}/{CFN_INFRASTRUCTURE_ROLE_NAME}"


    # 역할 등록 관문 (켬 모드만) - 반환: (거절 문구, 확정 거절인가). 통과면 (None, False)
    # (a) 서버 자신의 계정 id 와 같으면 허락 플래그가 있는 사용자만 (b) 틀린 ExternalId 로 한 번 더 assume - 되면 역할이 ExternalId 를 안 본다는 뜻이라 거절. AccessDenied 만 "안 보인다"의 증거다
    # 확인 자체가 안 되면(서버 계정 조회 실패, AccessDenied 아닌 오류) 확정 거절이 아니라 닫힌 실패 - 호출자가 상태를 바꾸지 않는다
    @staticmethod
    async def services_aws_account_role_gate(db:AsyncSession, u_id:int|None, role_arn:str, verified_account_id:str) -> tuple[str|None, bool]:
        if not settings.auth_enabled:
            return None, False

        try:
            server_account_id=await asyncio.to_thread(lambda: get_account_id(get_aws_session()))
        except Exception:
            return MESSAGE_ROLE_SERVER_UNKNOWN, False

        if verified_account_id == server_account_id and not await Aws_Account_Service.services_aws_account_server_allowed(db, u_id):
            return MESSAGE_ROLE_SERVER_ACCOUNT, True

        try:
            await asyncio.to_thread(get_assumed_session, role_arn, py_secrets.token_urlsafe(24))

        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ROLE_ASSUME_DENIED_CODES:
                return None, False
            return MESSAGE_ROLE_PROBE_FAILED, False

        except Exception:
            return MESSAGE_ROLE_PROBE_FAILED, False

        return MESSAGE_ROLE_NO_EXTERNAL_ID, True


    # 역할 전환 실패 문구 - 토큰을 가린 뒤, 접근 거부면 원인 후보 안내를 덧붙인다
    @staticmethod
    def services_aws_account_assume_error_text(e:Exception) -> str:
        masked=mask_text(str(e))

        if isinstance(e, ClientError) and e.response.get("Error", {}).get("Code") in ROLE_ASSUME_DENIED_CODES:
            return masked + MESSAGE_ASSUME_DENIED_HINT

        return masked


    # 역할 ARN 등록 + 검증 - 사용자가 CFN 스택을 만들고 나온 ARN을 붙여넣었을 때. 남의 계정은 AssumeRole 전에 404
    # 켬 모드에서는 assume 이 된 뒤 위 관문도 통과해야 verified. 실패한 역할은 저장하지 않고(같은 ARN 의 재확인이면 invalid 표시만), 확인 못 한 일시 오류는 503 으로 아무것도 안 바꾼다
    # probe=True(계정 번호로 연결할 때): 확인된 역할이 아직 없는 행(role_arn 없음)에서 첫 assume 이 AccessDenied 면 스택이 아직 안 만들어졌거나 번호가 틀린 것 - 아무것도 기록하지 않고 지금 행을 그대로 돌려준다 (화면이 다시 확인한다)
    # 이미 역할이 저장된 행이면 이 지름길을 쓰지 않고 역할 ARN 등록과 똑같이 처리한다 (스택 삭제를 연결됨으로 잘못 알리지 않는다). 그 밖의 거절·관문도 그대로
    @staticmethod
    async def services_aws_account_attach_role(db:AsyncSession, a_id:int, role_arn:str, u_id:int|None=None, probe:bool=False):
        try:
            account=await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)
            external_id=decrypt_secret(account.external_id_encrypted)
            # 켬 모드에서 실패를 적어도 되는 경우 - 저장된 역할이 없거나 지금 확인하는 역할과 같을 때. 다른 ARN 의 실패는 이미 잘 연결된 역할을 건드리지 않는다
            may_record=account.role_arn is None or account.role_arn == role_arn

            try:
                session=await asyncio.to_thread(get_assumed_session, role_arn, external_id)
                verified_account_id=await asyncio.to_thread(get_account_id, session)

                message, rejected=await Aws_Account_Service.services_aws_account_role_gate(db, account.u_id, role_arn, verified_account_id)

                if message and not rejected:
                    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=message)

                if message:
                    if may_record:
                        await Aws_Account_Crud.crud_aws_account_update(db, a_id, {"status": "invalid", "last_error": message})
                        await db.commit()
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

                updated=await Aws_Account_Crud.crud_aws_account_update(db, a_id, {
                    "role_arn": role_arn,
                    "aws_account_id": verified_account_id,
                    "status": "verified",
                    "last_verified_at": datetime.now(timezone.utc),
                    "last_error": None,
                })

            except (ClientError, ParamValidationError) as e:
                if probe and account.role_arn is None and isinstance(e, ClientError) and e.response.get("Error", {}).get("Code") in ROLE_ASSUME_DENIED_CODES:
                    return account

                masked=Aws_Account_Service.services_aws_account_assume_error_text(e)

                if settings.auth_enabled:
                    # 켬 모드 - 붙인 역할은 관문을 거치기 전에는 저장하지 않는다. 확정 거절(AccessDenied·형식 오류)이 아니면(스로틀·만료·5xx) 확인 못 한 것이라 아무것도 바꾸지 않는다
                    definite=isinstance(e, ParamValidationError) or e.response.get("Error", {}).get("Code") in ROLE_ASSUME_REJECTED_CODES
                    if not definite:
                        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=MESSAGE_ROLE_ASSUME_UNKNOWN)

                    if may_record:
                        await Aws_Account_Crud.crud_aws_account_update(db, a_id, {"status": "invalid", "last_error": masked})
                        await db.commit()
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                        detail=f"AWS 역할을 확인하지 못했습니다 :{masked}")

                updated=await Aws_Account_Crud.crud_aws_account_update(db, a_id, {
                    "role_arn": role_arn,
                    "status": "invalid",
                    "last_error": masked,
                })
                await db.commit()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail=f"AWS 역할을 확인하지 못했습니다 :{masked}")

            await db.commit()
            await db.refresh(updated)
            return updated

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"AWS 계정 확인 실패 :{mask_text(str(e))[:200]}")


    # 한 행이 가리키는 AWS 계정 번호들 - 풀지 않은 원문(암호문)의 확인된 번호(aws_account_id)와 저장된 역할 ARN 에서 꺼낸 번호. 둘 다 없으면(pending) 빈 집합
    # 해독이 안 되는 값(키가 바뀜·손상·암호화 전 평문)이 하나라도 있으면 None - 그 행은 건너뛴다. 오류 문구는 어디에도 싣지 않는다
    @staticmethod
    def services_aws_account_known_numbers(aws_account_id_raw:str|None, role_arn_raw:str|None) -> set[str]|None:
        try:
            aws_account_id=decrypt_secret(aws_account_id_raw) if aws_account_id_raw else None
            role_arn=decrypt_secret(role_arn_raw) if role_arn_raw else None
        except Exception:
            return None

        numbers=set()

        if aws_account_id and ACCOUNT_ID_PATTERN.fullmatch(aws_account_id):
            numbers.add(aws_account_id)

        matched=ROLE_ARN_ACCOUNT_PATTERN.fullmatch(role_arn or "")

        if matched:
            numbers.add(matched.group(1))

        return numbers


    # 이 번호로 이미 연결한 내 AWS 계정 찾기 - 현재 사용자의 행만 본다 (aws_account_id 는 암호화 열이라 읽은 뒤 파이썬에서 비교). 여럿이면 verified 우선, 그다음 최신. 응답에 번호·ARN·ExternalId 는 없다
    # 새로 연결하면 역할이 새 ExternalId 로 바뀌어 기존 연결이 끊어지므로, 화면이 시작 전에 알려 준다 (막지는 않는다)
    @staticmethod
    async def services_aws_account_lookup(db:AsyncSession, aws_account_id:str, u_id:int|None=None) -> Aws_Account_Lookup_Read:
        try:
            accounts=await Aws_Account_Crud.crud_aws_account_get_lookup_rows(db, u_id)
            found=[a for a in accounts if aws_account_id in (Aws_Account_Service.services_aws_account_known_numbers(a.aws_account_id_raw, a.role_arn_raw) or ())]

            if not found:
                return Aws_Account_Lookup_Read(existing=None)

            best=sorted(found, key=lambda a: (a.status != "verified", -a.a_id))[0]
            return Aws_Account_Lookup_Read(existing=Aws_Account_Existing_Read(a_id=best.a_id, label=best.label, status=best.status))

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"AWS 계정 조회 실패 :{mask_text(str(e))[:200]}")


    # 시도 제한 검사 - 소유 404 다음, AWS 를 부르기 전에. 서로 다른 번호 10개/시간을 넘기면 429 (connect 와 역할 ARN 등록이 같은 사용자별 기록을 쓴다)
    @staticmethod
    async def services_aws_account_connect_limit(db:AsyncSession, a_id:int, aws_account_id:str, u_id:int|None=None) -> None:
        await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)
        retry_after=AWS_CONNECT_LIMITER.limiter_attempt_allow(u_id, aws_account_id)

        if retry_after:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                                detail=MESSAGE_CONNECT_LIMIT.format(minutes=max(1, -(-retry_after // 60))),
                                headers={"Retry-After": str(retry_after)})


    # 역할 ARN 등록 (PATCH) - ARN 에서 계정 번호를 꺼낼 수 있으면 connect 와 같은 시도 제한을 먼저 건다 (소유 404 → 429 → AWS). 꺼낼 수 없는 모양이면 제한 없이 예전 그대로
    @staticmethod
    async def services_aws_account_role_register(db:AsyncSession, a_id:int, role_arn:str, u_id:int|None=None):
        matched=ROLE_ARN_ACCOUNT_PATTERN.fullmatch(role_arn)

        if matched:
            await Aws_Account_Service.services_aws_account_connect_limit(db, a_id, matched.group(1), u_id)

        return await Aws_Account_Service.services_aws_account_attach_role(db, a_id, role_arn, u_id)


    # 계정 번호로 연결 - 번호로 위임 역할 ARN 을 만들어 역할 ARN 등록과 같은 검증(소유 404, 관문, 503)을 한다. 스택이 아직 없을 때의 AccessDenied 는 기록 없이 pending 그대로 (화면이 5초마다 다시 부른다)
    # 소유 404 다음, AWS 를 부르기 전에 시도 제한을 본다 - 사용자마다 서로 다른 번호 10개/시간 (같은 번호 반복은 세지 않는다). 넘으면 429
    @staticmethod
    async def services_aws_account_connect(db:AsyncSession, a_id:int, aws_account_id:str|None, u_id:int|None=None):
        if aws_account_id is None:
            account=await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)
            aws_account_id=AWS_CALLBACK_REGISTRY.registry_get(a_id)

            # 스택의 알림이 아직 안 왔다 - 기다리는 중 그대로 (번호를 넣은 연결 확인과 같은 모양)
            if aws_account_id is None:
                return account

        if not ACCOUNT_ID_PATTERN.fullmatch(aws_account_id):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail='AWS 계정 번호는 12자리 숫자입니다')

        await Aws_Account_Service.services_aws_account_connect_limit(db, a_id, aws_account_id, u_id)

        role_arn=f"arn:aws:iam::{aws_account_id}:role/{CFN_CROSS_ROLE_NAME}"
        return await Aws_Account_Service.services_aws_account_attach_role(db, a_id, role_arn, u_id, probe=True)


    # 콜백을 켠 서버인가 - 퀵 링크가 있고 콜백 주소가 맞을 때만 (화면이 번호 입력을 예비로 접는다)
    @staticmethod
    def services_aws_account_auto_connect() -> bool:
        return bool(Aws_Account_Service.services_aws_account_callback_url() and Aws_Account_Service.services_aws_account_template_url())


    # 스택의 함수가 보낸 계정 번호 받기 (인증 없음) - 번호는 힌트로 보관만 한다. 연결은 사용자가 확인을 누를 때(connect) 역할을 assume 해 본 뒤에만 된다
    # 존재 여부를 알려 주지 않으려고 틀린 ExternalId·없는 진행 번호·꺼진 기능은 모두 조용히 넘어간다 (호출 제한만 429)
    @staticmethod
    async def services_aws_account_callback(db:AsyncSession, setup_id:int, external_id:str, account_id:str, client_ip:str) -> None:
        if not AWS_CALLBACK_REGISTRY.registry_hit_allow(client_ip, setup_id):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=MESSAGE_CALLBACK_LIMIT, headers={"Retry-After": "60"})

        if not Aws_Account_Service.services_aws_account_auto_connect():
            return

        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, setup_id, None)

        # 아직 역할을 붙이지 않은 진행 중인 등록에만 받는다
        if account is None or account.role_arn is not None:
            return

        try:
            expected=decrypt_secret(account.external_id_encrypted)
        except Exception:
            return

        if not hmac.compare_digest(expected.encode("utf-8"), external_id.encode("utf-8")):
            return

        AWS_CALLBACK_REGISTRY.registry_report(setup_id, account_id)


    # 다시 확인 - 저장된 role_arn 그대로 재검증 ([다시 확인] 버튼)
    @staticmethod
    async def services_aws_account_reverify(db:AsyncSession, a_id:int, u_id:int|None=None):
        account=await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)

        if not account.role_arn:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail='아직 등록된 역할 ARN이 없습니다')

        return await Aws_Account_Service.services_aws_account_attach_role(db, a_id, account.role_arn, u_id)


    # 콘솔에 올린 우리 템플릿 파일 지우기 - cf-templates-* 버킷 안의 deploy_wizard_role.yaml 만. 버킷과 다른 파일은 우리 것이 아니라 건드리지 않는다
    @staticmethod
    def services_aws_account_template_files_delete(session:boto3.Session) -> int:
        s3=session.client("s3")
        files=Aws_Account_Service.services_aws_account_template_files_list(session)

        for bucket, key in files:
            s3.delete_object(Bucket=bucket, Key=key)

        return len(files)


    # 사용자 계정 S3 에 남아 있는 우리 템플릿 파일 목록 (버킷, 키) - 화면이 [템플릿 파일 삭제]를 보여줄지 정할 때도 쓴다
    @staticmethod
    def services_aws_account_template_files_list(session:boto3.Session) -> list[tuple[str, str]]:
        s3=session.client("s3")
        files=[]

        for bucket in s3.list_buckets()["Buckets"]:
            name=bucket["Name"]

            if not name.startswith(TEMPLATE_BUCKET_PREFIX):
                continue

            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name):
                files+=[(name, item["Key"]) for item in page.get("Contents", []) if item["Key"].endswith(f"-{TEMPLATE_FILE_NAME}")]

        return files


    # 템플릿 파일 삭제 ([템플릿 파일 삭제] 버튼) - 연결된 계정의 위임 세션으로 지운다. 연결·스택에는 영향 없음
    @staticmethod
    async def services_aws_account_template_cleanup(db:AsyncSession, a_id:int, u_id:int|None=None) -> dict:
        try:
            account=await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)

            if not account.role_arn:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail='아직 등록된 역할 ARN이 없습니다')

            session=await Aws_Account_Service.services_aws_account_build_session(db, a_id)
            deleted=await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_files_delete, session)

            return {'message': '템플릿 파일 삭제', 'deleted': deleted}

        except HTTPException:
            raise

        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("AccessDenied", "AccessDeniedException"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                    detail='이 연결의 역할에 템플릿 파일을 지울 권한이 없습니다. 최신 템플릿을 내려받아 CloudFormation 스택을 업데이트한 뒤 다시 시도하세요.')

            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"템플릿 파일 삭제 실패 :{mask_text(str(e))}")

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"템플릿 파일 삭제 실패 :{mask_text(str(e))}")


    # AWS 계정 연결 삭제 - 쓰던 배포는 남기고 연결만 뗀다. 남의 계정은 404
    # 켬 모드에서는 그 계정에 서비스·이미지가 남은 배포가 있으면 409 - 떼는 순간 우리가 그 리소스를 다시 못 내려 요금이 계속 나간다 (끔 모드는 지금처럼)
    @staticmethod
    async def services_aws_account_delete(db:AsyncSession, a_id:int, u_id:int|None=None) -> dict:
        try:
            await Aws_Account_Service.services_aws_account_get_by_id(db, a_id, u_id)

            # deploys 는 순환 임포트를 피하려고 여기서만 불러온다
            from features.deploys.services import Deploy_Service

            if settings.auth_enabled and await Deploy_Service.services_deploy_count_with_resources(db, a_id) > 0:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_AWS_RESOURCES_LEFT)

            # 남은 DB 자원(DB·스냅샷·비밀)은 연결을 끊기 전에 모은다 - 막지 않고 알리기만 한다 (끊은 뒤에는 어느 배포가 이 계정이었는지 잃는다)
            leftover_databases=await Deploy_Service.services_deploy_leftover_databases(db, a_id=a_id)

            await Deploy_Service.services_deploy_unlink_aws_account(db, a_id)
            await Connection_Crud.crud_connection_unlink_aws_account(db, a_id)

            await Aws_Account_Crud.crud_aws_account_delete(db, a_id)

            await db.commit()
            message=MESSAGE_AWS_DATABASES_LEFT.format(names=", ".join(leftover_databases)) if leftover_databases else 'AWS 계정 연결 삭제'
            return {'message': message, 'leftover_database_resources': leftover_databases}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"AWS 계정 삭제 실패 :{mask_text(str(e))}")


    # 사용자의 연결 블록·AWS 계정·GitHub 설치 기록 삭제 - 계정 삭제가 부른다. 기록만 지우고 AWS·GitHub 는 부르지 않는다 (CloudFormation 스택·앱 설치는 사용자가 직접). flush 까지
    @staticmethod
    async def services_account_forget_user(db:AsyncSession, u_id:int) -> int:
        # deploys 는 순환 임포트를 피하려고 여기서만 불러온다
        from features.deploys.services import Deploy_Service

        # 1. 이 계정·설치를 가리키던 다른 기록(주인 없는 옛 배포, 다른 사용자의 블록)은 먼저 뗀다 - 안 그러면 지운 id 가 재사용될 때 남의 자격증명을 쓰게 된다
        a_ids=Aws_Account_Crud.crud_aws_account_ids_by_u_id(u_id)
        g_ids=Github_Installation_Crud.crud_github_installation_ids_by_u_id(u_id)
        await Deploy_Service.services_deploy_unlink_aws_accounts(db, a_ids)
        await Deploy_Service.services_deploy_unlink_github_installations(db, g_ids)
        await Connection_Crud.crud_connection_unlink_aws_accounts(db, a_ids)
        await Connection_Crud.crud_connection_unlink_github_installations(db, g_ids)

        # 2. 기록 삭제
        blocks=await Connection_Crud.crud_connection_delete_by_u_id(db, u_id)
        accounts=await Aws_Account_Crud.crud_aws_account_delete_by_u_id(db, u_id)
        installations=await Github_Installation_Crud.crud_github_installation_delete_by_u_id(db, u_id)
        return blocks + accounts + installations


class Github_Service:

    # 설치 state 서명 키 - AUTH_JWT_KEY. 없으면(인증 끔 모드) SECRET_KEY 에서 용도 이름으로 HMAC 파생한 키 (새 환경변수 없이 동작). 둘 다 없으면 None
    @staticmethod
    def services_github_state_key() -> str|None:
        if settings.auth_jwt_key:
            return settings.auth_jwt_key

        if settings.secret_key:
            return hmac.new(settings.secret_key.encode("utf-8"), GH_STATE_KEY_LABEL, hashlib.sha256).hexdigest()

        return None


    # 브라우저 nonce 의 해시 - state 에는 이 값(nh)만 싣고 nonce 원문은 쿠키에만 둔다. 키가 없거나 nonce 모양이 아니면 None
    @staticmethod
    def services_github_nonce_hash(nonce:str|None) -> str|None:
        key=Github_Service.services_github_state_key()

        if not key or not isinstance(nonce, str) or not nonce or len(nonce) > GH_NONCE_MAX_LENGTH:
            return None

        digest=hmac.new(key.encode("utf-8"), GH_NONCE_HASH_LABEL + b":" + nonce.encode("utf-8"), hashlib.sha256).hexdigest()
        return digest[:32]


    # 쿠키의 nonce 가 state 의 nh 와 맞는가 - 상수 시간 비교. 없거나 모양이 다르면 어느 쪽이 틀렸는지 가리지 않고 False
    @staticmethod
    def services_github_nonce_match(nonce:str|None, nh:str|None) -> bool:
        if not isinstance(nh, str) or not GH_NONCE_HASH_PATTERN.fullmatch(nh):
            return False

        expected=Github_Service.services_github_nonce_hash(nonce)

        if expected is None:
            return False

        return hmac.compare_digest(expected.encode("ascii"), nh.encode("ascii"))


    # 설치 시작 티켓 만들기 - 인증된 설치 주소 API 가 (사용자, 블록)을 5분짜리 서명 JWT 로 싣는다. nonce 는 싣지 않는다 (/start 가 브라우저마다 새로 만든다)
    @staticmethod
    def services_github_ticket_issue(c_id:int|None, u_id:int|None) -> str:
        key=Github_Service.services_github_state_key()

        if not key:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail='GitHub 연결에 쓸 서명 키가 없습니다. 서버의 .env 에 AUTH_JWT_KEY 또는 SECRET_KEY 를 설정해야 합니다.')

        now=int(time.time())
        claims={"typ": GH_TICKET_TYPE, "u": u_id, "c": c_id, "iat": now, "exp": now + GH_TICKET_SECONDS}
        return jwt.encode(claims, key, algorithm=GH_STATE_ALGORITHM)


    # 설치 시작 티켓 확인 - 서명·만료·종류가 맞으면 (u_id, c_id), 아니면 None. 원문은 어디에도 남기지 않는다
    @staticmethod
    def services_github_ticket_decode(ticket:str|None) -> tuple[int|None, int|None]|None:
        key=Github_Service.services_github_state_key()

        if not key or not ticket or not isinstance(ticket, str):
            return None

        try:
            claims=jwt.decode(ticket, key, algorithms=[GH_STATE_ALGORITHM], options={"require": ["exp", "iat", "typ"]})
        except jwt.PyJWTError:
            return None

        if claims.get("typ") != GH_TICKET_TYPE:
            return None

        u_id, c_id=claims.get("u"), claims.get("c")

        # 정수 또는 None 만 (bool 은 int 의 하위형이라 따로 막는다)
        for value in (u_id, c_id):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                return None

        return u_id, c_id


    # 설치 state 만들기 - 누가(u, 끔 모드는 None) 어느 블록(c)에서 눌렀는지와 브라우저 nonce 의 해시(nh)를 서명한 15분짜리 JWT
    @staticmethod
    def services_github_state_issue(c_id:int|None, u_id:int|None, nh:str) -> str:
        key=Github_Service.services_github_state_key()

        if not key:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail='GitHub 연결에 쓸 서명 키가 없습니다. 서버의 .env 에 AUTH_JWT_KEY 또는 SECRET_KEY 를 설정해야 합니다.')

        now=int(time.time())
        claims={"typ": GH_STATE_TYPE, "u": u_id, "c": c_id, "nh": nh, "iat": now, "exp": now + GH_STATE_SECONDS}
        return jwt.encode(claims, key, algorithm=GH_STATE_ALGORITHM)


    # 설치 state 확인 - 서명·만료·종류·nh 모양이 맞으면 (u_id, c_id, nh), 아니면(위조·만료·옛 숫자 형식·nh 없는 옛 state) None. 원문은 어디에도 남기지 않는다
    @staticmethod
    def services_github_state_decode(state:str) -> tuple[int|None, int|None, str]|None:
        key=Github_Service.services_github_state_key()

        if not key or not state:
            return None

        try:
            claims=jwt.decode(state, key, algorithms=[GH_STATE_ALGORITHM], options={"require": ["exp", "iat", "typ"]})
        except jwt.PyJWTError:
            return None

        u_id, c_id, nh=claims.get("u"), claims.get("c"), claims.get("nh")

        if claims.get("typ") != GH_STATE_TYPE:
            return None

        # 정수 또는 None 만 (bool 은 int 의 하위형이라 따로 막는다)
        for value in (u_id, c_id):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                return None

        if not isinstance(nh, str) or not GH_NONCE_HASH_PATTERN.fullmatch(nh):
            return None

        return u_id, c_id, nh


    # 설치 주장 state 만들기 - 사용자(u)·블록(c)·이번 installation_id(i)·브라우저 nonce 해시(nh)를 한 덩어리로 서명한 15분짜리 JWT. gh_state 와 같은 키, 종류(typ)만 다르다
    @staticmethod
    def services_github_claim_state_issue(u_id:int, c_id:int|None, installation_id:int, nh:str) -> str:
        key=Github_Service.services_github_state_key()

        if not key:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail='GitHub 연결에 쓸 서명 키가 없습니다. 서버의 .env 에 AUTH_JWT_KEY 또는 SECRET_KEY 를 설정해야 합니다.')

        now=int(time.time())
        claims={"typ": GH_CLAIM_STATE_TYPE, "u": u_id, "c": c_id, "i": installation_id, "nh": nh, "iat": now, "exp": now + GH_CLAIM_STATE_SECONDS}
        return jwt.encode(claims, key, algorithm=GH_STATE_ALGORITHM)


    # 설치 주장 state 확인 - 서명·만료·종류·u·i·nh 가 맞으면 (u_id, c_id, installation_id, nh), 하나라도 어긋나면 None. 원문은 어디에도 남기지 않는다
    @staticmethod
    def services_github_claim_state_decode(state:str|None) -> tuple[int, int|None, int, str]|None:
        key=Github_Service.services_github_state_key()

        if not key or not state:
            return None

        try:
            claims=jwt.decode(state, key, algorithms=[GH_STATE_ALGORITHM], options={"require": ["exp", "iat", "typ"]})
        except jwt.PyJWTError:
            return None

        if claims.get("typ") != GH_CLAIM_STATE_TYPE:
            return None

        u_id, c_id, installation_id, nh=claims.get("u"), claims.get("c"), claims.get("i"), claims.get("nh")

        # u·i 는 반드시 정수, c 는 정수 또는 None (bool 은 int 의 하위형이라 따로 막는다)
        for value in (u_id, installation_id):
            if not isinstance(value, int) or isinstance(value, bool):
                return None

        if c_id is not None and (not isinstance(c_id, int) or isinstance(c_id, bool)):
            return None

        if not isinstance(nh, str) or not GH_NONCE_HASH_PATTERN.fullmatch(nh):
            return None

        return u_id, c_id, installation_id, nh


    # GitHub App 설치 시작 주소 - 우리 서버의 /start 상대 주소(티켓 포함)를 돌려준다. 클라이언트는 이 주소를 설치할 브라우저로 열기만 하고, 그 브라우저가 nonce 쿠키를 받은 뒤 GitHub 설치 화면으로 간다
    @staticmethod
    def services_github_install_url(c_id:int|None, u_id:int|None) -> str:
        # 앱 등록은 서비스 운영자가 한 번 하는 일이다. 안 돼 있으면 깨진 GitHub 주소로 보내지 말고 여기서 알린다
        if not settings.github_app_slug:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail='GitHub 연결이 아직 준비되지 않았습니다. 서비스 운영자가 GitHub App을 등록하고 서버의 .env 에 GITHUB_APP_ID, GITHUB_APP_SLUG, 개인 키를 설정해야 합니다.')

        # 켬 모드는 설치를 저장하기 전에 GitHub 사용자 인증으로 접근을 확인한다 - 그 설정이 없으면 시작하게 두지 않는다
        if settings.auth_enabled and not settings.github_oauth_ready:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail='GitHub 연결 확인 설정이 없습니다. 서비스 운영자가 GitHub App 의 Client ID·Client secret 을 서버 .env 의 GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET 에 넣어야 합니다.')

        return f"{GH_START_PATH}?t={quote(Github_Service.services_github_ticket_issue(c_id, u_id), safe='')}"


    # 설치 주소 (라우터용) - c_id 를 주면 내 블록인지 먼저 본다 (남의 블록 404)
    @staticmethod
    async def services_github_install_url_owned(db:AsyncSession, c_id:int|None, u_id:int|None) -> str:
        if c_id is not None:
            await Connection_Service.services_connection_get_by_id(db, c_id, u_id)

        return Github_Service.services_github_install_url(c_id, u_id)


    # 설치 시작 (/start) - 티켓을 확인하고 이 브라우저용 nonce 를 새로 만들어 (GitHub 설치 화면 주소, nonce)를 돌려준다. 라우터가 nonce 를 쿠키로 굽는다
    # 티켓 불량·만료·종류 다름·설정 없음·그 사이 탈퇴한 사용자 -> None (라우터가 github_error 로 보낸다, 이유는 가리지 않는다). 이 레그는 GitHub 를 부르지 않는다
    @staticmethod
    async def services_github_start(db:AsyncSession, ticket:str|None) -> tuple[str, str]|None:
        decoded=Github_Service.services_github_ticket_decode(ticket)

        if decoded is None:
            return None
        u_id, c_id=decoded

        if not settings.github_app_slug:
            return None

        if settings.auth_enabled:
            if u_id is None or not settings.github_oauth_ready:
                return None

            from features.auth.services import Auth_Service
            if not await Auth_Service.services_auth_user_active(db, u_id):
                return None

        nonce=py_secrets.token_urlsafe(32)
        nh=Github_Service.services_github_nonce_hash(nonce)

        if nh is None:
            return None

        # GitHub 가 콜백에 state 를 그대로 돌려준다 - 콜백이 서명과 nonce 를 확인해 그 사용자에게 설치를 주고 그 블록에 잇는다
        state=Github_Service.services_github_state_issue(c_id, u_id, nh)
        return f"https://github.com/apps/{settings.github_app_slug}/installations/new?state={state}", nonce


    # 콜백이 돌려준 주소가 GitHub authorize 로 이어지는 중간 레그인가 - 그렇지 않으면 흐름이 끝난 것이라 nonce 쿠키를 지운다
    @staticmethod
    def services_github_flow_continues(location:str) -> bool:
        return location.startswith(GITHUB_AUTHORIZE_URL + "?")


    # 설치 콜백 (Setup URL 레그) - state 를 확인한다. 돌아갈 주소(우리 화면 또는 GitHub authorize)를 돌려준다
    # state 가 있으면(두 모드 모두) 쿠키 nonce(nonce)가 state 의 nh 와 맞아야 한다 - 안 맞거나 쿠키가 없으면 저장 없이 github_error (어느 검사가 걸렸는지는 가리지 않는다)
    # 끔 모드: 지금처럼 바로 저장 (state 없음도 받는다). 켬 모드: 저장하지 않고 installation_id 를 실은 gh_claim state 로 GitHub authorize 로 보낸다 - 저장은 OAuth 콜백 레그가 한다
    # 서명 불량·만료·옛 숫자 state -> 저장 없이 github_error. 이미 다른 사용자의 설치 -> 그대로 두고 github_taken (브라우저 리다이렉트라 409 대신)
    # 켬 모드에서 state 없이 setup_action=update 로 온 것은 GitHub 가 설치 변경 뒤 돌려보낸 것이라 오류로 보지 않고 아무것도 저장하지 않은 채 /accounts 로 보낸다
    @staticmethod
    async def services_github_callback(db:AsyncSession, installation_id:int|None, state:str|None, setup_action:str|None=None, nonce:str|None=None) -> str:
        nh=None

        if state is None:
            if settings.auth_enabled:
                return GH_CALLBACK_NEUTRAL if setup_action == GH_SETUP_ACTION_UPDATE else GH_CALLBACK_ERROR
            u_id, c_id=None, None

        else:
            decoded=Github_Service.services_github_state_decode(state)

            if decoded is None:
                return GH_CALLBACK_ERROR
            u_id, c_id, nh=decoded

            # 이 state 를 시작한 브라우저인가 (D7) - 다른 브라우저가 연 주소·훔친 state 는 여기서 멈춘다
            if not Github_Service.services_github_nonce_match(nonce, nh):
                return GH_CALLBACK_ERROR

        if settings.auth_enabled and u_id is None:
            return GH_CALLBACK_ERROR

        # 조직 소유자 승인을 기다리는 중 - 저장할 설치가 아직 없다 (켬 모드만)
        if settings.auth_enabled and setup_action == GH_SETUP_ACTION_REQUEST:
            return GH_CALLBACK_REQUESTED

        if installation_id is None:
            return GH_CALLBACK_ERROR

        if settings.auth_enabled and not settings.github_oauth_ready:
            return GH_CALLBACK_UNVERIFIED

        # 주인 확인은 GitHub 에 묻기 전에 - 주인 없는 옛 설치도 남의 것으로 본다 (주인 지정은 이전 스크립트가 한다)
        existing=await Github_Installation_Crud.crud_github_installation_get_by_installation_id(db, installation_id)
        if existing and u_id is not None and existing.u_id != u_id:
            return GH_CALLBACK_TAKEN

        # 켬 모드 - installation_id 는 위조할 수 있다(G4e). 저장하지 않고 사용자 인증으로 보낸다. 이 레그는 GitHub 를 부르지 않는다(주소만 만든다)
        if settings.auth_enabled:
            claim_state=Github_Service.services_github_claim_state_issue(u_id, c_id, installation_id, nh)

            try:
                return Github_Oauth.github_oauth_authorize_url(claim_state)
            except Github_Oauth_Error:
                return GH_CALLBACK_UNVERIFIED

        return await Github_Service.services_github_installation_save(db, installation_id, u_id, c_id)


    # 설치 콜백 (OAuth Callback URL 레그, 켬 모드만) - code 를 사용자 토큰으로 바꿔 GET /user/installations 에 state 의 i 가 있을 때만 저장한다
    # 쿼리의 installation_id 는 받지 않는다 (state 에 묶인 값만 쓴다). 토큰은 지역 변수로만 쓰고 끝나면 폐기한다. 확인하지 못한 모든 경우 -> 저장 없이 github_unverified
    # 쿠키 nonce(nonce)가 state 의 nh 와 맞아야 한다 (D7) - 안 맞거나 쿠키가 없으면 GitHub 를 부르기 전에 github_error
    @staticmethod
    async def services_github_oauth_callback(db:AsyncSession, code:str|None, state:str|None, nonce:str|None=None) -> str:
        if not settings.auth_enabled:
            return GH_CALLBACK_ERROR

        decoded=Github_Service.services_github_claim_state_decode(state)

        if decoded is None:
            return GH_CALLBACK_ERROR
        u_id, c_id, installation_id, nh=decoded

        if not Github_Service.services_github_nonce_match(nonce, nh):
            return GH_CALLBACK_ERROR

        # 서명 state 는 15분 동안 살아 있으니 그 사이 탈퇴·삭제된 사용자의 주장은 받지 않는다 (GitHub 를 부르기 전에)
        from features.auth.services import Auth_Service
        if not await Auth_Service.services_auth_user_active(db, u_id):
            return GH_CALLBACK_ERROR

        if not code or not settings.github_oauth_ready:
            return GH_CALLBACK_UNVERIFIED

        existing=await Github_Installation_Crud.crud_github_installation_get_by_installation_id(db, installation_id)
        if existing and existing.u_id != u_id:
            return GH_CALLBACK_TAKEN

        token=None
        try:
            token=await Github_Oauth.github_oauth_exchange_code(code)
            accessible=await Github_Oauth.github_oauth_installation_ids(token)

        except Github_Oauth_Error:
            return GH_CALLBACK_UNVERIFIED

        finally:
            if token:
                await Github_Oauth.github_oauth_revoke(token)

        if installation_id not in accessible:
            return GH_CALLBACK_UNVERIFIED

        # 확인한 뒤의 조회·저장 실패는 브라우저에 JSON 500 을 보이지 않고 우리 화면으로 돌려보낸다 (오류 문구는 싣지 않는다)
        try:
            return await Github_Service.services_github_installation_save(db, installation_id, u_id, c_id, verified=True)

        except Exception:
            await db.rollback()
            return GH_CALLBACK_ERROR


    # 설치 저장 - 앱 설치 정보를 조회해 저장하고 블록에 잇는다. 같은 설치를 동시에 처음 저장하려던 다른 사용자가 먼저 저장했으면 그대로 두고 github_taken
    @staticmethod
    async def services_github_installation_save(db:AsyncSession, installation_id:int, u_id:int|None, c_id:int|None, verified:bool=False) -> str:
        installation=await Github_Service.services_github_installation_upsert(db, installation_id, u_id, verified)

        # 같은 설치를 동시에 처음 저장하려던 다른 사용자의 콜백이 먼저 저장했을 수 있다 - 다시 읽은 주인이 다르면 그대로 두고 github_taken
        if u_id is not None and installation.u_id != u_id:
            return GH_CALLBACK_TAKEN

        if c_id is not None:
            await Connection_Service.services_connection_link_github(db, c_id, installation.g_id, u_id)

        return GH_CALLBACK_OK


    # 앱 전체 JWT - 개인키로 서명. 설치별 토큰을 받을 때만 쓴다 (기획서 03장 - 권한은 최소로)
    @staticmethod
    def services_github_app_jwt() -> str:
        now=int(time.time())
        # exp 는 GitHub 시계 기준 10분을 넘으면 401 ("exp is too far in the future") - 딱 600초면 내 시계가 조금만 빨라도 거부된다 (2026-12-06 실제 확인, 2초 차이). 9분으로 여유를 둔다
        payload={"iat": now - 60, "exp": now + 540, "iss": settings.github_app_id}
        return jwt.encode(payload, settings.github_app_private_key, algorithm="RS256")


    # 설치 정보 조회 - 계정 이름·설치 범위를 알아야 화면에 보여줄 수 있다
    @staticmethod
    async def services_github_installation_fetch(installation_id:int) -> dict:
        app_jwt=Github_Service.services_github_app_jwt()

        async with httpx.AsyncClient() as client:
            response=await client.get(
                f"https://api.github.com/app/installations/{installation_id}",
                headers={"Authorization": f"Bearer {app_jwt}", "Accept": "application/vnd.github+json"})
            response.raise_for_status()
            return response.json()


    # 설치 정보 저장 - GitHub 콜백에서 installation_id 만 받아서 나머지는 조회해 채운다. 새 설치의 주인은 u_id. verified 면 사용자 인증으로 접근을 확인한 시각을 적는다
    # 같은 새 설치를 동시에 저장하려다 유일 제약(installation_id)에 걸리면 되돌리고 먼저 저장된 줄을 다시 읽어 돌려준다 (호출한 쪽이 주인을 비교한다)
    @staticmethod
    async def services_github_installation_upsert(db:AsyncSession, installation_id:int, u_id:int|None=None, verified:bool=False):
        try:
            data=await Github_Service.services_github_installation_fetch(installation_id)
            account=data.get("account") or {}

            installation=await Github_Installation_Crud.crud_github_installation_upsert(
                db, installation_id, account.get("login", "unknown"), account.get("type"), data.get("repository_selection"), u_id,
                datetime.now(timezone.utc).replace(tzinfo=None) if verified else None)

            await db.commit()
            await db.refresh(installation)
            return installation

        except HTTPException:
            raise

        except IntegrityError:
            await db.rollback()
            saved=await Github_Installation_Crud.crud_github_installation_get_by_installation_id(db, installation_id)
            if saved is None:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="GitHub 설치 확인 실패 :저장이 겹쳤지만 저장된 설치를 찾지 못했습니다")
            return saved

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"GitHub 설치 확인 실패 :{mask_text(str(e))}")


    # 클론에 쓸 짧은 수명 토큰 (~1시간) - 저장하지 않고 매번 새로 받는다. HTTPException 은 던지지 않는다
    @staticmethod
    async def services_github_installation_token(installation_id:int, permissions:dict|None=None) -> str:
        app_jwt=Github_Service.services_github_app_jwt()
        body={"permissions": permissions or {"contents": "read", "metadata": "read"}}

        try:
            async with httpx.AsyncClient() as client:
                response=await client.post(
                    f"https://api.github.com/app/installations/{installation_id}/access_tokens",
                    headers={"Authorization": f"Bearer {app_jwt}", "Accept": "application/vnd.github+json"},
                    json=body)
                response.raise_for_status()
                return response.json()["token"]

        except httpx.HTTPStatusError as e:
            # 응답 코드를 붙인다 - 401(앱 키·시계), 403(정지·권한), 404(설치 없음)를 구분해야 원인을 찾는다 (2026-12-06)
            raise ValueError(f"GitHub 연결이 끊어졌습니다. 다시 설치해 주세요. (GitHub 응답 {e.response.status_code})") from e


    # 배포에 저장된 g_id(우리 번호)로 설치 토큰 받기 - GitHub API 는 GitHub 의 installation_id 를 받으므로 반드시 여기서 바꿔 준다
    # 다른 기능(deploys, watches)은 이 함수만 쓴다. g_id 를 services_github_installation_token 에 그대로 넘기면 404 로 실패한다 (2026-10-07 실제 계정에서 발견)
    @staticmethod
    async def services_github_token_by_g_id(db:AsyncSession, g_id:int) -> str:
        installation=await Github_Installation_Crud.crud_github_installation_get_by_id(db, g_id)

        if not installation:
            raise ValueError("GitHub 연결이 끊어졌습니다. 다시 설치해 주세요.")

        return await Github_Service.services_github_installation_token(installation.installation_id)


    # GitHub 설치 소유 확인 - 없거나 남의 것이면 404 (존재를 숨긴다). u_id 가 None(인증 끔)이면 있는지만 본다. 다른 기능(deploys, advice)이 부른다
    @staticmethod
    async def services_github_assert_owned(db:AsyncSession, g_id:int, u_id:int|None):
        installation=await Github_Installation_Crud.crud_github_installation_get_by_id(db, g_id, u_id)

        if not installation:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail='해당 id의 GitHub 설치가 없습니다')

        return installation


    # 연결 확인 - 설치 토큰을 실제로 받아 접근 가능한 레포를 세어 본다 (연결 직후와 [연결 확인] 버튼). 남의 설치는 GitHub 에 묻기 전에 404
    @staticmethod
    async def services_github_installation_check(db:AsyncSession, g_id:int, u_id:int|None=None) -> Github_Installation_Check:
        installation=await Github_Service.services_github_assert_owned(db, g_id, u_id)

        try:
            token=await Github_Service.services_github_installation_token(installation.installation_id)

            async with httpx.AsyncClient() as client:
                response=await client.get(
                    "https://api.github.com/installation/repositories",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                    params={"per_page": 5})
                response.raise_for_status()
                data=response.json()

        except (ValueError, httpx.HTTPError) as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"GitHub 연결을 확인하지 못했습니다 :{mask_text(str(e))}")

        return Github_Installation_Check(
            g_id=g_id, account_login=installation.account_login, repository_selection=installation.repository_selection,
            repository_count=data.get("total_count", 0),
            repositories=[repo["full_name"] for repo in data.get("repositories", [])])


    # 설치가 읽을 수 있는 레포 전부 - 새 배포 폼이 주소 입력창의 목록으로 보여준다 (100개씩, 최대 1000개). 남의 설치는 GitHub 에 묻기 전에 404
    @staticmethod
    async def services_github_installation_repositories(db:AsyncSession, g_id:int, u_id:int|None=None) -> list[Github_Repository_Read]:
        installation=await Github_Service.services_github_assert_owned(db, g_id, u_id)

        repositories=[]

        try:
            token=await Github_Service.services_github_installation_token(installation.installation_id)

            async with httpx.AsyncClient() as client:
                for page in range(1, 11):
                    response=await client.get(
                        "https://api.github.com/installation/repositories",
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                        params={"per_page": 100, "page": page})
                    response.raise_for_status()
                    data=response.json()
                    found=data.get("repositories", [])
                    repositories+=found

                    if len(found) < 100 or len(repositories) >= data.get("total_count", 0):
                        break

        except (ValueError, httpx.HTTPError) as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"GitHub 레포 목록을 불러오지 못했습니다 :{mask_text(str(e))}")

        return [Github_Repository_Read(full_name=repo["full_name"],
                                       html_url=repo.get("html_url") or f"https://github.com/{repo['full_name']}",
                                       private=repo.get("private", False), default_branch=repo.get("default_branch"))
                for repo in repositories]


    # 전 GitHub 설치 조회 - u_id 를 주면 그 사용자 것만
    @staticmethod
    async def services_github_installation_get_all(db:AsyncSession, u_id:int|None=None):
        return await Github_Installation_Crud.crud_github_installation_get_all(db, u_id)


    # GitHub 연결 삭제 - 앱 제거는 사용자가 github.com에서 직접 한다 (회수 가능하게, 기획서 03장). 남의 설치는 404
    @staticmethod
    async def services_github_installation_delete(db:AsyncSession, g_id:int, u_id:int|None=None) -> dict:
        try:
            await Github_Service.services_github_assert_owned(db, g_id, u_id)

            # deploys 는 순환 임포트를 피하려고 여기서만 불러온다
            from features.deploys.services import Deploy_Service
            await Deploy_Service.services_deploy_unlink_github_installation(db, g_id)
            await Connection_Crud.crud_connection_unlink_github_installation(db, g_id)

            await Github_Installation_Crud.crud_github_installation_delete(db, g_id)

            await db.commit()
            return {'message': 'GitHub 연결 삭제'}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"GitHub 연결 삭제 실패 :{mask_text(str(e))}")


# 연결 블록 - 화면이 "AWS 계정 하나 + GitHub 설치 하나"를 한 묶음으로 다룬다
class Connection_Service:

    # 화면용으로 조립 - 블록에 이어진 AWS 계정·GitHub 설치를 함께 담는다
    @staticmethod
    async def services_connection_to_read(db:AsyncSession, connection) -> Connection_Read:
        account=await Aws_Account_Crud.crud_aws_account_get_by_id(db, connection.aws_account_id) if connection.aws_account_id else None
        installation=(await Github_Installation_Crud.crud_github_installation_get_by_id(db, connection.github_installation_id)
                      if connection.github_installation_id else None)

        return Connection_Read(c_id=connection.c_id, label=connection.label, aws=account, github=installation)


    # 연결 블록 c_id 조회 - 없거나 남의 것이면 404 (존재를 숨긴다). u_id 가 None(인증 끔)이면 있는지만 본다
    @staticmethod
    async def services_connection_get_by_id(db:AsyncSession, c_id:int, u_id:int|None=None):
        connection=await Connection_Crud.crud_connection_get_by_id(db, c_id, u_id)

        if not connection:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail='해당 id의 연결 블록이 없습니다')

        return connection


    # 전 블록 조회 - 블록이 하나도 없는데 AWS 계정만 남아 있으면(블록 도입 전에 연결한 것) 여기서 블록을 만들어 준다
    # 블록이 있을 때 어느 블록에도 안 이어진 계정은 그대로 둔다 - 블록의 AWS 상자에서 넘겨 보고 [선택]할 수 있다
    # u_id 를 주면 그 사용자의 블록·계정·설치만 보고, 새 블록의 주인은 계정의 주인이다
    @staticmethod
    async def services_connection_get_all(db:AsyncSession, u_id:int|None=None) -> list[Connection_Read]:
        try:
            connections=await Connection_Crud.crud_connection_get_all(db, u_id)
            orphans=await Aws_Account_Crud.crud_aws_account_get_all(db, u_id) if not connections else []

            if orphans:
                # 데이터가 AWS 하나·GitHub 하나뿐이면 한 쌍으로 본다. 그 밖에는 GitHub 를 사용자가 블록에서 고른다
                installations=await Github_Installation_Crud.crud_github_installation_get_all(db, u_id)
                pair_g_id=installations[0].g_id if len(orphans) == 1 and len(installations) == 1 else None

                for account in reversed(orphans):
                    new_connection=await Connection_Crud.crud_connection_create(db, account.label, account.a_id, account.u_id)

                    if pair_g_id:
                        await Connection_Crud.crud_connection_update(db, new_connection.c_id, {"github_installation_id": pair_g_id})

                await db.commit()
                connections=await Connection_Crud.crud_connection_get_all(db, u_id)

            return [await Connection_Service.services_connection_to_read(db, connection) for connection in connections]

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"연결 블록 조회 실패 :{mask_text(str(e))}")


    # 블록 생성 ([+] 버튼) - 빈 블록을 만든다. AWS·GitHub 는 블록 안에서 하나씩 연결한다. 주인은 u_id
    @staticmethod
    async def services_connection_create(db:AsyncSession, payload:Connection_Create, u_id:int|None=None) -> Connection_Read:
        try:
            new_connection=await Connection_Crud.crud_connection_create(db, payload.label, u_id=u_id)

            await db.commit()
            await db.refresh(new_connection)
            return await Connection_Service.services_connection_to_read(db, new_connection)

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"연결 블록 생성 실패 :{mask_text(str(e))}")


    # 블록의 AWS 연결 시작 - 블록 이름으로 AWS 계정을 만들어 잇고, 스택을 만들 때 쓸 값을 한 번만 돌려준다. 남의 블록은 AWS 에 묻기 전에 404
    @staticmethod
    async def services_connection_create_aws(db:AsyncSession, c_id:int, u_id:int|None=None) -> Aws_Account_Setup:
        connection=await Connection_Service.services_connection_get_by_id(db, c_id, u_id)

        if connection.aws_account_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail='이 블록에는 이미 AWS 계정이 있습니다. 다시 시작하려면 먼저 AWS 연결을 해제하세요.')

        setup=await Aws_Account_Service.services_aws_account_create(db, Aws_Account_Create(label=connection.label), connection.u_id)

        try:
            await Connection_Crud.crud_connection_update(db, c_id, {"aws_account_id": setup.a_id})
            await db.commit()
            return setup

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"AWS 계정 연결 실패 :{mask_text(str(e))}")


    # 블록에 AWS 계정·GitHub 설치를 잇거나 뗀다 - 이미 연결한 것을 [선택]하거나 [연결 해제]. 보내지 않은 쪽은 건드리지 않는다
    # AWS 계정도 GitHub 설치처럼 여러 블록이 같은 것을 가리킬 수 있다. 블록과 잇는 계정·설치 모두 u_id 의 것이어야 한다 (남의 것 404)
    @staticmethod
    async def services_connection_update(db:AsyncSession, c_id:int, payload:Connection_Update, u_id:int|None=None) -> Connection_Read:
        try:
            await Connection_Service.services_connection_get_by_id(db, c_id, u_id)
            update_data=payload.model_dump(exclude_unset=True)

            if update_data.get("aws_account_id") is not None:
                await Aws_Account_Service.services_aws_account_assert_owned(db, update_data["aws_account_id"], u_id)

            if update_data.get("github_installation_id") is not None:
                await Github_Service.services_github_assert_owned(db, update_data["github_installation_id"], u_id)

            update_connection=await Connection_Crud.crud_connection_update(db, c_id, update_data)

            await db.commit()
            await db.refresh(update_connection)
            return await Connection_Service.services_connection_to_read(db, update_connection)

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"연결 블록 수정 실패 :{mask_text(str(e))}")


    # GitHub 설치 콜백에서 - state 로 돌아온 블록에 방금 설치를 잇는다. 블록이 없거나 u_id 의 것이 아니면 조용히 넘어간다 (설치 자체는 저장됐다)
    @staticmethod
    async def services_connection_link_github(db:AsyncSession, c_id:int, g_id:int, u_id:int|None=None) -> None:
        if not await Connection_Crud.crud_connection_get_by_id(db, c_id, u_id):
            return

        connection=await Connection_Crud.crud_connection_update(db, c_id, {"github_installation_id": g_id})

        if connection:
            await db.commit()


    # 블록 삭제 - 이 블록의 AWS 계정 연결도 함께 지운다(다른 블록이 같이 쓰는 계정은 남긴다). GitHub 설치는 남긴다. AWS 스택·GitHub 앱은 건드리지 않는다
    # 같이 쓰는지는 주인과 상관없이 모든 블록에서 본다 (남이 쓰는 계정을 지우지 않게). 남의 블록은 404
    @staticmethod
    async def services_connection_delete(db:AsyncSession, c_id:int, u_id:int|None=None) -> dict:
        connection=await Connection_Service.services_connection_get_by_id(db, c_id, u_id)
        deleted_account=None

        if connection.aws_account_id:
            shared=[other for other in await Connection_Crud.crud_connection_get_all(db)
                    if other.c_id != c_id and other.aws_account_id == connection.aws_account_id]

            if not shared:
                deleted_account=await Aws_Account_Service.services_aws_account_delete(db, connection.aws_account_id, u_id)

        try:
            await Connection_Crud.crud_connection_delete(db, c_id)

            await db.commit()
            # 계정 연결을 같이 지웠으면 남은 DB 자원 안내를 그대로 전한다
            if deleted_account and deleted_account.get('leftover_database_resources'):
                return {**deleted_account, 'message': '연결 블록 삭제. ' + deleted_account['message']}
            return {'message': '연결 블록 삭제', 'leftover_database_resources': []}

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"연결 블록 삭제 실패 :{mask_text(str(e))}")
