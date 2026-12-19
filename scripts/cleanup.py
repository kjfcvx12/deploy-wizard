import sys
import argparse
from pathlib import Path
from botocore.exceptions import ClientError, BotoCoreError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.aws_session import get_aws_session
from shared.settings import settings
from shared.migrate import migrate_db_path, migrate_plaintext_count_file, MESSAGE_ACCOUNTS_UNMIGRATED

# 모델을 import 해야 이전(암호화) 검사가 암호화 열을 안다
from features.accounts import models as account_models
from features.notifications import models as notification_models
from features.auth import models as auth_models
from features.databases import models as database_models
from features.gallery import models as gallery_models

from features.express.services import Express_Service, DATABASE_KINDS
from features.databases.services import Database_Service, Database_Error, OWN_SG_NAME_RE, OWN_INSTANCE_RE, OWN_SECRET_RE
from features.builds.remote import Remote_Builder

# 정리 스크립트 - 실습 끝날 때마다 한 번 (기획서 05장)
# managed-by=deploy-wizard 태그가 붙은 것만 찾는다. 다른 리소스는 건드리지 않는다 (이름 모양만 보고 지우지 않는다 - 태그 API 가 준 목록만)
# 서비스·ECR 저장소에 더해 DB 자원도 지운다: RDS 인스턴스(최종 스냅샷 없이) -> 스냅샷·서브넷 그룹·보안그룹 -> DB 비밀 (복구 기간 없이)
# 이 스크립트는 "이어서 할 것이 없다"는 뜻이라 DB 데이터도 남기지 않는다. 이어서 할 DB 는 session_end.py 가 스냅샷으로 남긴다
# 원격 빌더(BUILDER=remote)가 켜 둔 빌드 인스턴스도 찾아 --yes 면 끈다 (태그가 맞는 것만)
# 개발 계정(.env 의 프로파일)만 본다. DB 가 이전(암호화) 전이면 끝에 알리고 0 이 아닌 값으로 끝낸다 (DB 는 읽기 전용으로만 연다)
#
# python scripts/cleanup.py          목록만 보기
# python scripts/cleanup.py --yes    실제로 삭제


# 지우기 전에 알리는 글 - 이 스크립트는 DB 데이터까지 지운다
DB_WARNING="주의: 지우면 DB 와 그 안의 데이터, 스냅샷(우리 태그가 붙은 것만), DB 비밀번호 비밀(Secrets Manager)까지 모두 사라집니다 (최종 스냅샷도 남기지 않아요). 되돌릴 수 없어요. 이어서 쓸 DB 라면 이 스크립트 말고 python scripts/session_end.py 를 쓰세요."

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


