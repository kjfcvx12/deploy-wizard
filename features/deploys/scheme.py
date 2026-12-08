from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, field_validator
from datetime import datetime
from typing import Annotated, Literal
import json

from features.explains.scheme import Explain_Result
from features.databases.scheme import Database_Read


class Deploy_Base(BaseModel):
    repo_url: Annotated[str, Field(max_length=255)]
    branch: Annotated[str | None, Field(max_length=100)] = None


class Deploy_Create(Deploy_Base):
    # M6 - 연결된 계정. 없으면 개발 세션 + public 클론 (M1~M5 그대로)
    aws_account_id: int | None = None
    github_installation_id: int | None = None

    # 비용 확인 - 모두 선택. 타입은 엄격하게 받고(글자 숫자·불리언 거절), 범위·조합은 서비스가 한국어 400 으로 검사한다
    cpu: StrictStr | None = None
    memory: StrictStr | None = None
    min_tasks: StrictInt | None = None
    max_tasks: StrictInt | None = None
    scale_metric: StrictStr | None = None
    scale_target: StrictInt | None = None
    planned_hours: StrictInt | StrictFloat | None = None

    # DB(RDS) - 만들 때 미리 고르면 감지된 뒤 묻지 않고 따른다 (create 만들기·none 안 만들기). 안 고르면 감지됐을 때 needs_input 으로 묻는다. 삭제 방식은 안 고르면 snapshot
    db_mode: Literal['create', 'none'] | None = None
    db_delete_policy: Literal['snapshot', 'keep', 'drop'] | None = None

    # 화면 + 백엔드 함께 배포 - fullstack 을 고르면 화면의 localhost 주소를 /api 로 바꾸는 데 동의한 것. 안 고르면 지금까지처럼 앱 하나
    app_mode: Literal['single', 'fullstack'] | None = None


class Deploy_In_DB(Deploy_Base):
    d_id: int
    commit_sha: str | None = None

    language: str | None = None
    support_level: str | None = None
    app_dir: str | None = None

    status: str

    dockerfile: str | None = None
    dockerfile_source: str | None = None
    fix_count: int = 0

    service_name: str | None = None
    service_arn: str | None = None
    image_uri: str | None = None
    port: int | None = None
    health_check_path: str | None = None
    endpoint: str | None = None

    error_step: str | None = None
    error_msg: str | None = None
    explain: Explain_Result | None = None

    # M6
    aws_account_id: int | None = None
    aws_binding: str | None = None
    github_installation_id: int | None = None
    auto_redeploy: bool = True
    watch_commit_sha: str | None = None
    watch_checked_at: datetime | None = None

    # 값이 비어 있는 필수 환경변수 수 - DB 열이 아니라 서비스가 채운다
    env_pending: int = 0

    # 운영 복구 (D1) - 자동 복구 스위치와 헬스 요약. open_incident_id·open_incident_status(끝나지 않은 open|recovering|needs_action 인시던트의 번호·상태)는 DB 열이 아니라 서비스가 채운다
    auto_recover: bool = True
    health_state: str = 'unknown'
    last_health_at: datetime | None = None
    open_incident_id: int | None = None
    open_incident_status: str | None = None

    # 비용 확인 - 고른 사양·자동 증설·예정 사용 시간, running 이 된 시각과 시간 초과 알림을 보낸 시각
    cpu: str | None = None
    memory: str | None = None
    min_tasks: int | None = None
    max_tasks: int | None = None
    scale_metric: str | None = None
    scale_target: int | None = None
    planned_hours: float | None = None
    running_since: datetime | None = None
    plan_notified_at: datetime | None = None

    # DB(RDS) - 고른 값, 그리고 deploy_databases 줄의 요약(없으면 null). database 는 DB 열이 아니라 서비스가 채우며 비밀·접속 주소 전체·내부 이름은 싣지 않는다
    db_mode: str | None = None
    db_delete_policy: str | None = None
    database: Database_Read | None = None

    # 함께 배포 - 고른 값과 화면 폴더
    app_mode: str | None = None
    front_dir: str | None = None

    created_at: datetime
    updated_at: datetime

    # DB에는 json 문자열로 들어 있다
    @field_validator("explain", mode="before")
    @classmethod
    def explain_from_json(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return None
        return value

    class Config:
        from_attributes = True


class Deploy_Read(Deploy_In_DB):
    pass


# DB 선택 응답 - 바뀐 배포와 사용자에게 보일 안내 한 줄
class Deploy_Database_Answer(BaseModel):
    deploy: Deploy_Read
    message: str


class Deploy_Log_Read(BaseModel):
    d_l_id: int
    d_id: int
    step: str
    level: str
    message: str
    created_at: datetime

    class Config:
        from_attributes = True


class Deploy_Issue_Read(BaseModel):
    d_i_id: int
    d_id: int
    step: str
    error_msg: str
    explain: Explain_Result | None = None
    created_at: datetime

    # DB에는 json 문자열로 들어 있다
    @field_validator("explain", mode="before")
    @classmethod
    def explain_from_json(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return None
        return value

    class Config:
        from_attributes = True


class Deploy_Health(BaseModel):
    d_id: int
    # healthy|unhealthy|unknown
    health: str
    status_code: int | None = None
    detail: str | None = None


# 배포별 설정 변경 - 보낸 항목만 바꾼다 (모르는 항목은 거부). planned_hours 는 null 을 보내면 계획을 지운다
class Deploy_Settings_Update(BaseModel):
    auto_redeploy: bool | None = None
    auto_recover: bool | None = None
    planned_hours: StrictInt | StrictFloat | None = None

    model_config = ConfigDict(extra='forbid')


# 월 사용량 한 줄 - 배포·사양별로 합친 가동 초 (서비스 이름은 요약 표시용)
class Deploy_Run_Usage(BaseModel):
    d_id: int
    u_id: int | None = None
    service_name: str
    cpu: str | None = None
    memory: str | None = None
    seconds: float
