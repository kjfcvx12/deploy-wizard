import sys
import asyncio
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.aws_session import get_aws_session
from shared.database import AsyncSessionLocal, bootstrap_schema
from shared.masking import mask_text
from shared.settings import settings
from shared.secrets import Secret_Error
from shared.migrate import migrate_db_path, migrate_plaintext_count_file, MESSAGE_ACCOUNTS_UNMIGRATED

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

from features.deploys.services import Deploy_Service
from features.accounts.services import Aws_Account_Service
from features.express.services import Express_Service, DATABASE_KINDS
from features.databases.services import Database_Service, OWN_SG_NAME_RE
from features.builds.remote import Remote_Builder

# 작업 종료 - 요금이 나가는 것을 모두 멈추고, 다음에 그대로 이어서 할 수 있게 한다 (CLAUDE.md "End of session")
#   - 떠 있는 배포: ECS 서비스를 내린다. 기록은 `stopped`로 남는다
#   - 올려 둔 이미지: ECR 저장소를 지운다 (--keep-images 면 남긴다. 다시 켤 때 빌드를 건너뛰는 대신 저장 요금이 조금 나간다)
#   - 떠 있는 DB(RDS): 스냅샷을 만든 뒤 DB 를 지운다 (다시 켜면 스냅샷에서 복원한다)
#   - 콘솔에 올렸던 템플릿 파일: S3 에서 지운다
#   - 원격 빌더(BUILDER=remote)가 켜 둔 빌드 인스턴스: 태그가 맞는 것만 종료한다
# 남기는 것(무료): CloudFormation 스택과 IAM 역할, GitHub 앱 설치, data/wizard.db, .env (DB 비밀번호 비밀·DB 스냅샷은 소액 요금이 남는다)
# 이어서 하기: aws login -> 서버 실행 -> 화면에서 멈춘 배포의 [다시 켜기]
#
# python scripts/session_end.py                  무엇을 멈출지 보기만
# python scripts/session_end.py --yes            실제로 멈춘다
# python scripts/session_end.py --yes --keep-images

LABELS={
    "stopped": "서비스 내림",
    "purged": "이미지 삭제",
    "databases": "DB 스냅샷 후 삭제",
    "builders": "종료",
    "in_progress": "진행 중이라 건너뜀 (끝난 뒤 다시 실행하세요)",
    "failed": "실패",
}


# 이전(암호화) 전 값이 남은 연결 계정 수 - DB 를 읽기 전용으로 열어 센다. 못 세면 None
def accounts_plaintext_count() -> int | None:
    try:
        counts=migrate_plaintext_count_file(migrate_db_path(settings.db_url))
    except Exception:
        return None
    return sum(count for key, count in counts.items() if key.startswith("aws_accounts."))


# 연결된 계정마다 - 올렸던 템플릿 파일을 지우고, 우리 태그가 붙은 채 남은 것이 있는지 본다
# DB 자원(RDS·스냅샷·서브넷 그룹·비밀·보안그룹)은 지우지 않는다 - 멈춘 배포의 기록으로 설명되지 않는 것만 따로 알린다 (읽기 전용)
# 반환: (줄들, 확인이 필요한 DB 자원 줄들, 연결 계정을 못 읽었는지). 이전 전 DB 라 계정을 못 읽어도 개발 계정은 그대로 점검한다
async def sweep_accounts(db, dry_run:bool) -> tuple[list[str], list[str], bool]:
    lines=[]
    database_lines=[]
    targets=[(None, "개발 계정")]
    unreadable=False

    try:
        accounts=await Aws_Account_Service.services_aws_account_get_all(db)
        targets+=[(account.a_id, f"연결 '{account.label}'") for account in accounts if account.status == 'verified']
    except Secret_Error:
        await db.rollback()
        unreadable=True
        lines.append("  확인 못 함  연결한 AWS 계정 전체 - 이전(암호화) 전 값이라 읽지 못했습니다 (아래 안내)")

    for a_id, name in targets:
        try:
            session=await Aws_Account_Service.services_aws_account_build_session(db, a_id)

            if a_id is not None:
                files=await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_files_list, session)
                if files and not dry_run:
                    await asyncio.to_thread(Aws_Account_Service.services_aws_account_template_files_delete, session)
                if files:
                    lines.append(f"  템플릿 파일 {len(files)}개 {'삭제 예정' if dry_run else '삭제'}  {name}")

            left=await asyncio.to_thread(Express_Service.services_express_list_managed, session)
            for resource in left:
                if resource.kind not in DATABASE_KINDS:
                    lines.append(f"  남아 있음  {Express_Service.services_express_resource_label(resource)}  ({name})")

            databases=[resource for resource in left if resource.kind in DATABASE_KINDS]
            if databases:
                for resource in await Database_Service.services_database_unaccounted_resources(db, databases):
                    note=""
                    # 태그가 붙은 보안그룹이라도 이름이 우리 DB 보안그룹이 아니면 마법사가 지우지 않는다 (cleanup.py 도 건너뛴다)
                    if resource.kind == "security_group":
                        try:
                            group_name=await asyncio.to_thread(Database_Service.services_database_security_group_name, session, resource.name)
                            if group_name is not None and not OWN_SG_NAME_RE.match(group_name):
                                note=" - 이름이 우리 DB 보안그룹이 아니라 마법사가 지우지 않아요"
                        except Exception:
                            note=" - 이름을 확인하지 못했어요"
                    database_lines.append(f"  확인 필요  {Express_Service.services_express_resource_label(resource)}  ({name}){note}")

        except Exception as e:
            lines.append(f"  확인 못 함  {name} :{mask_text(str(e))[:160]}")

    return lines, database_lines, unreadable


