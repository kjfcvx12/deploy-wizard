from shared.database import Base

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, TIMESTAMP, ForeignKey, UniqueConstraint, func
from datetime import datetime
from typing import Optional


# 의견 종류 - 댓글·개선 제안
FEEDBACK_KINDS=('comment', 'suggestion')

# 의견 상태 - 보임·숨김 (신고가 쌓이거나 주인이 숨기면 hidden)
FEEDBACK_STATUSES=('visible', 'hidden')


# 갤러리에 공개한 서비스 한 줄 - 배포 하나에 하나, 끄면 줄이 지워진다 (M11)
class Gallery_Listing(Base):
    __tablename__ = "gallery_listings"

    g_l_id: Mapped[int] = mapped_column(primary_key=True)

    # 배포 하나에 목록 하나 - 배포 기록이 지워지면 같이 지운다
    d_id: Mapped[int] = mapped_column(ForeignKey("deploys.d_id", ondelete="CASCADE"), nullable=False, unique=True)
    # 주인 (공개 켜기는 로그인한 사용자만)
    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)

    # 홈페이지 화면 파일 이름 (gallery_dir 안, 서버가 정한 "<g_l_id>.png|webp" 만) - 비면 화면 없음. shared/database.py 의 ENSURE_COLUMNS 와 같아야 한다
    screenshot_path: Mapped[Optional[str]] = mapped_column(String(60))

    # 신고가 쌓이거나 운영자가 숨긴 때 - 비면 정상
    hidden_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)

    published_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now(), onupdate=func.now())


# 목록에 달린 의견(댓글·개선 제안)과 주인 답글
class Feedback(Base):
    __tablename__ = "feedbacks"

    f_id: Mapped[int] = mapped_column(primary_key=True)

    g_l_id: Mapped[int] = mapped_column(ForeignKey("gallery_listings.g_l_id"), nullable=False, index=True)
    # 작성자
    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, index=True)

    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    # comment|suggestion
    # 마스킹 후 저장, 500자 이하
    body: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default='visible')
    # visible|hidden
    # 주인 답글이면 원 의견의 f_id (한 단계만)
    parent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("feedbacks.f_id"))

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())


# 의견 신고 - 사용자당 의견당 한 번
class Feedback_Report(Base):
    __tablename__ = "feedback_reports"
    __table_args__ = (UniqueConstraint("f_id", "u_id", name="uq_feedback_reports_f_id_u_id"),)

    f_r_id: Mapped[int] = mapped_column(primary_key=True)

    f_id: Mapped[int] = mapped_column(ForeignKey("feedbacks.f_id"), nullable=False, index=True)
    # 신고자
    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, index=True)
    reason: Mapped[Optional[str]] = mapped_column(String(200))

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())


# 목록 신고 - 사용자당 목록당 한 번 (피싱·악성 주소 방어)
class Listing_Report(Base):
    __tablename__ = "listing_reports"
    __table_args__ = (UniqueConstraint("g_l_id", "u_id", name="uq_listing_reports_g_l_id_u_id"),)

    l_r_id: Mapped[int] = mapped_column(primary_key=True)

    g_l_id: Mapped[int] = mapped_column(ForeignKey("gallery_listings.g_l_id"), nullable=False, index=True)
    # 신고자
    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, index=True)
    reason: Mapped[Optional[str]] = mapped_column(String(200))

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())


# 좋아요 - 사용자당 목록당 한 표 (다시 누르면 줄이 지워진다)
class Gallery_Like(Base):
    __tablename__ = "gallery_likes"
    __table_args__ = (UniqueConstraint("g_l_id", "u_id", name="uq_gallery_likes_g_l_id_u_id"),)

    g_k_id: Mapped[int] = mapped_column(primary_key=True)

    g_l_id: Mapped[int] = mapped_column(ForeignKey("gallery_listings.g_l_id", ondelete="CASCADE"), nullable=False, index=True)
    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, index=True)

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())


# 접속자 - 사람(해시)당 목록당 하루 한 줄. 원본 IP 는 저장하지 않는다
class Gallery_View(Base):
    __tablename__ = "gallery_views"
    __table_args__ = (UniqueConstraint("g_l_id", "viewer_hash", "day", name="uq_gallery_views_g_l_id_viewer_hash_day"),)

    g_v_id: Mapped[int] = mapped_column(primary_key=True)

    g_l_id: Mapped[int] = mapped_column(ForeignKey("gallery_listings.g_l_id", ondelete="CASCADE"), nullable=False, index=True)
    # sha256(비밀 + (사용자 번호 또는 IP+브라우저) + 날짜) 의 hex
    viewer_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # YYYY-MM-DD (UTC)
    day: Mapped[str] = mapped_column(String(10), nullable=False)


# 의견 쓰기 금지 사용자 - 운영자 스크립트가 넣고 뺀다
class Gallery_Block(Base):
    __tablename__ = "gallery_blocks"

    g_b_id: Mapped[int] = mapped_column(primary_key=True)

    u_id: Mapped[int] = mapped_column(ForeignKey("users.u_id"), nullable=False, unique=True)
    reason: Mapped[Optional[str]] = mapped_column(String(200))

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
