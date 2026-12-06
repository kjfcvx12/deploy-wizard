import re
import json
import time
import secrets
import boto3
from botocore.exceptions import ClientError, BotoCoreError
from typing import Callable, Literal

from shared.masking import mask_text
from shared.settings import settings

from features.databases.scheme import Database_Need, Database_Unsupported, Database_Names, Database_Handles, Database_Endpoint
from features.envvars.scheme import Env_Found


DB_USERNAME='appuser'
DB_NAME='appdb'
DB_INSTANCE_CLASS='db.t4g.micro'
DB_STORAGE_GB=20
DB_PORT=5432
# 앱 작업이 DB 에 닿는 방법 - read_service_sg: Express 가 만든 서비스 보안그룹을 읽어 DB 보안그룹에 허용 / custom_sg: 우리 보안그룹을 작업에 직접 붙인다 (실제 확인 결과로 고른다)
DB_NETWORK_STRATEGY:Literal['read_service_sg', 'custom_sg']='read_service_sg'
# DB 가 이 상태가 되면 기다려도 소용없다
DB_BAD_STATUSES={'failed', 'deleting', 'deleted', 'inaccessible-encryption-credentials', 'storage-full', 'stopped', 'stopping'}
THROTTLE_CODES={'Throttling', 'ThrottlingException', 'RequestLimitExceeded'}
DENIED_CODES={'AccessDenied', 'AccessDeniedException', 'UnauthorizedOperation', 'UnauthorizedAccess'}
QUOTA_CODES={'InstanceQuotaExceeded', 'StorageQuotaExceeded', 'SecurityGroupLimitExceeded', 'SubnetGroupQuotaExceeded'}
# 데이터베이스 변수로 보는 이름 - 종류가 database 가 아니어도 이 꼴이면 후보 (DB_PASSWORD 는 secret 으로 분류되기도 한다)
DB_NAME_RE=re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL)_|PG(?=HOST$|PORT$|USER$|PASSWORD$|DATABASE$))')
# 접두어(DB_·DATABASE_·POSTGRES_·PG)를 떼고 남는 역할 이름
ROLE_RES={
    'host': re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL|PG)_?)?HOST$'),
    'port': re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL|PG)_?)?PORT$'),
    'user': re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL|PG)_?)?(?:USER|USERNAME)$'),
    'name': re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL|PG)_?)?(?:NAME|DATABASE|DB)$'),
    'password': re.compile(r'^(?:(?:DB|DATABASE|POSTGRES|POSTGRESQL|PG)_?)?(?:PASSWORD|PASS|PASSWD|PWD)$'),
}
ROLE_ORDER=('host', 'port', 'user', 'name', 'password')
# 만든 DB 의 사용자·DB 이름은 우리가 정한 값이라 앱이 받는 변수가 모두 있어야 한다 (포트는 선택)
REQUIRED_ROLES=(('host', 'DB 주소(HOST)'), ('user', 'DB 사용자(USER)'), ('name', 'DB 이름(NAME)'), ('password', 'DB 비밀번호(PASSWORD)'))
URL_NAME_RE=re.compile(r'(?:^|_)(?:URL|URI|DSN)(?:$|_)')
# 힌트(드라이버·패키지 이름)가 가리키는 엔진 - 짧은 낱말은 낱말 경계로만 맞춘다
POSTGRES_HINT_RE=re.compile(r'psycopg|postgres|(?<![a-z0-9])pg(?![a-z0-9])|asyncpg')
OTHER_HINT_RES=[
    ('MySQL', re.compile(r'mysql|mariadb')),
    ('MongoDB', re.compile(r'mongodb|mongoose|pymongo|mongoengine|(?<![a-z0-9])motor(?![a-z0-9])')),
]


class Database_Error(Exception):
    pass