async def run(dry_run:bool, keep_images:bool) -> int:
    # 옛 DB 에는 새 열이 없을 수 있다 - 서버 시작과 같은 보정을 먼저 한다 (없으면 "no such column" 으로 죽는다)
    await bootstrap_schema()

    # 이전(암호화) 전 DB 면 연결 계정을 읽지 못한다 - 할 수 있는 것은 하고, 끝에서 크게 알린다 (요금이 계속 나갈 수 있다)
    plaintext_accounts=accounts_plaintext_count()

    async with AsyncSessionLocal() as db:
        report=await Deploy_Service.services_deploy_session_end(db, keep_images=keep_images, dry_run=dry_run)
        sweep, database_sweep, accounts_unreadable=await sweep_accounts(db, dry_run)

    # 원격 빌더가 켜 둔 빌드 인스턴스 - 서버 계정으로 한 번 (로컬 빌더면 EC2 를 부르지 않는다). 오류 줄은 실패로 센다
    report=dict(report)
    report["builders"]=[]
    if Remote_Builder.builder_is_remote():
        lines=await asyncio.to_thread(Remote_Builder.services_builder_sweep, get_aws_session(), not dry_run)
        report["builders"]=[line for line in lines if not Remote_Builder.builder_sweep_is_error(line)]
        report["failed"]=list(report["failed"])+[line for line in lines if Remote_Builder.builder_sweep_is_error(line)]

    unmigrated=accounts_unreadable or bool(plaintext_accounts)

    print("작업 종료 점검" + (" (보기만 - 실제로 멈추려면 --yes)" if dry_run else ""))
    print(f"리전 {settings.aws_region}\n")

    touched=False
    for key, label in LABELS.items():
        for item in report[key]:
            touched=True
            print(f"  {label}{' 예정' if dry_run and key in ('stopped', 'purged', 'databases', 'builders') else ''}  {item}")

    if not touched:
        print("  멈출 배포가 없습니다. 떠 있는 서비스도, 올려 둔 이미지도 없습니다." + (" (단, 연결 계정은 확인하지 못했습니다 - 아래 안내)" if unmigrated else ""))

    if sweep:
        print("\n계정 점검")
        print("\n".join(sweep))

    if database_sweep:
        print("\n확인이 필요한 DB 리소스 (지우지 않았습니다 - 스냅샷·비밀은 작업 종료가 지우지 않아요. 필요 없으면 python scripts/cleanup.py 로 목록을 보고 정리하세요)")
        print("\n".join(database_sweep))

    if any("aws login" in line for line in sweep + report["failed"]):
        print("\nAWS 로그인이 만료되었습니다. aws login 을 다시 한 뒤 이 스크립트를 한 번 더 실행하세요 - 그 전에는 AWS 쪽을 확인하거나 멈출 수 없습니다.")

    leftovers=[line for line in sweep if "남아 있음" in line]
    if leftovers and not dry_run:
        print("\n방금 내린 서비스는 사라지는 데 몇 분 걸립니다. 계속 남아 있으면 python scripts/cleanup.py 로 확인하세요.")

    print("\n남겨 둔 것(무료): CloudFormation 스택·IAM 역할, GitHub 앱 설치, 배포 기록(data/wizard.db), .env")
    print("남겨 둔 것(소액 요금): DB 비밀번호 비밀(Secrets Manager, 월 약 $0.40)·DB 스냅샷 - 작업 종료는 이것들을 지우지 않아요 / 삭제 정책 keep 으로 남긴 DB는 계속 요금이 나가요")
    print("전부 지우려면(이어서 할 것이 없을 때, DB 데이터도 사라져요): python scripts/cleanup.py 로 목록을 보고 --yes")
    print("이어서 하려면: aws login -> 서버 실행 -> 화면에서 멈춘 배포의 [다시 켜기]")

    # 끝난 것으로 착각하지 않게 맨 끝에 두고 0 이 아닌 값으로 끝낸다
    if unmigrated:
        print("\n주의 - " + MESSAGE_ACCOUNTS_UNMIGRATED)
        return 2

    return 1 if report["failed"] else 0


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="실제로 멈춘다")
    parser.add_argument("--keep-images", action="store_true", help="ECR 이미지는 남긴다 (다시 켤 때 빌드를 건너뛴다)")
    args=parser.parse_args()

    sys.exit(asyncio.run(run(dry_run=not args.yes, keep_images=args.keep_images)))


if __name__ == "__main__":
    main()
