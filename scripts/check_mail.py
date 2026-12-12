import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.notifications.dispatch import dispatch_mail_configured, dispatch_mail_send
from shared.masking import mask_text
from shared.settings import settings

# 지금 설정으로 알림 메일이 실제로 나가는지 확인한다. 기본은 설정만 보여주고, --send 를 주면 시험 메일 1통을 보낸다
# 비밀번호는 어디에도 찍지 않는다
#
# python scripts/check_mail.py          설정만 보기 (발송 없음)
# python scripts/check_mail.py --send   MAIL_TO 로 시험 메일 1통

# 설정 항목을 값 없이 상태만 보인다
def main_show_settings() -> None:
    rows=[("MAIL_HOST", settings.mail_host), ("MAIL_PORT", settings.mail_port), ("MAIL_USER", settings.mail_user),
          ("MAIL_FROM", settings.mail_from), ("MAIL_TO", settings.mail_to)]
    for name, value in rows:
        print(f"  {name:<10} {value if value else '(비어 있음)'}")
    print(f"  {'MAIL_PASSWORD':<10} {'있음' if settings.mail_password else '(비어 있음)'}")


# 시험 메일을 보내고 결과를 한국어로 알린다
async def main_send() -> int:
    try:
        await dispatch_mail_send("[배포 마법사] 시험 메일", "이 메일이 보이면 알림 메일 설정이 맞습니다.")
    except Exception as e:
        print(f"발송 실패: {type(e).__name__}: {mask_text(str(e))}")
        return 1
    print(f"발송했습니다. {settings.mail_to} 받은편지함(스팸함도)을 확인하세요.")
    return 0


# 진입점
def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--send", action="store_true")
    args=parser.parse_args()
    print("알림 메일 설정")
    main_show_settings()
    if not dispatch_mail_configured():
        print("메일이 꺼져 있습니다. .env 에 MAIL_HOST 와 MAIL_TO 를 채우세요 (docs/deploy-ops.md).")
        return 2
    if not args.send:
        print("설정이 채워져 있습니다. 실제로 보내 보려면 --send")
        return 0
    return asyncio.run(main_send())


if __name__ == "__main__":
    sys.exit(main())