class Database_Service:

    # 데이터베이스 변수 후보 - 종류가 database 이거나 DB_·POSTGRES_ 꼴 이름 (캐시 종류는 뺀다. 설정 종류는 DB_PORT 같은 역할 이름만)
    @staticmethod
    def services_database_candidates(found:list[Env_Found]) -> list[str]:
        names=[]
        for f in found:
            if f.kind == 'cache' or f.name in names:
                continue
            if f.kind == 'config' and not any(rx.match(f.name.upper()) for rx in ROLE_RES.values()):
                continue
            if f.kind == 'database' or DB_NAME_RE.match(f.name.upper()):
                names.append(f.name)
        return names


    # 감지 - PostgreSQL 이 필요한 앱이면 Database_Need, 데이터베이스는 쓰는데 자동으로 못 만들면 Database_Unsupported, 아니면 None
    @staticmethod
    def services_database_detect(found:list[Env_Found], hints:list[str]) -> Database_Need | Database_Unsupported | None:
        names=Database_Service.services_database_candidates(found)
        if not names:
            return None
        lowered=[h.lower() for h in hints]
        has_pg=any(POSTGRES_HINT_RE.search(h) for h in lowered)
        others=[label for label, rx in OTHER_HINT_RES if any(rx.search(h) for h in lowered)]
        if has_pg and others:
            return Database_Unsupported(reason=f"이 앱은 PostgreSQL과 {', '.join(others)}을 함께 쓰는 것으로 보입니다. 지금은 PostgreSQL 하나만 자동으로 만들 수 있어요.")
        if others:
            return Database_Unsupported(reason=f"이 앱은 {others[0]}을 쓰는 것으로 보입니다. 지금은 PostgreSQL만 자동으로 만들 수 있어요.")
        if not has_pg:
            return Database_Unsupported(reason="어떤 데이터베이스를 쓰는지 알 수 없어요. PostgreSQL을 쓰는 앱이면 직접 데이터베이스 주소를 입력해 주세요.")

        urls=[n for n in names if n.upper() == 'DATABASE_URL'] or [n for n in names if URL_NAME_RE.search(n.upper())]
        if urls:
            return Database_Need(engine='postgres', env_style='url', env_names=[urls[0]])

        parts={}
        for role in ROLE_ORDER:
            for n in names:
                if ROLE_RES[role].match(n.upper()) and n not in parts.values():
                    parts[role]=n
                    break
        missing=[label for role, label in REQUIRED_ROLES if role not in parts]
        if not missing:
            return Database_Need(engine='postgres', env_style='parts', env_names=list(parts.values()), parts=parts)
        return Database_Unsupported(reason=f"{', '.join(missing)} 변수가 없어요. 데이터베이스 주소(DATABASE_URL) 하나이거나 HOST·USER·PASSWORD·NAME 변수가 모두 있어야 자동으로 연결할 수 있어요.")


    # 배포 하나의 DB 자원 이름 - 같은 번호면 언제나 같은 이름
    @staticmethod
    def services_database_names(d_id:int) -> Database_Names:
        return Database_Names(identifier=f"dw-db-{d_id}", sg_name=f"dw-db-sg-{d_id}", subnet_group=f"dw-db-sng-{d_id}",
                              secret_name=f"deploy-wizard/db-{d_id}", stop_snapshot_prefix=f"dw-stop-{d_id}-")


    # 컨테이너에 넣을 값 - 비밀번호·접속 주소는 비밀 참조(secrets)로만, 평문 environment 에는 접속 정보만 (기획서 보안 규칙)
    @staticmethod
    def services_database_inject(need:Database_Need, secret_arn:str, host:str, port:int,
                                 db_name:str=DB_NAME, username:str=DB_USERNAME) -> tuple[dict[str, str], dict[str, str]]:
        if need.env_style == 'url':
            return {}, {need.env_names[0]: f"{secret_arn}:url::"}
        parts=need.parts or {}
        values={'host': host, 'port': str(port), 'user': username, 'name': db_name}
        environment={parts[role]: value for role, value in values.items() if role in parts}
        secrets={parts['password']: f"{secret_arn}:password::"} if 'password' in parts else {}
        return environment, secrets


    # AWS 오류 -> 한국어 Database_Error. hide 에 준 값(비밀번호)은 AWS 가 되돌려 줘도 글에서 지운다
    @staticmethod
    def services_database_aws_error(e:Exception, hide:tuple[str, ...]=()) -> 'Database_Error':
        code=e.response.get("Error", {}).get("Code", "") if isinstance(e, ClientError) else ""
        if code in DENIED_CODES:
            return Database_Error("연결된 AWS 계정에 DB를 만들 권한이 없어요. 계정 화면에서 [스택 업데이트]를 눌러 권한을 새로 받아 주세요")
        if code in QUOTA_CODES:
            return Database_Error("AWS 계정의 한도(DB 개수·저장 공간·보안그룹 등)에 걸렸어요. 쓰지 않는 DB나 보안그룹을 정리하거나 AWS에 한도 상향을 요청해 주세요")
        text=str(e.response.get("Error", {}).get("Message", "")) if isinstance(e, ClientError) else str(e)
        for secret in hide:
            if secret:
                text=text.replace(secret, "****")
        return Database_Error(f"DB 준비 중 AWS 오류 :{mask_text(text)[:200]}")


    # 저장된 DB 비밀을 읽어 사용자 이름·비밀번호가 든 dict 로 - 깨졌으면 비밀 이름만 알려 준다 (값은 절대 글에 넣지 않는다)
    @staticmethod
    def services_database_read_secret(secretsmanager, secret_id:str, secret_label:str) -> dict:
        damaged=Database_Error(f"저장된 DB 비밀이 깨져 있어요. AWS 콘솔의 Secrets Manager 에서 '{secret_label}' 비밀을 확인해 주세요")
        try:
            value=json.loads(secretsmanager.get_secret_value(SecretId=secret_id)["SecretString"])
        except (ValueError, KeyError, TypeError):
            raise damaged from None
        if not isinstance(value, dict) or not value.get("password") or not value.get("username"):
            raise damaged
        return value


    # 기본 VPC 와 서로 다른 가용 영역의 서브넷 하나씩 - 서브넷 그룹은 두 영역 이상이 필요하다
    @staticmethod
    def services_database_default_network(session:boto3.Session) -> tuple[str, list[str]]:
        ec2=session.client("ec2")
        vpcs=ec2.describe_vpcs(Filters=[{"Name": "isDefault", "Values": ["true"]}])["Vpcs"]
        if not vpcs:
            raise Database_Error("기본 VPC에 서로 다른 가용 영역의 서브넷이 2개 이상 있어야 해요. 이 계정에는 기본 VPC가 없어요")
        vpc_id=vpcs[0]["VpcId"]
        subnets=ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])["Subnets"]
        by_az={}
        for subnet in sorted(subnets, key=lambda s: s["SubnetId"]):
            by_az.setdefault(subnet["AvailabilityZone"], subnet["SubnetId"])
        if len(by_az) < 2:
            raise Database_Error("기본 VPC에 서로 다른 가용 영역의 서브넷이 2개 이상 있어야 해요")
        return vpc_id, [by_az[az] for az in sorted(by_az)]


    # DB 만들기 - 서브넷 그룹, 보안그룹(들어오는 규칙 없음), 비밀, DB 순서. 이미 있는 것은 다시 쓴다 (실패한 시도를 이어서 할 수 있게)
    @staticmethod
    def services_database_provision(session:boto3.Session, names:Database_Names, on_progress:Callable[[str], None]) -> Database_Handles:
        tags=[{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]
        password=secrets.token_urlsafe(24)
        try:
            vpc_id, subnet_ids=Database_Service.services_database_default_network(session)
            rds=session.client("rds")
            ec2=session.client("ec2")
            secretsmanager=session.client("secretsmanager")

            on_progress("DB 네트워크(서브넷 그룹)를 준비합니다")
            try:
                rds.create_db_subnet_group(DBSubnetGroupName=names.subnet_group, DBSubnetGroupDescription="deploy-wizard database",
                                           SubnetIds=subnet_ids, Tags=tags)
            except ClientError as e:
                if e.response["Error"]["Code"] != "DBSubnetGroupAlreadyExists":
                    raise
                on_progress("이전에 만든 서브넷 그룹을 다시 씁니다")

            on_progress("DB 보안그룹을 만듭니다 (들어오는 규칙 없이 시작)")
            try:
                security_group_id=ec2.create_security_group(
                    GroupName=names.sg_name, Description="deploy-wizard database", VpcId=vpc_id,
                    TagSpecifications=[{"ResourceType": "security-group", "Tags": tags}])["GroupId"]
            except ClientError as e:
                if e.response["Error"]["Code"] != "InvalidGroup.Duplicate":
                    raise
                found=ec2.describe_security_groups(Filters=[{"Name": "group-name", "Values": [names.sg_name]},
                                                            {"Name": "vpc-id", "Values": [vpc_id]}])["SecurityGroups"]
                if not found:
                    raise Database_Error("같은 이름의 보안그룹이 있다고 하는데 찾을 수 없어요. AWS 콘솔에서 확인해 주세요")
                security_group_id=found[0]["GroupId"]
                on_progress("이전에 만든 보안그룹을 다시 씁니다")

            on_progress("DB 접속 정보를 비밀 저장소에 보관합니다")
            try:
                secret_arn=secretsmanager.create_secret(
                    Name=names.secret_name, SecretString=json.dumps({"username": DB_USERNAME, "password": password}), Tags=tags)["ARN"]
            except ClientError as e:
                if e.response["Error"]["Code"] != "ResourceExistsException":
                    raise
                secret_arn=secretsmanager.describe_secret(SecretId=names.secret_name)["ARN"]
                password=Database_Service.services_database_read_secret(secretsmanager, secret_arn, names.secret_name)["password"]
                on_progress("이전에 만든 비밀을 다시 씁니다")

            on_progress("PostgreSQL DB 를 만듭니다 (작은 단일 인스턴스, 외부 공개 없음, 저장 암호화)")
            try:
                rds.create_db_instance(
                    DBInstanceIdentifier=names.identifier, DBInstanceClass=DB_INSTANCE_CLASS, Engine="postgres", DBName=DB_NAME,
                    MasterUsername=DB_USERNAME, MasterUserPassword=password, AllocatedStorage=DB_STORAGE_GB,
                    VpcSecurityGroupIds=[security_group_id], DBSubnetGroupName=names.subnet_group,
                    PubliclyAccessible=False, StorageEncrypted=True, Tags=tags)
            except ClientError as e:
                if e.response["Error"]["Code"] != "DBInstanceAlreadyExists":
                    raise
                on_progress("이전에 만든 DB 를 이어서 씁니다")

        except Database_Error:
            raise
        except (ClientError, BotoCoreError) as e:
            raise Database_Service.services_database_aws_error(e, hide=(password,)) from None

        return Database_Handles(security_group_id=security_group_id, subnet_group_name=names.subnet_group,
                                secret_arn=secret_arn, identifier=names.identifier)


    # DB 가 available 이고 주소가 나올 때까지 기다린다 - 아직 안 보이는 순간(DBInstanceNotFound)은 계속 기다린다
    @staticmethod
    def services_database_wait_available(session:boto3.Session, identifier:str, on_progress:Callable[[str], None],
                                         timeout_seconds:int=1800) -> Database_Endpoint:
        rds=session.client("rds")
        deadline=time.monotonic() + timeout_seconds
        last_status=None

        while True:
            try:
                instances=rds.describe_db_instances(DBInstanceIdentifier=identifier)["DBInstances"]
            except ClientError as e:
                if e.response["Error"]["Code"] not in THROTTLE_CODES | {"DBInstanceNotFound"}:
                    raise Database_Service.services_database_aws_error(e) from None
                instances=[]
            except BotoCoreError as e:
                raise Database_Service.services_database_aws_error(e) from None

            if instances:
                status=instances[0]["DBInstanceStatus"]
                endpoint=instances[0].get("Endpoint") or {}
                if status != last_status:
                    on_progress(f"DB 상태: {status}")
                    last_status=status
                if status in DB_BAD_STATUSES or status.startswith("incompatible"):
                    raise Database_Error(f"DB 가 쓸 수 없는 상태({status})가 됐어요. AWS 콘솔의 RDS 이벤트를 확인해 주세요")
                if status == "available" and endpoint.get("Address"):
                    return Database_Endpoint(host=endpoint["Address"], port=int(endpoint.get("Port") or DB_PORT))

            if time.monotonic() >= deadline:
                raise Database_Error(f"DB 준비 시간이 {timeout_seconds // 60}분을 넘었어요. AWS 콘솔의 RDS 에서 상태를 확인해 주세요")
            time.sleep(settings.deploy_poll_seconds)


    # 원본 보안그룹에서 오는 PostgreSQL 연결을 DB 보안그룹에 허용 - 같은 그룹을 주면 자기 자신 참조 규칙(custom_sg 전략)
    @staticmethod
    def services_database_allow_from(session:boto3.Session, db_security_group_id:str, source_security_group_id:str, port:int=DB_PORT) -> None:
        ec2=session.client("ec2")
        try:
            ec2.authorize_security_group_ingress(
                GroupId=db_security_group_id,
                IpPermissions=[{"IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                                "UserIdGroupPairs": [{"GroupId": source_security_group_id}]}])
        except ClientError as e:
            if e.response["Error"]["Code"] != "InvalidPermission.Duplicate":
                raise Database_Service.services_database_aws_error(e) from None
        except BotoCoreError as e:
            raise Database_Service.services_database_aws_error(e) from None


    # custom_sg 전략 - Express 의 networkConfiguration 값. 서브넷은 보내지 않고 Express 기본값에 맡긴다 (securityGroups 만 보내도 되는지는 실제 확인 전)
    @staticmethod
    def services_database_task_sg_params(handles:Database_Handles) -> dict:
        return {"securityGroups": [handles.security_group_id]}


    # url 형식 변수를 위해 비밀에 접속 주소를 덧붙인다 - 비밀번호는 읽은 값 그대로, 로그에는 남기지 않는다
    @staticmethod
    def services_database_publish_url(session:boto3.Session, secret_arn:str, need:Database_Need, endpoint:Database_Endpoint,
                                      db_name:str=DB_NAME, on_progress:Callable[[str], None]|None=None) -> None:
        if need.env_style != 'url':
            return
        secretsmanager=session.client("secretsmanager")
        current={}
        try:
            current=Database_Service.services_database_read_secret(secretsmanager, secret_arn, secret_arn)
            current["url"]=f"postgresql://{current['username']}:{current['password']}@{endpoint.host}:{endpoint.port}/{db_name}"
            secretsmanager.put_secret_value(SecretId=secret_arn, SecretString=json.dumps(current))
        except (ClientError, BotoCoreError) as e:
            raise Database_Service.services_database_aws_error(e, hide=(str(current.get('password', '')),)) from None
        if on_progress:
            on_progress("DB 접속 주소를 비밀에 기록했습니다")
