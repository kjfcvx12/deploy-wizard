from shared.database import Base

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, Text, TIMESTAMP, ForeignKey, func
from datetime import datetime
from typing import Optional


# 배포에 붙은 데이터베이스(RDS) 한 줄 - 배포 하나에 하나 (M7)
class Deploy_Database(Base):
    __tablename__ = "deploy_databases"

    d_db_id: Mapped[int] = mapped_column(primary_key=True)

    # 배포 하나에 DB 하나 - 배포 기록이 지워지면 같이 지운다
    d_id: Mapped[int] = mapped_column(ForeignKey("deploys.d_id", ondelete="CASCADE"), nullable=False, unique=True)
    # 배포 주인 복사본 - 인증 끔 시절은 비어 있다
    u_id: Mapped[Optional[int]] = mapped_column(index=True)

    engine: Mapped[str] = mapped_column(String(20), nullable=False, default='postgres')
    # postgres
    env_style: Mapped[str] = mapped_column(String(10), nullable=False, default='url')
    # url|parts
    # 앱이 읽는 변수 이름 목록 (JSON 문자열) - 값은 이 표에 넣지 않는다
    env_names: Mapped[str] = mapped_column(Text, nullable=False, default='[]')

    identifier: Mapped[str] = mapped_column(String(63), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default='detected')
    # detected|creating|available|snapshotting|snapshotted|restoring|deleting|deleted|failed
    delete_policy: Mapped[str] = mapped_column(String(10), nullable=False, default='snapshot')
    # snapshot|keep|drop

    security_group_id: Mapped[Optional[str]] = mapped_column(String(30))
    subnet_group_name: Mapped[Optional[str]] = mapped_column(String(255))
    secret_arn: Mapped[Optional[str]] = mapped_column(String(500))
    endpoint: Mapped[Optional[str]] = mapped_column(String(255))
    port: Mapped[Optional[int]] = mapped_column()
    snapshot_id: Mapped[Optional[str]] = mapped_column(String(255))
    # 감지한 Database_Need 전체 (JSON 문자열, 변수 이름만 - 값은 넣지 않는다). shared/database.py 의 ENSURE_COLUMNS 와 같아야 한다
    need_json: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now(), onupdate=func.now())
