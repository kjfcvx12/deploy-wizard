import asyncio
import logging
from datetime import datetime, timezone

from shared.settings import settings
from shared.database import AsyncSessionLocal
from shared.masking import mask_text

from features.deploys.services import Deploy_Service
from features.notifications.services import Notification_Service
from features.pricing.scheme import Price_Table
from features.pricing.services import Pricing_Service
from features.usage_reports.scheme import Usage_Line, Usage_Report

# 월 사용량 요약 - 매월 지난달에 서비스가 떠 있던 시간과 추정 금액을 알림으로 보낸다 (알림 종류 usage_report, 기본 꺼짐)
# 다른 기능은 services 로만 부른다 (가동 구간 = Deploy_Service, 단가 = Pricing_Service, 발송 = Notification_Service)

logger=logging.getLogger(__name__)

TITLE_MAX=200
PUSH_MAX=120


class Usage_Report_Service:

    # 지금 시각 - UTC (시간대 없는 값)
    @staticmethod
    def _services_usage_report_now() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)


    # 지난달 범위 - (지난달 1일 0시, 이번 달 1일 0시, "2026년 11월") 전부 UTC
    @staticmethod
    def services_usage_report_previous_month(now:datetime) -> tuple[datetime, datetime, str]:
        if now.tzinfo is not None:
            now=now.astimezone(timezone.utc).replace(tzinfo=None)

        end=datetime(now.year, now.month, 1)
        start=datetime(end.year - 1, 12, 1) if end.month == 1 else datetime(end.year, end.month - 1, 1)
        return start, end, f"{start.year}년 {start.month}월"


    # 한 사용자의 요약 만들기 - 그 사용자의 줄만 모으고, 합칠 시간이 0이면 None. 단가표가 없거나 사양을 몰라 못 구한 줄은 금액 없음
    @staticmethod
    async def services_usage_report_build(db, u_id:int|None, start:datetime, end:datetime, label:str, table:Price_Table|None) -> Usage_Report | None:
        usages=[usage for usage in await Deploy_Service.services_deploy_run_periods_usage(db, start, end) if usage.u_id == u_id]
        total_seconds=sum(usage.seconds for usage in usages)

        if total_seconds <= 0:
            return None

        lines=[]
        total_usd=0.0
        all_priced=True

        for usage in sorted(usages, key=lambda item: (item.service_name, item.d_id, item.cpu or "", item.memory or "")):
            raw_usd=Usage_Report_Service._services_usage_report_usd(table, usage.cpu, usage.memory, usage.seconds / 3600)
            if raw_usd is None:
                all_priced=False
            else:
                total_usd+=raw_usd

            lines.append(Usage_Line(service_name=usage.service_name, cpu=usage.cpu, memory=usage.memory, hours=round(usage.seconds / 3600, 1),
                                    usd=None if raw_usd is None else round(raw_usd, 2)))

        return Usage_Report(u_id=u_id, month_label=label, lines=lines, total_hours=round(total_seconds / 3600, 1),
                            total_usd=round(total_usd, 2) if all_priced else None,
                            price_basis=f"{table.basis_date} 가격 기준 ({table.region})" if table is not None else None)


    # 한 줄의 금액 - 시간당 단가 x 시간 (반올림 전). 단가표가 없거나 사양이 안 맞으면 None
    @staticmethod
    def _services_usage_report_usd(table:Price_Table|None, cpu:str|None, memory:str|None, hours:float) -> float | None:
        if table is None:
            return None

        try:
            return Pricing_Service.services_pricing_estimate(table, cpu, memory).hourly_usd * hours
        except ValueError:
            return None


    # 사양 표시 - 정해진 사양이면 "0.25 vCPU / 0.5 GB", 비어 있으면 기본 사양, 아니면 받은 값 그대로
    @staticmethod
    def _services_usage_report_spec_label(cpu:str|None, memory:str|None) -> str:
        if cpu is None and memory is None:
            return "기본 사양"

        for option in Pricing_Service.services_pricing_spec_options():
            if option.cpu == cpu and option.memory == memory:
                return option.label

        return f"CPU {cpu} / 메모리 {memory}"


    # 요약을 글로 만들기 - (제목, 본문, 푸시 한 줄). 제목은 달마다 같아서 알림의 중복 방지 열쇠가 된다. 전부 마스킹하고 길이를 자른다
    @staticmethod
    def services_usage_report_compose(report:Usage_Report) -> tuple[str, str, str]:
        title=f"{report.month_label} 사용량 요약"
        body_lines=[f"{report.month_label} 한 달 동안 서비스가 떠 있던 시간과 추정 금액입니다 (UTC 기준).", ""]
        unpriced=False

        for line in report.lines:
            amount=f"약 ${line.usd}" if line.usd is not None else "금액 계산 불가"
            unpriced=unpriced or line.usd is None
            body_lines.append(f"{line.service_name} · {Usage_Report_Service._services_usage_report_spec_label(line.cpu, line.memory)} · {line.hours}시간 · {amount}")

        body_lines.append("")
        if report.total_usd is not None:
            body_lines.append(f"합계 {report.total_hours}시간 · 약 ${report.total_usd}")
        else:
            body_lines.append(f"합계 {report.total_hours}시간")

        if unpriced:
            body_lines.append("단가표를 읽지 못했거나 사양을 알 수 없어 일부 또는 전체 금액을 계산할 수 없습니다.")

        if report.price_basis:
            body_lines.append(f"단가: {report.price_basis}")

        body_lines.append("추정이며 실제 청구액과 다를 수 있습니다 (온디맨드 가격 목록 기준, 트래픽·ALB LCU·전송·로그 요금 제외, UTC 기준).")
        body_lines.append("받고 싶지 않으면 알림 설정에서 '월 사용량 요약'을 끄세요.")

        push_line=f"{report.month_label} 약 {report.total_hours}시간"
        if report.total_usd is not None:
            push_line+=f" · 약 ${report.total_usd}"

        return mask_text(title)[:TITLE_MAX], mask_text("\n".join(body_lines)), mask_text(push_line)[:PUSH_MAX]


    # 지난달에 가동 구간이 있는 사용자마다 요약을 만들어 보낸다 - 보낸(만든) 사용자 수. 한 사용자가 실패해도 다음으로 넘어간다
    # 인증을 켰으면 주인 없는 구간(u_id None)은 건너뛴다 (볼 수 없는 사용량을 아무에게나 보내지 않게). 단가표는 한 번만 읽는다
    @staticmethod
    async def services_usage_report_send_due(now:datetime|None=None, mailer=None, pusher=None) -> int:
        start, end, label=Usage_Report_Service.services_usage_report_previous_month(now or Usage_Report_Service._services_usage_report_now())
        sent=0

        async with AsyncSessionLocal() as db:
            usages=await Deploy_Service.services_deploy_run_periods_usage(db, start, end)
            owners=[]
            for usage in usages:
                if usage.u_id not in owners:
                    owners.append(usage.u_id)

            if not owners:
                return 0

            table=await Pricing_Service.services_pricing_table()

            for u_id in owners:
                if u_id is None and settings.auth_enabled:
                    continue

                try:
                    report=await Usage_Report_Service.services_usage_report_build(db, u_id, start, end, label, table)
                    if report is None:
                        continue

                    title, body, push_line=Usage_Report_Service.services_usage_report_compose(report)
                    await Notification_Service.services_notification_send_report(db, u_id, 'usage_report', title, body, push_line, "deploys", mailer, pusher)
                    sent+=1

                except Exception as e:
                    await db.rollback()
                    logger.warning("월 사용량 요약 발송 실패 u_id=%s : %s", u_id, mask_text(str(e))[:200])

        return sent


    # 요약 루프 - USAGE_REPORT_INTERVAL_SECONDS 마다 지난달 요약을 보낸다. 같은 달 요약은 알림 중복 방지로 한 번만 나간다. 예외는 삼키고 취소만 올린다
    @staticmethod
    async def services_usage_report_loop() -> None:
        while True:
            try:
                await Usage_Report_Service.services_usage_report_send_due()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("월 사용량 요약 루프 오류 : %s", mask_text(str(e))[:200])

            await asyncio.sleep(settings.usage_report_interval_seconds)


    # 요약 루프 시작 - USAGE_REPORT_ENABLED 가 꺼져 있으면 띄우지 않고 None
    @staticmethod
    def services_usage_report_loop_start() -> asyncio.Task | None:
        if not settings.usage_report_enabled:
            return None

        return asyncio.create_task(Usage_Report_Service.services_usage_report_loop())
