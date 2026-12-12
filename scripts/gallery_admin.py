import sys
import asyncio
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException

from shared.database import AsyncSessionLocal, bootstrap_schema
from shared.masking import mask_text
from shared.secrets import Secret_Error

# 모델을 import 해야 create_all 이 표를 안다
from features.deploys import models as deploy_models
from features.accounts import models as account_models
from features.envvars import models as envvar_models
from features.health import models as health_models
from features.incidents import models as incident_models
from features.notifications import models as notification_models
from features.auth import models as auth_models
from features.databases import models as database_models
from features.gallery import models as gallery_models

from features.gallery.services import Gallery_Service

# 갤러리 운영자 도구 (M11 갤러리 5.4) - 화면 없이 차단·숨김을 다룬다. DB 는 settings.db_url (.env 의 DB_URL)
# 기본은 보기만 한다. --yes 일 때만 바꾼다 (보기만 할 때도 대상이 있는지와 지금 상태는 알려 준다)
# 다만 어느 명령이든 먼저 서버 시작과 같은 표 준비(bootstrap_schema)를 하므로, 기본은 보기만 - 표가 없으면 만들 수 있다 (session_end.py·auth_token.py 와 같다)
# 의견 본문은 저장할 때 이미 마스킹돼 있고, 개요에는 앞 80자만 싣는다
#
# python scripts/gallery_admin.py status                                 차단 목록, 숨긴 서비스·의견, 신고 많은 순 (읽기 전용)
# python scripts/gallery_admin.py block --u-id N --reason 이유 [--yes]    사용자 차단 (의견 쓰기·신고 금지)
# python scripts/gallery_admin.py unblock --u-id N [--yes]               차단 풀기
# python scripts/gallery_admin.py unhide-feedback --f-id N [--yes]       숨긴 의견을 다시 보이게
# python scripts/gallery_admin.py unhide-listing --g-l-id N [--yes]      숨긴 서비스를 다시 공개 (신고는 지우지 않는다)
# python scripts/gallery_admin.py hide-listing --g-l-id N [--yes]        서비스를 숨긴다
#
# unhide-listing 은 숨김 시각(hidden_at)만 비우고 신고는 그대로 둔다. 새 신고가 들어와 기준 수 이상이 되면 다시 숨겨진다.
# 계속 숨겨 두려면 풀지 말고, 풀었다가 다시 숨기려면 hide-listing 을 쓴다.

# 키가 없거나 이전 전 값이라 읽지 못할 때의 안내 (값은 싣지 않는다)
MESSAGE_SECRET="암호화 키(SECRET_KEY·BLIND_INDEX_KEY) 설정이나 DB 이전이 끝나지 않았습니다. .env 를 확인하고 README 의 '로그인 이전' 절차를 먼저 마치세요"
MESSAGE_LOOK_ONLY="보기만 했습니다. 실제로 바꾸려면 --yes 를 붙여 다시 실행하세요"

# 명령 -> (대상 종류, 하는 일 이름)
COMMAND_TARGETS={
    "block": ("user", "차단"),
    "unblock": ("user", "차단 풀기"),
    "unhide-feedback": ("feedback", "의견 다시 보이기"),
    "unhide-listing": ("listing", "서비스 다시 공개"),
    "hide-listing": ("listing", "서비스 숨기기"),
}


# HTTPException 을 스크립트용 오류(한국어 문구)로 바꾼다
def script_error(e:HTTPException) -> RuntimeError:
    return RuntimeError(str(e.detail))


# 줄 목록을 한 줄씩 - 없으면 "없음"
def script_print_rows(title:str, rows:list[str]) -> None:
    print(title)
    if not rows:
        print("  없음")
    for row in rows:
        print(f"  {row}")


# 개요를 읽어 출력한다 (읽기 전용)
async def script_status() -> None:
    async with AsyncSessionLocal() as db:
        overview=await Gallery_Service.services_gallery_admin_overview(db)

    script_print_rows("차단된 사용자", [f"u_id={item['u_id']}  {item['created_at']}  {item['reason'] or '-'}" for item in overview["blocks"]])
    script_print_rows("숨긴 서비스", [f"g_l_id={item['g_l_id']}  {item['title']}  {item['hidden_at']}" for item in overview["hidden_listings"]])
    script_print_rows("숨긴 의견", [f"f_id={item['f_id']}  (g_l_id={item['g_l_id']})  {item['body']}" for item in overview["hidden_feedbacks"]])
    script_print_rows("신고 많은 서비스", [f"g_l_id={item['g_l_id']}  {item['title']}  신고 {item['reports']}명{'  [숨김]' if item['hidden'] else ''}" for item in overview["top_listings"]])
    script_print_rows("신고 많은 의견", [f"f_id={item['f_id']}  (g_l_id={item['g_l_id']})  신고 {item['reports']}명{'  [숨김]' if item['hidden'] else ''}  {item['body']}" for item in overview["top_feedbacks"]])


