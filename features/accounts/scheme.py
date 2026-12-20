from pydantic import BaseModel, Field
from datetime import datetime
from typing import Annotated


class Aws_Account_Create(BaseModel):
    label: Annotated[str, Field(max_length=100)]
    region: str | None = None


# POST 응답 전용 - 생성 직후에만 평문 external_id 를 보여준다. 이후로는 다시 노출하지 않는다
class Aws_Account_Setup(BaseModel):
    a_id: int
    label: str
    external_id: str
    our_account_id: str
    template_download_url: str
    stack_create_url: str
    # CloudFormation 퀵 생성 링크 - 템플릿 주소(AWS_TEMPLATE_URL)가 없으면 null. ExternalId 가 들어 있어 이 응답에서만 보여준다
    quick_create_url: str | None = None
    # 스택이 만들어질 때 서버가 계정 번호를 저절로 받는가 - true 면 화면이 번호 입력을 예비로 접는다
    auto_connect: bool = False


# 사용자 계정의 스택이 최신 템플릿인지 - update_needed 면 화면이 "스택 업데이트 필요"를 띄운다
class Aws_Account_Template_Status(BaseModel):
    a_id: int
    current_version: int
    latest_version: int
    update_needed: bool
    # 사용자 계정 S3 에 남아 있는 업로드 사본 수 - 0 이면 지울 것이 없다
    template_file_count: int
    template_download_url: str
    stack_list_url: str


class Aws_Account_Role_Attach(BaseModel):
    role_arn: Annotated[str, Field(max_length=255)]


# 계정 번호 입력 - 12자리 숫자만. 역할 ARN 은 서버가 이 번호와 고정 역할 이름으로 만든다
# 번호를 비우면(null) 스택의 콜백이 알려 준 번호를 쓴다
class Aws_Account_Connect(BaseModel):
    aws_account_id: Annotated[str, Field(pattern=r"^[0-9]{12}$")] | None = None


# 스택의 함수가 보내는 알림 - 계정 번호 힌트일 뿐이다 (연결은 서버가 역할을 직접 assume 해 본 뒤에만 된다)
class Aws_Account_Callback(BaseModel):
    setup_id: Annotated[int, Field(ge=1, le=2147483647)]
    external_id: Annotated[str, Field(min_length=1, max_length=200)]
    account_id: Annotated[str, Field(pattern=r"^[0-9]{12}$")]


# 계정 번호로 내 기존 연결 찾기 - 12자리 숫자만
class Aws_Account_Lookup(BaseModel):
    aws_account_id: Annotated[str, Field(pattern=r"^[0-9]{12}$")]


# 찾은 내 기존 연결 - 이름과 상태만. 번호·역할 ARN·ExternalId 는 싣지 않는다
class Aws_Account_Existing_Read(BaseModel):
    a_id: int
    label: str
    status: str


# 없으면 existing 이 null
class Aws_Account_Lookup_Read(BaseModel):
    existing: Aws_Account_Existing_Read | None = None


class Aws_Account_Read(BaseModel):
    a_id: int
    label: str
    role_arn: str | None = None
    aws_account_id: str | None = None
    region: str | None = None
    status: str
    last_verified_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
    # external_id_encrypted 는 절대 포함하지 않는다


# 설치가 읽을 수 있는 레포 하나 - 새 배포 폼이 주소 입력창의 목록으로 보여준다
class Github_Repository_Read(BaseModel):
    full_name: str
    html_url: str
    private: bool = False
    default_branch: str | None = None


# 연결 확인 결과 - 설치 토큰으로 실제 접근해 본 것. repositories 는 앞의 몇 개만
class Github_Installation_Check(BaseModel):
    g_id: int
    account_login: str
    repository_selection: str | None = None
    repository_count: int
    repositories: list[str]


# 설치는 GitHub 콜백에서 서버가 직접 만든다 - 별도 Create 스키마 없음
class Github_Installation_Read(BaseModel):
    g_id: int
    installation_id: int
    account_login: str
    account_type: str | None = None
    repository_selection: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class Connection_Create(BaseModel):
    label: Annotated[str, Field(min_length=1, max_length=100)]


# 블록에 AWS 계정·GitHub 설치를 잇거나(id) 뗀다(null). 보내지 않은 쪽은 그대로 둔다
class Connection_Update(BaseModel):
    aws_account_id: int | None = None
    github_installation_id: int | None = None


# 연결 블록 - AWS 계정과 GitHub 설치를 한 묶음으로. 아직 연결 전인 쪽은 null
class Connection_Read(BaseModel):
    c_id: int
    label: str
    aws: Aws_Account_Read | None = None
    github: Github_Installation_Read | None = None
