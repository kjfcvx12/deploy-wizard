import json

from pydantic import BaseModel, ConfigDict, field_validator
from typing import Literal


# 서비스 안쪽 값 - AWS 를 부르는 스레드에는 ORM 객체 대신 이것을 넘긴다. 밖으로 내보내지 않는다
class Database_Record(BaseModel):
    model_config=ConfigDict(from_attributes=True)

    d_db_id: int
    d_id: int
    u_id: int | None = None
    engine: str
    env_style: str
    env_names: list[str]
    identifier: str
    state: str
    delete_policy: str
    security_group_id: str | None = None
    subnet_group_name: str | None = None
    secret_arn: str | None = None
    endpoint: str | None = None
    port: int | None = None
    snapshot_id: str | None = None

    # DB 열은 JSON 문자열 - 목록으로 읽는다
    @field_validator("env_names", mode="before")
    @classmethod
    def validator_env_names(cls, value):
        return json.loads(value) if isinstance(value, str) else value


# 화면·API 응답 - 식별자·시크릿·보안 그룹·감지 원문(need_json) 같은 안쪽 값은 싣지 않는다. env_names 는 변수 이름만이다
class Database_Read(BaseModel):
    model_config=ConfigDict(from_attributes=True)

    d_id: int
    engine: str
    state: str
    endpoint: str | None = None
    port: int | None = None
    delete_policy: str
    snapshot_id: str | None = None
    env_names: list[str] = []

    # DB 열은 JSON 문자열 - 목록으로 읽는다
    @field_validator("env_names", mode="before")
    @classmethod
    def validator_env_names(cls, value):
        return json.loads(value) if isinstance(value, str) else value


# 사용자가 고르는 것 - create(DB 만들기)·none(DB 없이 배포)·cancel(취소), 삭제할 때 DB 를 어떻게 할지(안 보내면 기록된 값 그대로)
class Database_Choice(BaseModel):
    mode: Literal['create', 'none', 'cancel']
    delete_policy: Literal['snapshot', 'keep', 'drop'] | None = None


# 앱이 PostgreSQL 을 필요로 한다는 감지 결과 - url 은 변수 하나, parts 는 역할(host·port·user·name·password) -> 변수 이름
class Database_Need(BaseModel):
    engine: Literal['postgres']
    env_style: Literal['url', 'parts']
    env_names: list[str]
    parts: dict[str, str] | None = None


# 데이터베이스가 필요해 보이지만 자동으로 만들 수 없을 때 - 이유는 사용자에게 보이는 한국어 글
class Database_Unsupported(BaseModel):
    reason: str


# 배포 하나의 DB 자원 이름 규칙 - 정리할 때 같은 이름으로 다시 찾는다
class Database_Names(BaseModel):
    identifier: str
    sg_name: str
    subnet_group: str
    secret_name: str
    stop_snapshot_prefix: str
    final_snapshot_prefix: str


# 만든 DB 자원 이름표 - 파이프라인이 기록하고 정리할 때 다시 쓴다
class Database_Handles(BaseModel):
    security_group_id: str
    subnet_group_name: str
    secret_arn: str
    identifier: str


# 다 만들어진 DB 의 접속 주소
class Database_Endpoint(BaseModel):
    host: str
    port: int
