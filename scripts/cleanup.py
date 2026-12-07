import sys
import time
import argparse
from pathlib import Path
from botocore.exceptions import ClientError, BotoCoreError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.aws_session import get_aws_session
from shared.masking import mask_text
from shared.settings import settings
from shared.migrate import migrate_db_path, migrate_plaintext_count_file, MESSAGE_ACCOUNTS_UNMIGRATED

# 모델을 import 해야 이전(암호화) 검사가 암호화 열을 안다
from features.accounts import models as account_models
from features.notifications import models as notification_models
from features.auth import models as auth_models
from features.databases import models as database_models

from features.express.services import Express_Service, DATABASE_KINDS
from features.databases.services import Database_Service, Database_Error, DB_CLEANUP_RETRIES, DB_CLEANUP_RETRY_SECONDS, CLEANUP_RETRY_CODES

# 정리 스크립트 - 실습 끝날 때마다 한 번 (기획서 05장)
# managed-by=deploy-wizard 태그가 붙은 것만 찾는다. 다른 리소스는 건드리지 않는다 (이름 모양만 보고 지우지 않는다 - 태그 API 가 준 목록만)
# 서비스·ECR 저장소에 더해 DB 자원도 지운다: RDS 인스턴스(최종 스냅샷 없이) -> 스냅샷·서브넷 그룹·보안그룹 -> DB 비밀 (복구 기간 없이)
# 이 스크립트는 "이어서 할 것이 없다"는 뜻이라 DB 데이터도 남기지 않는다. 이어서 할 DB 는 session_end.py 가 스냅샷으로 남긴다
# 개발 계정(.env 의 프로파일)만 본다. DB 가 이전(암호화) 전이면 끝에 알리고 0 이 아닌 값으로 끝낸다 (DB 는 읽기 전용으로만 연다)
#
# python scripts/cleanup.py          목록만 보기
# python scripts/cleanup.py --yes    실제로 삭제


# 지우기 전에 알리는 글 - 이 스크립트는 DB 데이터까지 지운다
DB_WARNING="주의: 지우면 DB 와 그 안의 데이터, 스냅샷, DB 비밀번호 비밀(Secrets Manager)까지 모두 사라집니다 (최종 스냅샷도 남기지 않아요). 되돌릴 수 없어요. 이어서 쓸 DB 라면 이 스크립트 말고 python scripts/session_end.py 를 쓰세요."

# 이미 없는 것을 지우려 할 때 AWS 가 주는 오류 - 지운 것으로 본다
INSTANCE_GONE={"DBInstanceNotFound"}
SNAPSHOT_GONE={"DBSnapshotNotFound"}
SUBNET_GROUP_GONE={"DBSubnetGroupNotFoundFault", "DBSubnetGroupNotFound"}
SECURITY_GROUP_GONE={"InvalidGroup.NotFound"}
SECRET_GONE={"ResourceNotFoundException"}


# 이전(암호화) 전 값이 남은 연결 계정 수 - 못 세면 None
def accounts_plaintext_count() -> int | None:
    try:
        counts=migrate_plaintext_count_file(migrate_db_path(settings.db_url))
    except Exception:
        return None
    return sum(count for key, count in counts.items() if key.startswith("aws_accounts."))


# 하나 지우기 - 이미 없으면 지운 것으로 보고, 의존성 때문이면 몇 번 다시 시도한다. 성공이면 None, 끝내 안 되면 오류 코드(또는 마스킹한 글)
def delete_one(call, gone:set[str]) -> str | None:
    code=""
    for attempt in range(DB_CLEANUP_RETRIES):
        try:
            call()
            return None
        except ClientError as e:
            code=e.response["Error"]["Code"]
            if code in gone:
                return None
            if code not in CLEANUP_RETRY_CODES:
                return code
        except BotoCoreError as e:
            return mask_text(str(e))[:160]
        if attempt < DB_CLEANUP_RETRIES - 1:
            time.sleep(DB_CLEANUP_RETRY_SECONDS)
    return code


