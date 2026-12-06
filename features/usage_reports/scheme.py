from pydantic import BaseModel


# 월 사용량 요약의 한 줄 - 배포 하나의 한 사양이 지난달 떠 있던 시간과 추정 금액 (usd 가 None 이면 계산하지 못한 줄)
class Usage_Line(BaseModel):
    service_name: str
    cpu: str | None = None
    memory: str | None = None
    hours: float
    usd: float | None = None


# 한 사용자의 월 사용량 요약 - total_usd 는 모든 줄에 금액이 있을 때만 값이 있다
class Usage_Report(BaseModel):
    u_id: int | None = None
    month_label: str
    lines: list[Usage_Line]
    total_hours: float
    total_usd: float | None = None
    price_basis: str | None = None
