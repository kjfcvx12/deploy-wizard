import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from botocore.exceptions import ClientError

from shared.aws_session import get_aws_session, get_account_id
from shared.settings import settings

from features.accounts.services import TEMPLATE_VERSION

# 퀵 생성 링크용 템플릿 공개 - 서버 계정의 S3 버킷 하나에 CloudFormation 템플릿을 올리고 templates/ 아래만 누구나 읽게 한다
# 사용자 콘솔이 템플릿 주소(templateURL)를 읽어야 퀵 생성 링크가 동작한다. 템플릿에는 비밀이 없다 (파라미터 값은 링크가 따로 싣는다)
# 이 스크립트가 만든 버킷은 cleanup.py / session_end.py 가 건드리지 않는다 (둘 다 ecs:service·ecr:repository 와 사용자 계정의 cf-templates-* 만 본다). 용량은 수 KB 라 요금이 사실상 없다
#
# python scripts/publish_template.py          계획만 보기 (AWS 에 쓰지 않는다)
# python scripts/publish_template.py --yes    실제로 만들고 올리기 (여러 번 실행해도 같은 결과)

TEMPLATE_PATH=Path(__file__).resolve().parent.parent / "features" / "accounts" / "cloudformation" / "deploy_wizard_role.yaml"
BUCKET_PREFIX="deploy-wizard-templates-"
KEY_PREFIX="templates/"
TEMPLATE_CONTENT_TYPE="text/yaml; charset=utf-8"


# 버킷 이름 - 서버 계정 번호를 붙여 전역에서 겹치지 않게 한다
def bucket_name(account_id:str) -> str:
    return f"{BUCKET_PREFIX}{account_id}"


# 올릴 파일 이름 - 템플릿 버전을 넣어 옛 스택이 가리키던 주소가 그대로 남게 한다
def template_key() -> str:
    return f"{KEY_PREFIX}deploy_wizard_role-v{TEMPLATE_VERSION}.yaml"


# 사용자 콘솔이 읽을 템플릿 주소 (경로 방식)
def template_url(region:str, bucket:str, key:str) -> str:
    return f"https://s3.{region}.amazonaws.com/{bucket}/{key}"


# 버킷 정책 - templates/ 아래 객체 읽기만 모두에게 허용한다. 목록·쓰기·다른 경로는 열지 않는다
def bucket_policy(bucket:str) -> str:
    return json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "PublicReadTemplates",
            "Effect": "Allow",
            "Principal": "*",
            "Action": "s3:GetObject",
            "Resource": f"arn:aws:s3:::{bucket}/{KEY_PREFIX}*",
        }],
    })


# 버킷이 있는지 - 있으면 True, 없으면 False. 남의 버킷이면(403) 멈춘다
def bucket_exists(s3, bucket:str, account_id:str) -> bool:
    try:
        s3.head_bucket(Bucket=bucket, ExpectedBucketOwner=account_id)
        return True

    except ClientError as e:
        code=str(e.response.get("Error", {}).get("Code"))

        if code in ("404", "NoSuchBucket", "NotFound"):
            return False

        if code in ("301", "PermanentRedirect"):
            raise SystemExit(f"버킷 {bucket} 이 이미 있지만 다른 리전에 있습니다. 설정한 리전을 그 버킷의 리전으로 맞추거나 다른 버킷 이름을 쓰세요. 올리지 않고 멈춥니다")

        if code in ("403", "AccessDenied", "Forbidden"):
            raise SystemExit(f"버킷 {bucket} 이 이미 있지만 이 계정의 것이 아니거나 접근할 수 없습니다. 올리지 않고 멈춥니다")

        raise


# 버킷 만들기 - 있으면 그대로. 서울 같은 리전은 LocationConstraint 가 필요하고 us-east-1 은 보내지 않는다
def bucket_create(s3, bucket:str, region:str) -> None:
    args={"Bucket": bucket}

    if region != "us-east-1":
        args["CreateBucketConfiguration"]={"LocationConstraint": region}

    try:
        s3.create_bucket(**args)

    except ClientError as e:
        if e.response.get("Error", {}).get("Code") != "BucketAlreadyOwnedByYou":
            raise


# 계획 또는 실행 - yes 가 아니면 읽기 호출(계정 번호, 버킷 확인)만 한다. 반환: .env 에 넣을 주소
def publish(session, region:str, yes:bool) -> str:
    account_id=get_account_id(session)
    bucket=bucket_name(account_id)
    key=template_key()
    url=template_url(region, bucket, key)
    s3=session.client("s3", region_name=region)
    exists=bucket_exists(s3, bucket, account_id)

    print(f"리전      {region}")
    print(f"버킷      {bucket} ({'이미 있음' if exists else '새로 만듦'})")
    print(f"파일      {key}  <- {TEMPLATE_PATH.name} (템플릿 버전 {TEMPLATE_VERSION})")
    print("공개      templates/ 아래 객체 읽기(s3:GetObject)만. 퍼블릭 액세스 차단 중 정책 두 항목(BlockPublicPolicy, RestrictPublicBuckets)만 해제")
    print(f"태그      {settings.managed_tag_key}={settings.managed_tag_value}")

    if not yes:
        print("\n계획만 표시했습니다 (AWS 에 쓰지 않았습니다). 실제로 만들고 올리려면 --yes 를 붙이세요.")
        return url

    body=TEMPLATE_PATH.read_bytes()

    if not exists:
        bucket_create(s3, bucket, region)

    # 정책을 붙이려면 BlockPublicPolicy·RestrictPublicBuckets 를 먼저 풀어야 한다. ACL 쪽 차단은 그대로 둔다
    steps=[
        ("버킷 태그(put_bucket_tagging)", lambda: s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": [{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]})),
        ("퍼블릭 액세스 차단 설정(put_public_access_block)", lambda: s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
            "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": False, "RestrictPublicBuckets": False})),
        ("버킷 정책(put_bucket_policy)", lambda: s3.put_bucket_policy(Bucket=bucket, Policy=bucket_policy(bucket))),
        ("템플릿 올리기(put_object)", lambda: s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=TEMPLATE_CONTENT_TYPE)),
    ]

    for label, step in steps:
        try:
            step()

        except ClientError as e:
            code=e.response.get("Error", {}).get("Code")
            raise SystemExit(f"'{label}' 단계에서 실패했습니다 ({code}). 앞 단계까지는 적용됐을 수 있습니다. 버킷이 이미 만들어져 태그가 붙어 있을 수 있고, 같은 명령을 다시 실행해도 안전합니다 (같은 값으로 덮어씁니다)")

    print("\n올렸습니다.")
    return url


# 진입 - 인자를 읽고 주소를 알려준다
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="실제로 버킷을 만들고 템플릿을 올린다")
    args=parser.parse_args()

    url=publish(get_aws_session(), settings.aws_region, args.yes)

    print(f"\n템플릿 주소  {url}")
    print("아래 한 줄을 .env 에 넣고 서버를 다시 시작하세요\n")
    print(f"AWS_TEMPLATE_URL={url}")


if __name__ == "__main__":
    main()