# DB 자원 지우기 - 목록(태그 API 가 준 것)에 있는 DB 인스턴스 -> 스냅샷·서브넷 그룹·보안그룹 -> 비밀 차례. 하나가 실패해도 나머지는 계속한다
# 반환: 지우지 못한 것의 이름표(label) 목록. 비밀은 ARN 대신 이름만 출력한다
def delete_databases(session, resources:list) -> list[str]:
    rds=session.client("rds")
    ec2=session.client("ec2")
    secretsmanager=session.client("secretsmanager")
    by_kind={kind: [r for r in resources if r.kind == kind] for kind in DATABASE_KINDS}
    label=Express_Service.services_express_resource_label
    retrying=Database_Service.services_database_delete_retrying
    failed=[]
    # DB 인스턴스를 지우지 못한(아직 살아 있을 수 있는) 배포 번호 - 그 DB 의 비밀번호 비밀은 지우지 않는다
    alive_ids=set()

    # 실패 한 줄 알리기
    def fail(resource, error:str) -> None:
        print(f"삭제 실패  {label(resource)} :{error}")
        failed.append(label(resource))

    # 지우지 않고 건너뛴 한 줄 알리기 (실패로 세지 않는다)
    def skip(resource, reason:str) -> None:
        print(f"건너뜀  {label(resource)} :{reason}")

    # 이미 지우는 중이면 새로 지우라고 하지 않고 끝나기만 기다린다
    def instance_deleting(name:str) -> bool:
        try:
            return Database_Service.services_database_instance_status(rds, name) == "deleting"
        except Exception:
            return False

    # 인스턴스 이름에서 배포 번호 (우리 이름 규칙이 아니면 None)
    def instance_id(resource) -> int | None:
        match=OWN_INSTANCE_RE.match(resource.name)
        return int(match.group(1)) if match else None

    # 1. DB 인스턴스 - 모두 지우라고 한 뒤 사라질 때까지 기다린다 (보안그룹·서브넷 그룹은 DB 가 사라져야 지워진다)
    requested=[]
    for resource in by_kind["rds_instance"]:
        _, error=retrying(lambda name=resource.name: rds.delete_db_instance(DBInstanceIdentifier=name, SkipFinalSnapshot=True, DeleteAutomatedBackups=True),
                          INSTANCE_GONE)
        if error == "InvalidDBInstanceState" and instance_deleting(resource.name):
            error=None
        if error:
            fail(resource, error)
            alive_ids.add(instance_id(resource))
        else:
            requested.append(resource)
    for resource in requested:
        try:
            Database_Service.services_database_wait_gone(session, resource.name, lambda message: print(f"  {message}"))
            print(f"삭제 완료  {label(resource)}")
        except Database_Error as e:
            fail(resource, str(e))
            alive_ids.add(instance_id(resource))

    # 2. 스냅샷·서브넷 그룹 (만드는 중인 스냅샷은 InvalidDBSnapshotState 라 기다렸다 다시 시도한다)
    for kind, call, gone in (("rds_snapshot", lambda name: rds.delete_db_snapshot(DBSnapshotIdentifier=name), SNAPSHOT_GONE),
                             ("rds_subnet_group", lambda name: rds.delete_db_subnet_group(DBSubnetGroupName=name), SUBNET_GROUP_GONE)):
        for resource in by_kind[kind]:
            _, error=retrying(lambda name=resource.name: call(name), gone)
            if error:
                fail(resource, error)
            else:
                print(f"삭제 완료  {label(resource)}")

    # 3. 보안그룹 - 태그가 있어도 이름이 우리 DB 보안그룹(dw-db-sg-<번호>)일 때만 지운다 (Express 가 만든 그룹 등은 건드리지 않는다)
    for resource in by_kind["security_group"]:
        try:
            group_name=Database_Service.services_database_security_group_name(session, resource.name)
        except (ClientError, BotoCoreError) as e:
            fail(resource, f"보안그룹 이름을 확인하지 못했어요 ({e.response['Error']['Code'] if isinstance(e, ClientError) else type(e).__name__})")
            continue
        if group_name is None:
            print(f"삭제 완료  {label(resource)} (이미 없음)")
        elif not OWN_SG_NAME_RE.match(group_name):
            skip(resource, "이름이 우리 DB 보안그룹이 아님")
        else:
            _, error=retrying(lambda name=resource.name: ec2.delete_security_group(GroupId=name), SECURITY_GROUP_GONE)
            if error:
                fail(resource, error)
            else:
                print(f"삭제 완료  {label(resource)}")

    # 4. 비밀 - 복구 기간 없이 바로 지운다 (이 스크립트는 이어서 할 것이 없다는 뜻이라서). 그 DB 가 아직 살아 있으면 비밀번호를 잃지 않게 지우지 않는다
    for resource in by_kind["secret"]:
        match=OWN_SECRET_RE.match(resource.name)
        if match and int(match.group(1)) in alive_ids:
            fail(resource, f"건너뜀: DB(dw-db-{match.group(1)})를 지우지 못해 비밀번호를 지키려고 남겼어요")
            continue
        _, error=retrying(lambda arn=resource.arn: secretsmanager.delete_secret(SecretId=arn, ForceDeleteWithoutRecovery=True), SECRET_GONE)
        if error:
            fail(resource, error)
        else:
            print(f"삭제 완료  {label(resource)}")

    return failed


# 남은 빌드 인스턴스를 보이고 yes 면 끈다 - 로컬 빌더면 EC2 를 부르지 않는다. 반환: 오류 줄 수
def sweep_builders(session, yes:bool) -> int:
    if not Remote_Builder.builder_is_remote():
        return 0

    errors=0
    for line in Remote_Builder.services_builder_sweep(session, yes):
        if Remote_Builder.builder_sweep_is_error(line):
            errors+=1
            print(f"실패  {line}")
        else:
            print(f"{'종료' if yes else '종료 예정'}  {line}")

    return errors


# 목록을 보이고 --yes 면 지운다. 반환: 종료 코드 (이전 전 DB 면 2, 지우지 못한 것이 있으면 1)
def run(yes:bool) -> int:
    plaintext_accounts=accounts_plaintext_count()

    session=get_aws_session()
    builder_errors=sweep_builders(session, yes)
    resources=Express_Service.services_express_list_managed(session)

    if not resources:
        print(f"{settings.managed_tag_key}={settings.managed_tag_value} 태그가 붙은 리소스가 없습니다 (개발 계정).")
        return unmigrated_notice(plaintext_accounts) or (1 if builder_errors else 0)

    print(f"{settings.managed_tag_key}={settings.managed_tag_value} 리소스 {len(resources)}개\n")
    for resource in resources:
        print(f"  {Express_Service.services_express_resource_label(resource)}")

    has_databases=any(resource.kind in DATABASE_KINDS for resource in resources)

    if not yes:
        if has_databases:
            print("\n" + DB_WARNING)
        print("\n목록만 표시했습니다. 삭제하려면 --yes 를 붙이세요.")
        return unmigrated_notice(plaintext_accounts) or (1 if builder_errors else 0)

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
    return code or (1 if failed or builder_errors else 0)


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