# DB 자원 지우기 - 목록(태그 API 가 준 것)에 있는 DB 인스턴스 -> 스냅샷·서브넷 그룹·보안그룹 -> 비밀 차례. 하나가 실패해도 나머지는 계속한다
# 반환: 지우지 못한 것의 ARN 목록
def delete_databases(session, resources:list) -> list[str]:
    rds=session.client("rds")
    ec2=session.client("ec2")
    secretsmanager=session.client("secretsmanager")
    by_kind={kind: [r for r in resources if r.kind == kind] for kind in DATABASE_KINDS}
    failed=[]

    # 실패 한 줄 알리기
    def fail(resource, error:str) -> None:
        print(f"삭제 실패  {resource.arn} :{error}")
        failed.append(resource.arn)

    # 이미 지우는 중이면 새로 지우라고 하지 않고 끝나기만 기다린다
    def instance_deleting(name:str) -> bool:
        try:
            return Database_Service.services_database_instance_status(rds, name) == "deleting"
        except Exception:
            return False

    # 1. DB 인스턴스 - 모두 지우라고 한 뒤 사라질 때까지 기다린다 (보안그룹·서브넷 그룹은 DB 가 사라져야 지워진다)
    requested=[]
    for resource in by_kind["rds_instance"]:
        error=delete_one(lambda name=resource.name: rds.delete_db_instance(DBInstanceIdentifier=name, SkipFinalSnapshot=True, DeleteAutomatedBackups=True),
                         INSTANCE_GONE)
        if error == "InvalidDBInstanceState" and instance_deleting(resource.name):
            error=None
        if error:
            fail(resource, error)
        else:
            requested.append(resource)
    for resource in requested:
        try:
            Database_Service.services_database_wait_gone(session, resource.name, lambda message: print(f"  {message}"))
            print(f"삭제 완료  {resource.arn}")
        except Database_Error as e:
            fail(resource, str(e))

    # 2. 스냅샷·서브넷 그룹·보안그룹
    steps=(("rds_snapshot", lambda name: rds.delete_db_snapshot(DBSnapshotIdentifier=name), SNAPSHOT_GONE),
           ("rds_subnet_group", lambda name: rds.delete_db_subnet_group(DBSubnetGroupName=name), SUBNET_GROUP_GONE),
           ("security_group", lambda name: ec2.delete_security_group(GroupId=name), SECURITY_GROUP_GONE))
    for kind, call, gone in steps:
        for resource in by_kind[kind]:
            error=delete_one(lambda name=resource.name: call(name), gone)
            if error:
                fail(resource, error)
            else:
                print(f"삭제 완료  {resource.arn}")

    # 3. 비밀 - 복구 기간 없이 바로 지운다 (이 스크립트는 이어서 할 것이 없다는 뜻이라서)
    for resource in by_kind["secret"]:
        error=delete_one(lambda arn=resource.arn: secretsmanager.delete_secret(SecretId=arn, ForceDeleteWithoutRecovery=True), SECRET_GONE)
        if error:
            fail(resource, error)
        else:
            print(f"삭제 완료  {resource.arn}")

    return failed


# 목록을 보이고 --yes 면 지운다. 반환: 종료 코드 (이전 전 DB 면 2, 지우지 못한 것이 있으면 1)
def run(yes:bool) -> int:
    plaintext_accounts=accounts_plaintext_count()

    session=get_aws_session()
    resources=Express_Service.services_express_list_managed(session)

    if not resources:
        print(f"{settings.managed_tag_key}={settings.managed_tag_value} 태그가 붙은 리소스가 없습니다 (개발 계정).")
        return unmigrated_notice(plaintext_accounts)

    print(f"{settings.managed_tag_key}={settings.managed_tag_value} 리소스 {len(resources)}개\n")
    for resource in resources:
        print(f"  [{resource.kind}] {resource.arn}")

    has_databases=any(resource.kind in DATABASE_KINDS for resource in resources)

    if not yes:
        if has_databases:
            print("\n" + DB_WARNING)
        print("\n목록만 표시했습니다. 삭제하려면 --yes 를 붙이세요.")
        return unmigrated_notice(plaintext_accounts)

    if has_databases:
        print("\n" + DB_WARNING)

    print()
    failed=[]
    for resource in resources:
        if resource.kind not in ("ecs_service", "ecr_repository"):
            continue
        try:
            if resource.kind == "ecs_service":
                Express_Service.services_express_delete(session, resource.arn)
            else:
                Express_Service.services_express_delete_repository(session, resource.name)
            print(f"삭제 요청  {resource.arn}")

        except Exception as e:
            print(f"삭제 실패  {resource.arn} :{e}")
            failed.append(resource.arn)

    if has_databases:
        failed+=delete_databases(session, resources)

    print("\nALB·보안그룹 등 Express Mode가 만든 나머지는 서비스 삭제가 끝나면 AWS가 회수합니다.")
    print("몇 분 뒤 콘솔에서 로드밸런서가 남아 있지 않은지 한 번 확인하세요.")
    if has_databases:
        print("DB·스냅샷·서브넷 그룹·보안그룹·비밀은 위에 '삭제 완료'로 적힌 것만 지워졌습니다.")
    if failed:
        print(f"\n지우지 못한 것 {len(failed)}개 - 위 '삭제 실패' 줄을 확인하세요.")

    code=unmigrated_notice(plaintext_accounts)
    return code or (1 if failed else 0)


# 이전 전 DB 안내 - 연결 계정 쪽을 "남은 것 없음"으로 착각하지 않게 맨 끝에 알리고 2. 아니면 0
def unmigrated_notice(plaintext_accounts:int | None) -> int:
    if not plaintext_accounts:
        return 0

    print("\n주의 - " + MESSAGE_ACCOUNTS_UNMIGRATED)
    return 2


# 진입 - 인자를 읽고 종료 코드로 끝낸다
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="실제로 삭제한다")
    args=parser.parse_args()

    sys.exit(run(args.yes))


if __name__ == "__main__":
    main()
