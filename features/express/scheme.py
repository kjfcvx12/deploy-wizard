from datetime import datetime

from pydantic import BaseModel


# Express Mode 서비스 현재 상태
class Express_Status(BaseModel):
    service_arn: str
    service_name: str | None = None
    # ACTIVE|DRAINING|INACTIVE
    status_code: str | None = None
    status_reason: str | None = None
    # PENDING|IN_PROGRESS|SUCCESSFUL|STOPPED|ROLLBACK_IN_PROGRESS|ROLLBACK_SUCCESSFUL|ROLLBACK_FAILED ...
    deployment_status: str | None = None
    deployment_reason: str | None = None
    lifecycle_stage: str | None = None
    # 최신 배포가 생긴 시각 (AWS createdAt, 시간대 있음) - 갱신 뒤 대기가 옛 배포를 거르는 데 쓴다
    deployment_created_at: datetime | None = None
    endpoint: str | None = None


# 정리 대상 리소스 하나
class Express_Resource(BaseModel):
    # ecs_service|ecr_repository|rds_instance|rds_snapshot|rds_subnet_group|secret|security_group
    kind: str
    arn: str
    name: str