# 바꾸는 명령 하나 - --yes 가 없으면 지금 상태만 알리고 바꾸지 않는다
async def script_change(args) -> None:
    kind, label=COMMAND_TARGETS[args.command]
    target_id={"user": getattr(args, "u_id", None), "feedback": getattr(args, "f_id", None), "listing": getattr(args, "g_l_id", None)}[kind]

    async with AsyncSessionLocal() as db:
        try:
            if not args.yes:
                print(await Gallery_Service.services_gallery_admin_preview(db, kind, target_id))
                print(f"하려는 일: {label}. {MESSAGE_LOOK_ONLY}")
                return

            if args.command == "block":
                result=await Gallery_Service.services_gallery_admin_block(db, target_id, args.reason)
            elif args.command == "unblock":
                result=await Gallery_Service.services_gallery_admin_unblock(db, target_id)
            elif args.command == "unhide-feedback":
                result=await Gallery_Service.services_gallery_admin_unhide_feedback(db, target_id)
            elif args.command == "unhide-listing":
                result=await Gallery_Service.services_gallery_admin_unhide_listing(db, target_id)
            else:
                result=await Gallery_Service.services_gallery_admin_hide_listing(db, target_id)
        except HTTPException as e:
            raise script_error(e) from None

    print(result["message"])


# 명령 하나 실행 - 서버 시작과 같은 표 준비 후. 오류는 한국어 한 줄로 알리고 종료 코드를 돌려준다
async def script_main(args) -> int:
    try:
        await bootstrap_schema()

        if args.command == "status":
            await script_status()
        else:
            await script_change(args)
        return 0

    except RuntimeError as e:
        print(mask_text(str(e))[:300], file=sys.stderr)
        return 1
    except HTTPException as e:
        print(mask_text(str(e.detail))[:300], file=sys.stderr)
        return 1
    except Secret_Error:
        print(MESSAGE_SECRET, file=sys.stderr)
        return 1


# 명령줄 인자
def script_args(argv=None):
    parser=argparse.ArgumentParser(description="갤러리 운영자 도구 - 차단·숨김 (기본은 보기만, --yes 일 때만 바꾼다)")
    commands=parser.add_subparsers(dest="command", required=True)

    commands.add_parser("status", help="차단 목록, 숨긴 서비스·의견, 신고 많은 순 (읽기 전용)")

    block=commands.add_parser("block", help="사용자 차단 (의견 쓰기·신고 금지)")
    block.add_argument("--u-id", type=int, required=True)
    block.add_argument("--reason", default=None, help="차단 이유 (200자까지, 마스킹해서 저장)")
    block.add_argument("--yes", action="store_true", help="실제로 바꾼다")

    unblock=commands.add_parser("unblock", help="차단 풀기")
    unblock.add_argument("--u-id", type=int, required=True)
    unblock.add_argument("--yes", action="store_true", help="실제로 바꾼다")

    unhide_feedback=commands.add_parser("unhide-feedback", help="숨긴 의견을 다시 보이게")
    unhide_feedback.add_argument("--f-id", type=int, required=True)
    unhide_feedback.add_argument("--yes", action="store_true", help="실제로 바꾼다")

    unhide_note="숨김 시각만 비우고 신고는 남긴다. 새 신고가 들어와 기준 수 이상이 되면 다시 숨겨진다. 계속 막아 두려면 풀지 않거나, 풀었다가 다시 숨길 때 hide-listing 을 쓴다"
    unhide_listing=commands.add_parser("unhide-listing", help=f"숨긴 서비스를 다시 공개 ({unhide_note})", description=unhide_note)
    unhide_listing.add_argument("--g-l-id", type=int, required=True)
    unhide_listing.add_argument("--yes", action="store_true", help="실제로 바꾼다")

    hide_listing=commands.add_parser("hide-listing", help="서비스를 숨긴다 (공개 목록·상세에서 빠지고 주인은 고칠 수 없다)")
    hide_listing.add_argument("--g-l-id", type=int, required=True)
    hide_listing.add_argument("--yes", action="store_true", help="실제로 바꾼다")

    return parser.parse_args(argv)


# 실행 - 종료 코드를 돌려준다
def script_run(argv=None) -> int:
    return asyncio.run(script_main(script_args(argv)))


if __name__ == "__main__":
    sys.exit(script_run())
