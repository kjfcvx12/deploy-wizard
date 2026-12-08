import re
import json
import time
import asyncio
import tomllib
import secrets
import boto3
from pathlib import Path
from datetime import datetime, timezone
from botocore.exceptions import ClientError, BotoCoreError
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Callable, Literal

from shared.masking import mask_text
from shared.settings import settings

from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need, Database_Unsupported, Database_Names, Database_Handles, Database_Endpoint, Database_Record, Database_Read
from features.envvars.scheme import Env_Found
from features.express.services import Express_Service, DATABASE_KINDS


DB_USERNAME='appuser'
DB_NAME='appdb'
DB_INSTANCE_CLASS='db.t4g.micro'
DB_STORAGE_GB=20
DB_PORT=5432
# 멈춤 스냅샷이 available 이 될 때까지 / DB 가 사라질 때까지 기다리는 한도(초)
DB_SNAPSHOT_TIMEOUT_SECONDS=3600
DB_DELETE_TIMEOUT_SECONDS=1800
# 보안그룹·서브넷 그룹은 DB 가 사라진 직후엔 잠깐 못 지운다 - 이만큼 다시 시도한다
DB_CLEANUP_RETRIES=5
# 기다리는 중 연결·시간 초과 같은 botocore 오류가 이만큼 연달아 나오면 그때 멈춘다 (한 번 끊겼다고 몇 분 기다린 일을 버리지 않는다)
DB_POLL_BOTO_TOLERANCE=3
DB_CLEANUP_RETRY_SECONDS=15
# 앱 작업이 DB 에 닿는 방법 - read_service_sg: Express 가 만든 서비스 보안그룹을 읽어 DB 보안그룹에 허용 / custom_sg: 우리 보안그룹을 작업에 직접 붙인다 (실제 확인 결과로 고른다)
DB_NETWORK_STRATEGY:Literal['read_service_sg', 'custom_sg']='read_service_sg'
# DB 가 이 상태가 되면 기다려도 소용없다
DB_BAD_STATUSES={'failed', 'deleting', 'deleted', 'inaccessible-encryption-credentials', 'storage-full', 'stopped', 'stopping'}
THROTTLE_CODES={'Throttling', 'ThrottlingException', 'RequestLimitExceeded'}
DENIED_CODES={'AccessDenied', 'AccessDeniedException', 'UnauthorizedOperation', 'UnauthorizedAccess'}
# 스냅샷은 만들어지는 중(creating)이면 아직 못 지운다 - 기다렸다 다시 시도한다
CLEANUP_RETRY_CODES={'DependencyViolation', 'InvalidDBSubnetGroupStateFault', 'InvalidDBSubnetGroupState', 'InvalidDBSnapshotState'}
# 연결·시간 초과 같은 botocore 오류는 코드가 없다 - 오류 글 앞에 이 말을 붙여 구분한다
BOTO_ERROR_PREFIX="연결 오류"
# 우리 DB 보안그룹 이름 앞부분 (dw-db-sg-<번호>) - 이름을 만들 때 쓴다
DB_SG_NAME_PREFIX='dw-db-sg-'
# 우리 DB 보안그룹 이름 전체 - 태그가 붙어 있어도 이 꼴(dw-db-sg-<번호>)이 아니면 마법사가 지우지 않는다. 접두어만 보면 dw-db-sg-foo 도 통과한다
OWN_SG_NAME_RE=re.compile(r'^dw-db-sg-\d+$')
CLEANUP_GONE_CODES={'InvalidGroup.NotFound', 'DBSubnetGroupNotFoundFault', 'DBSubnetGroupNotFound'}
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


# 매니페스트 하나에서 읽는 최대 크기 (바이트) - 힌트는 의존성 이름만 필요하다
DB_HINT_FILE_LIMIT=200 * 1024
# 의존성 줄에서 이름이 끝나는 자리 (버전 조건·extras·환경 표식·URL 지정)
REQUIREMENT_NAME_END_RE=re.compile(r'[<>=!~;\[\s@(,]')
# pyproject.toml 을 읽지 못할 때 따옴표 안의 이름 후보를 건지는 정규식
QUOTED_NAME_RE=re.compile(r'["\']([A-Za-z0-9][A-Za-z0-9_.\-]*)')
# DB 가 이미 이 상태면 새로 만들 수 없다 (멈춤·복원·삭제 흐름이 맡는다)
DB_NOT_CREATABLE_STATES={'snapshotted', 'snapshotting', 'restoring', 'deleting', 'deleted'}
# 스냅샷에서 복원할 수 있는 상태 - restoring 은 복원하다 서버가 꺼진 흔적이라 같은 복원을 이어서 한다
DB_RESTORABLE_STATES={'snapshotted', 'restoring'}
# 멈출 수 있는 상태 - snapshotting 은 멈추다 끊긴 흔적이라 같은 스냅샷 이름으로 이어서 끝낸다
DB_STOPPABLE_STATES={'available', 'snapshotting'}
# 삭제 방식 (deploy_databases.delete_policy)
DB_DELETE_POLICIES=('snapshot', 'keep', 'drop')
# 기록이 "DB 가 살아 있을 수 있다"고 하는 상태 - 이때 AWS 에 DB·서브넷 그룹·보안그룹이 있는 것은 자연스럽다 (작업 종료가 따로 멈추거나 알린다)
DB_PRESENT_STATES={'creating', 'available', 'snapshotting', 'restoring', 'deleting'}
# 자원 이름에서 배포 번호를 읽는 규칙 (services_database_names 의 이름 규칙과 같다)
OWN_INSTANCE_RE=re.compile(r'^dw-db-(\d+)$')
OWN_SUBNET_GROUP_RE=re.compile(r'^dw-db-sng-(\d+)$')
OWN_SNAPSHOT_RE=re.compile(r'^dw-(?:stop|final)-(\d+)-')
OWN_SECRET_RE=re.compile(r'^deploy-wizard/db-(\d+)$')
# 서비스를 만든 직후엔 describe 의 activeConfigurations 가 비어 있을 수 있다 - 작업 보안그룹을 이만큼 다시 읽어 본다 (간격은 settings.deploy_poll_seconds)
DB_TASK_SG_TRIES=6
# RDS 는 SSL 접속만 받는다(PostgreSQL 15 이상의 기본) - AWS 인증서 묶음을 이미지에 넣고 서버 인증서까지 확인해 접속한다 (소유자 2026-12-08)
DB_CA_URL="https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem"
# 최상위 폴더에 둔다 - ADD --chmod=644 는 새로 만드는 폴더도 644 로 만들어 root 아닌 앱이 읽지 못한다
DB_CA_PATH="/deploy-wizard-rds-ca.pem"
# libpq·asyncpg 는 PGSSLMODE·PGSSLROOTCERT, node-pg 는 PGSSLMODE·NODE_EXTRA_CA_CERTS, postgres.js 는 PGSSL·NODE_EXTRA_CA_CERTS 를 읽는다
DB_SSL_ENVIRONMENT={"PGSSLMODE": "verify-full", "PGSSLROOTCERT": DB_CA_PATH, "NODE_EXTRA_CA_CERTS": DB_CA_PATH, "PGSSL": "verify-full"}


# snapshot_id·delete_requested·restore_requested·resumable - 실패 시점까지 AWS 에서 일어난 일 (멈춤: 스냅샷 id, DB 삭제를 요청했는지 / 복원: 복원을 요청했는지). 부른 쪽이 기록 상태를 정하는 데 쓴다
class Database_Error(Exception):

    def __init__(self, message:str="", snapshot_id:str|None=None, delete_requested:bool=False, restore_requested:bool=False, resumable:bool=False):
        super().__init__(message)
        self.snapshot_id=snapshot_id
        self.delete_requested=delete_requested
        self.restore_requested=restore_requested
        # 멈춤 중 모호하게 실패했고 DB 가 사라졌다고 확인하지 못했다 - 기록을 snapshotting 으로 남겨 이어서 끝내게 한다
        self.resumable=resumable


# 사용자가 DB 를 만들지 아직 고르지 않았다 - 파이프라인이 needs_input 으로 멈춘다
class Database_Pending(Exception):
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


    # 앱 루트의 매니페스트에서 의존성·드라이버 이름(소문자) 모으기 - 하위 폴더는 보지 않고, 읽지 못하는 파일은 건너뛴다
    @staticmethod
    def services_database_hints(app_path:Path) -> list[str]:
        hints=[]

        # 이름 하나를 소문자로 모은다 (빈 이름·중복은 건너뜀)
        def add(name:str) -> None:
            name=name.strip().lower()
            if name and name not in hints:
                hints.append(name)

        # 파일을 최대 크기만큼만 읽는다 - 못 읽으면 None
        def read(path:Path) -> str|None:
            try:
                with path.open("rb") as f:
                    return f.read(DB_HINT_FILE_LIMIT).decode("utf-8", errors="replace")
            except OSError:
                return None

        # 의존성 한 줄에서 패키지 이름만 떼어 모은다
        def add_requirement(line:str) -> None:
            add(REQUIREMENT_NAME_END_RE.split(line.strip(), 1)[0])

        try:
            requirement_files=sorted(app_path.glob("requirements*.txt"))
        except OSError:
            requirement_files=[]
        for path in requirement_files:
            text=read(path)
            for line in (text or "").splitlines():
                line=line.split("#", 1)[0].strip()
                if line and not line.startswith("-"):
                    add_requirement(line)

        text=read(app_path / "pyproject.toml")
        if text is not None:
            try:
                data=tomllib.loads(text)
                project=data.get("project") or {}
                for line in project.get("dependencies") or []:
                    add_requirement(str(line))
                for lines in (project.get("optional-dependencies") or {}).values():
                    for line in lines:
                        add_requirement(str(line))
                for name in (((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}):
                    if name != "python":
                        add(name)
            except (ValueError, TypeError, AttributeError):
                for name in QUOTED_NAME_RE.findall(text):
                    add(name)

        text=read(app_path / "Pipfile")
        if text is not None:
            try:
                data=tomllib.loads(text)
                for section in ("packages", "dev-packages"):
                    for name in data.get(section) or {}:
                        add(name)
            except (ValueError, TypeError):
                pass

        text=read(app_path / "package.json")
        if text is not None:
            try:
                data=json.loads(text)
                for section in ("dependencies", "devDependencies"):
                    for name in (data.get(section) or {}) if isinstance(data, dict) else []:
                        add(str(name))
            except (ValueError, TypeError):
                pass

        return hints


    # 분석 단계의 DB 감지 - PostgreSQL 이 필요하면 deploy_databases 에 detected 로 기록한다 (이미 있으면 감지 내용만 갱신하고 상태·이름표는 그대로)
    # Database_Unsupported 와 None 은 아무것도 저장하지 않고 그대로 돌려준다. 커밋은 여기서 한다
    @staticmethod
    async def services_database_prepare(db:AsyncSession, d_id:int, found:list[Env_Found], hints:list[str]) -> Database_Need | Database_Unsupported | None:
        need=Database_Service.services_database_detect(found, hints)
        if not isinstance(need, Database_Need):
            return need

        detected={"engine": need.engine, "env_style": need.env_style, "env_names": json.dumps(need.env_names, ensure_ascii=False),
                  "need_json": need.model_dump_json()}
        if await Database_Crud.crud_database_get_by_d_id(db, d_id) is None:
            # 주인은 배포 기록에서 읽는다 (deploys 가 이 파일을 임포트하므로 순환을 피해 함수 안에서 임포트한다)
            from features.deploys.services import Deploy_Service

            deploy=await Deploy_Service.services_deploy_get_owned(db, d_id, None)
            names=Database_Service.services_database_names(d_id)
            # 만들 때 고른 삭제 방식이 있으면 그것을, 없으면 snapshot
            await Database_Crud.crud_database_create(db, {"d_id": d_id, "u_id": deploy.u_id, "identifier": names.identifier,
                                                          "state": "detected", "delete_policy": deploy.db_delete_policy or "snapshot", **detected})
        else:
            await Database_Crud.crud_database_update(db, d_id, detected)
        await db.commit()
        return need


    # 이 배포의 DB 기록 상태 - 기록이 없으면 None. 파이프라인이 DB 단계를 보여 줄지 정한다
    @staticmethod
    async def services_database_state(db:AsyncSession, d_id:int) -> str | None:
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
        return row.state if row else None


    # 배포들의 DB 응답 - d_id -> Database_Read (DB 줄이 없는 배포는 빠진다). 한 번의 쿼리로 읽는다
    @staticmethod
    async def services_database_read_many(db:AsyncSession, d_ids:list[int]) -> dict[int, Database_Read]:
        rows=await Database_Crud.crud_database_get_by_d_ids(db, d_ids)
        return {row.d_id: Database_Read.model_validate(row) for row in rows}


    # 사용자가 고른 삭제 방식을 DB 줄에 적는다 (flush 까지 - 커밋은 부른 쪽). 줄이 없으면 아무것도 하지 않는다
    @staticmethod
    async def services_database_choose_policy(db:AsyncSession, d_id:int, policy:str) -> None:
        if policy not in DB_DELETE_POLICIES:
            raise ValueError("DB 삭제 방식이 올바르지 않아요 (snapshot·keep·drop 중 하나)")
        await Database_Crud.crud_database_update(db, d_id, {"delete_policy": policy})


    # 지금 떠 있는 DB 의 컨테이너 주입값 (environment, secrets) - 읽기만 한다. 기록이 없거나 db_mode 가 create 가 아니거나 available 이 아니면 ({}, {})
    # 서비스 갱신은 primaryContainer 를 통째로 바꾸므로 갱신하는 곳(파이프라인·자동 복구)이 이 값을 다시 보내야 한다. AWS 호출·쓰기 없음, 비밀 값 없음(참조만)
    @staticmethod
    async def services_database_runtime_values(db:AsyncSession, deploy) -> tuple[dict[str, str], dict[str, str]]:
        if deploy.db_mode != 'create':
            return {}, {}
        row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
        if row is None or row.state != 'available' or not row.endpoint or not row.secret_arn or not row.need_json:
            return {}, {}
        need=Database_Need.model_validate_json(row.need_json)
        return Database_Service.services_database_inject(need, row.secret_arn, row.endpoint, row.port or DB_PORT)


    # 사용자 환경변수와 DB 주입값 합치기 - DB 가 채우는 이름은 사용자가 넣은 값을 버리고 DB 값이 이긴다 (같은 이름을 environment 와 secrets 에 같이 보내면 안 된다)
    # (합친 environment 또는 None, 사용자 값을 버린 이름 목록)을 돌려준다
    # DB 를 연결할 때는 SSL 설정을 기본값으로 더한다 - 이것은 접속 값이 아니라서 사용자가 넣은 값이 이긴다
    @staticmethod
    def services_database_merge_environment(user_env:dict[str, str], db_environment:dict[str, str],
                                            db_secrets:dict[str, str]) -> tuple[dict[str, str] | None, list[str]]:
        db_names=set(db_environment) | set(db_secrets)
        dropped=[name for name in user_env if name in db_names]
        defaults=DB_SSL_ENVIRONMENT if db_names else {}
        defaults={k: v for k, v in defaults.items() if k not in db_names}
        merged={**defaults, **{k: v for k, v in user_env.items() if k not in db_names}, **db_environment}
        return merged or None, dropped


    # 이미지에 RDS 인증서 묶음을 넣는 Dockerfile 한 줄 - 빌드할 때 AWS 에서 받는다
    @staticmethod
    def services_database_ca_instruction() -> str:
        return f"ADD --chmod=644 {DB_CA_URL} {DB_CA_PATH}"


    # provisioning_db 단계 본체 - (environment, secrets, network) 를 돌려준다. DB 가 필요 없으면 빈 값
    # db_mode 가 아직 비었으면 Database_Pending. 이미 available 이면 만들지 않고 주입값만 다시 만든다 (이어하기)
    # Database_Error 는 그대로 올려 파이프라인이 단계를 실패로 만든다 (기록은 failed 로 바꾸고 아무것도 지우지 않는다)
    # 멈춘 DB(snapshotted)는 스냅샷에서 복원한다 - info 를 주면 {"restored_snapshot_id": 복원에 쓴 스냅샷}을 채워 파이프라인이 running 뒤에 이전 스냅샷을 정리하게 한다
    @staticmethod
    async def services_database_step(db:AsyncSession, session:boto3.Session, deploy, buffer_add:Callable[..., None],
                                      info:dict|None=None) -> tuple[dict, dict, dict | None]:
        d_id=deploy.d_id
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
        if row is None or deploy.db_mode == 'none':
            return {}, {}, None
        if deploy.db_mode is None:
            raise Database_Pending()
        if deploy.db_mode != 'create':
            raise Database_Error("DB 만들기 선택값이 올바르지 않아요 (create·none 중 하나)")
        if not row.need_json:
            raise Database_Error("DB 감지 기록이 없어요. 다시 배포하면 다시 감지해요")
        need=Database_Need.model_validate_json(row.need_json)
        names=Database_Service.services_database_names(d_id)

        if row.state == 'available' and row.endpoint and row.secret_arn:
            buffer_add("이미 만든 DB를 그대로 씁니다")
            endpoint=Database_Endpoint(host=row.endpoint, port=row.port or DB_PORT)
            security_group_id=row.security_group_id
            secret_arn=row.secret_arn
        elif row.state in DB_RESTORABLE_STATES:
            handles, endpoint, restored_id=await Database_Service.services_database_restore_for_deploy(db, session, deploy, buffer_add)
            if info is not None:
                info["restored_snapshot_id"]=restored_id
            security_group_id=handles.security_group_id
            secret_arn=handles.secret_arn
            buffer_add("DB를 복원했어요")
        else:
            if row.state in DB_NOT_CREATABLE_STATES:
                raise Database_Error(f"이 DB는 지금 상태({row.state})라 새로 만들 수 없어요. 멈춘 배포는 [다시 켜기]로 복원해요")
            await Database_Crud.crud_database_update(db, d_id, {"state": 'creating'})
            await db.commit()
            known={}
            try:
                handles=await asyncio.to_thread(Database_Service.services_database_provision, session, names, buffer_add, known)
                await Database_Crud.crud_database_update(db, d_id, handles.model_dump(exclude={"identifier"}))
                await db.commit()
                buffer_add("DB가 준비되길 기다립니다 (보통 5~10분 걸려요)")
                endpoint=await asyncio.to_thread(Database_Service.services_database_wait_available, session, handles.identifier, buffer_add)
                await asyncio.to_thread(Database_Service.services_database_publish_url, session, handles.secret_arn, need, endpoint,
                                        on_progress=buffer_add, secret_label=names.secret_name)
                if DB_NETWORK_STRATEGY == 'custom_sg':
                    await asyncio.to_thread(Database_Service.services_database_allow_from, session, handles.security_group_id,
                                            handles.security_group_id, endpoint.port)
                await Database_Crud.crud_database_update(db, d_id, {"state": 'available', "endpoint": endpoint.host, "port": endpoint.port})
                await db.commit()
            except Exception:
                # 중간에 알게 된 이름표는 남기고 상태만 failed 로 - 지우지 않는다
                await db.rollback()
                await Database_Crud.crud_database_update(db, d_id, {**known, "state": 'failed'})
                await db.commit()
                raise
            security_group_id=handles.security_group_id
            secret_arn=handles.secret_arn
            buffer_add("DB를 쓸 수 있어요")

        environment, secrets_ref=Database_Service.services_database_inject(need, secret_arn, endpoint.host, endpoint.port)
        network=None
        if DB_NETWORK_STRATEGY == 'custom_sg':
            if not security_group_id:
                raise Database_Error("DB 보안그룹 기록이 없어요. AWS 콘솔의 보안그룹을 확인해 주세요")
            network=Database_Service.services_database_task_sg_params(
                Database_Handles(security_group_id=security_group_id, subnet_group_name=row.subnet_group_name or names.subnet_group,
                                 secret_arn=secret_arn, identifier=names.identifier))
        return environment, secrets_ref, network


    # read_service_sg 전략 - 서비스가 생긴 뒤 작업 보안그룹을 읽어 DB 보안그룹이 그 그룹에서 오는 연결을 받게 한다. 허용한 그룹 수를 돌려준다
    # 작업 보안그룹을 읽지 못하면 경고만 남기고 실패로 만들지 않는다 (이미 허용돼 있을 수 있다)
    @staticmethod
    async def services_database_allow_task_sg(db:AsyncSession, session:boto3.Session, deploy, service_arn:str,
                                              buffer_add:Callable[..., None], sleeper=None) -> int:
        if DB_NETWORK_STRATEGY != 'read_service_sg' or deploy.db_mode != 'create':
            return 0
        row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
        if row is None or row.state != 'available' or not row.security_group_id:
            return 0

        # 서비스를 만든 직후엔 describe 가 비어 있을 수 있어 몇 번 다시 읽는다
        sleep=sleeper or asyncio.sleep
        groups=[]
        for attempt in range(DB_TASK_SG_TRIES):
            groups=await asyncio.to_thread(Express_Service.services_express_task_security_groups, session, service_arn)
            if groups or attempt == DB_TASK_SG_TRIES - 1:
                break
            await sleep(settings.deploy_poll_seconds)
        if not groups:
            buffer_add("작업 보안그룹을 읽지 못해 DB 접속 허용을 못 했어요. 앱이 DB에 연결하지 못하면 AWS 콘솔에서 DB 보안그룹이 서비스 보안그룹의 5432 연결을 받게 해 주세요", 'warn')
            return 0

        for group in groups:
            await asyncio.to_thread(Database_Service.services_database_allow_from, session, row.security_group_id, group, row.port or DB_PORT)
        buffer_add(f"DB가 서비스의 연결을 받도록 허용했어요 (보안그룹 {len(groups)}개)")
        return len(groups)


    # 서비스를 지우기 전에 - 거둘 접속 허용 규칙의 대상(작업 보안그룹)을 읽는다. 지운 뒤에는 읽을 수 없다. 거둘 일이 없으면 None, 못 읽으면 빈 목록
    @staticmethod
    async def services_database_task_groups(db:AsyncSession, session:boto3.Session, deploy, service_arn:str) -> list[str]|None:
        if DB_NETWORK_STRATEGY != 'read_service_sg':
            return None
        row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
        if row is None or row.state in ('detected', 'deleted') or not row.security_group_id:
            return None
        return await asyncio.to_thread(Express_Service.services_express_task_security_groups, session, service_arn)


    # 서비스를 지운 뒤 - DB 보안그룹에서 작업 보안그룹의 허용 규칙을 거둔다. 남으면 AWS 가 작업 보안그룹을 못 지워 서비스 정리가 끝나지 않는다 (2026-12-08 실제 확인)
    # 서비스는 이미 지웠으니 실패해도 올리지 않고 사용자에게 알릴 글을 돌려준다 (알릴 것이 없으면 None)
    @staticmethod
    async def services_database_revoke_task_groups(db:AsyncSession, session:boto3.Session, deploy, groups:list[str]|None) -> str|None:
        if groups is None:
            return None
        row=await Database_Crud.crud_database_get_by_d_id(db, deploy.d_id)
        manual=(f"서비스 정리가 끝나지 않으면 로드밸런서 요금이 계속될 수 있으니, AWS 콘솔의 보안그룹 "
                f"{Database_Service.services_database_names(deploy.d_id).sg_name} 에서 5432 규칙을 지워 주세요")
        if not groups:
            return f"작업 보안그룹을 읽지 못해 DB 접속 허용 규칙을 거두지 못했어요. {manual}"
        try:
            for group in groups:
                await asyncio.to_thread(Database_Service.services_database_revoke_from, session, row.security_group_id, group, row.port or DB_PORT)
        except Database_Error as e:
            return f"DB 접속 허용 규칙을 거두지 못했어요 ({e}). 연결 계정이면 [스택 업데이트] 후에는 자동으로 거둬요. {manual}"
        return None


    # 태그가 붙은 DB 자원 중 기록으로 설명되지 않는 것 - 작업 종료가 "확인이 필요한 DB 리소스"로 알린다 (읽기만, 지우지 않는다)
    # 설명되는 것: 기록된 스냅샷(snapshot_id 와 같은 이름)과 그 번호의 비밀(지운 기록이면 스냅샷을 남겼을 때만), 기록이 DB 가 있다고 하는 상태의 인스턴스·서브넷 그룹·보안그룹
    # 설명되지 않는 것: 기록 없는 이름, 기록은 멈췄다·지웠다인데 AWS 에 남은 인스턴스·그룹 (요금이 샐 수 있다)
    @staticmethod
    def services_database_unaccounted(rows:list, resources:list) -> list:
        by_d_id={row.d_id: row for row in rows}
        group_ids={row.security_group_id: row for row in rows if row.security_group_id}
        unaccounted=[]

        for resource in resources:
            row=None
            present_only=False
            if resource.kind == 'rds_instance':
                match=OWN_INSTANCE_RE.match(resource.name)
                row, present_only=by_d_id.get(int(match.group(1))) if match else None, True
            elif resource.kind == 'rds_subnet_group':
                match=OWN_SUBNET_GROUP_RE.match(resource.name)
                row, present_only=by_d_id.get(int(match.group(1))) if match else None, True
            elif resource.kind == 'rds_snapshot':
                # 기록된 스냅샷(snapshot_id) 하나만 설명된다 - 예전 멈춤 스냅샷처럼 기록에서 빠진 것은 알린다
                match=OWN_SNAPSHOT_RE.match(resource.name)
                row=by_d_id.get(int(match.group(1))) if match else None
                if row is not None and row.snapshot_id != resource.name:
                    row=None
            elif resource.kind == 'secret':
                # 지운(deleted) 기록은 스냅샷을 남겼을 때만 비밀이 남는 게 자연스럽다
                match=OWN_SECRET_RE.match(resource.name)
                row=by_d_id.get(int(match.group(1))) if match else None
                if row is not None and row.state == 'deleted' and not row.snapshot_id:
                    row=None
            elif resource.kind == 'security_group':
                row, present_only=group_ids.get(resource.name), True
            else:
                continue

            if row is None or (present_only and row.state not in DB_PRESENT_STATES):
                unaccounted.append(resource)

        return unaccounted


    # 위 판정에 쓸 기록을 DB 에서 읽어 판정한다 - 기록을 못 읽으면 전부 확인이 필요한 것으로 본다 (조용히 빼지 않는다)
    @staticmethod
    async def services_database_unaccounted_resources(db:AsyncSession, resources:list) -> list:
        try:
            rows=await Database_Crud.crud_database_get_all(db)
        except Exception:
            await db.rollback()
            return [resource for resource in resources if resource.kind in DATABASE_KINDS]
        return Database_Service.services_database_unaccounted(rows, resources)


    # 지우는 배포들(번호 목록 또는 하위 쿼리)의 DB 줄 지우기 - AWS 는 부르지 않는다. 남은 자원은 먼저 services_database_leftover_summary 로 알려야 한다. flush 까지, 커밋은 부른 쪽
    @staticmethod
    async def services_database_forget_deploys(db:AsyncSession, d_ids) -> int:
        return await Database_Crud.crud_database_delete_by_d_ids(db, d_ids)


    # 남는 DB 자원 한 줄씩 - 계정 삭제 응답용. labels 는 배포 번호 -> 레포 주소. AWS 는 부르지 않는다 (읽기만)
    # 알리는 것: 상태가 deleted 도 detected 도 아닌 DB 줄, 그리고 deleted 라도 스냅샷을 남긴 줄 (스냅샷 정책으로 지우면 스냅샷·비밀이 남는다). 비밀은 있다는 사실만 - ARN·값은 넣지 않는다
    @staticmethod
    async def services_database_leftover_summary(db:AsyncSession, labels:dict[int, str]) -> list[str]:
        lines=[]
        for row in sorted(await Database_Crud.crud_database_get_by_d_ids(db, list(labels)), key=lambda r: r.d_id):
            if row.state == 'detected' or (row.state == 'deleted' and not row.snapshot_id):
                continue
            details=[row.state]
            if row.snapshot_id:
                details.append(f"스냅샷 {row.snapshot_id}")
            if row.secret_arn:
                details.append("비밀 남음")
            lines.append(f"#{row.d_id} {labels[row.d_id]} DB({', '.join(details)})")
        return lines


    # 배포 하나의 DB 자원 이름 - 같은 번호면 언제나 같은 이름
    @staticmethod
    def services_database_names(d_id:int) -> Database_Names:
        return Database_Names(identifier=f"dw-db-{d_id}", sg_name=f"{DB_SG_NAME_PREFIX}{d_id}", subnet_group=f"dw-db-sng-{d_id}",
                              secret_name=f"deploy-wizard/db-{d_id}", stop_snapshot_prefix=f"dw-stop-{d_id}-", final_snapshot_prefix=f"dw-final-{d_id}-")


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


    # 서브넷 그룹 만들기 - 이미 있으면 다시 쓴다 (만들기·복원이 같이 쓴다)
    @staticmethod
    def services_database_ensure_subnet_group(rds, names:Database_Names, subnet_ids:list[str], tags:list[dict], on_progress:Callable[[str], None]) -> None:
        on_progress("DB 네트워크(서브넷 그룹)를 준비합니다")
        try:
            rds.create_db_subnet_group(DBSubnetGroupName=names.subnet_group, DBSubnetGroupDescription="deploy-wizard database",
                                       SubnetIds=subnet_ids, Tags=tags)
        except ClientError as e:
            if e.response["Error"]["Code"] != "DBSubnetGroupAlreadyExists":
                raise
            on_progress("이전에 만든 서브넷 그룹을 다시 씁니다")


    # DB 보안그룹 만들기(들어오는 규칙 없음) - 이미 있으면 찾아서 다시 쓴다. 보안그룹 id 를 돌려준다
    @staticmethod
    def services_database_ensure_security_group(ec2, names:Database_Names, vpc_id:str, tags:list[dict], on_progress:Callable[[str], None]) -> str:
        on_progress("DB 보안그룹을 만듭니다 (들어오는 규칙 없이 시작)")
        try:
            return ec2.create_security_group(
                GroupName=names.sg_name, Description="deploy-wizard database", VpcId=vpc_id,
                TagSpecifications=[{"ResourceType": "security-group", "Tags": tags}])["GroupId"]
        except ClientError as e:
            if e.response["Error"]["Code"] != "InvalidGroup.Duplicate":
                raise
        found=ec2.describe_security_groups(Filters=[{"Name": "group-name", "Values": [names.sg_name]},
                                                    {"Name": "vpc-id", "Values": [vpc_id]}])["SecurityGroups"]
        if not found:
            raise Database_Error("같은 이름의 보안그룹이 있다고 하는데 찾을 수 없어요. AWS 콘솔에서 확인해 주세요")
        on_progress("이전에 만든 보안그룹을 다시 씁니다")
        return found[0]["GroupId"]


    # DB 만들기 - 서브넷 그룹, 보안그룹(들어오는 규칙 없음), 비밀, DB 순서. 이미 있는 것은 다시 쓴다 (실패한 시도를 이어서 할 수 있게)
    # known 을 주면 각 이름표를 알게 되는 대로 채운다 - 중간에 실패해도 부른 쪽이 기록해 둘 수 있게
    @staticmethod
    def services_database_provision(session:boto3.Session, names:Database_Names, on_progress:Callable[[str], None],
                                    known:dict[str, str]|None=None) -> Database_Handles:
        tags=[{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]
        password=secrets.token_urlsafe(24)
        try:
            vpc_id, subnet_ids=Database_Service.services_database_default_network(session)
            rds=session.client("rds")
            ec2=session.client("ec2")
            secretsmanager=session.client("secretsmanager")

            Database_Service.services_database_ensure_subnet_group(rds, names, subnet_ids, tags, on_progress)
            if known is not None:
                known["subnet_group_name"]=names.subnet_group
            security_group_id=Database_Service.services_database_ensure_security_group(ec2, names, vpc_id, tags, on_progress)
            if known is not None:
                known["security_group_id"]=security_group_id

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
            if known is not None:
                known["secret_arn"]=secret_arn

            on_progress("PostgreSQL DB 를 만듭니다 (작은 단일 인스턴스, 외부 공개 없음, 저장 암호화)")
            try:
                rds.create_db_instance(
                    DBInstanceIdentifier=names.identifier, DBInstanceClass=DB_INSTANCE_CLASS, Engine="postgres", DBName=DB_NAME,
                    MasterUsername=DB_USERNAME, MasterUserPassword=password, AllocatedStorage=DB_STORAGE_GB,
                    VpcSecurityGroupIds=[security_group_id], DBSubnetGroupName=names.subnet_group,
                    PubliclyAccessible=False, StorageEncrypted=True, CopyTagsToSnapshot=True, Tags=tags)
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


    # DB 가 available 이고 주소가 나올 때까지 기다린다 - 아직 안 보이는 순간(DBInstanceNotFound)·한도(스로틀)·연결 오류 한두 번(DB_POLL_BOTO_TOLERANCE 번 연달아면 멈춘다)은 계속 기다린다
    @staticmethod
    def services_database_wait_available(session:boto3.Session, identifier:str, on_progress:Callable[[str], None],
                                         timeout_seconds:int=1800) -> Database_Endpoint:
        rds=session.client("rds")
        deadline=time.monotonic() + timeout_seconds
        last_status=None
        boto_errors=0

        while True:
            try:
                instances=rds.describe_db_instances(DBInstanceIdentifier=identifier)["DBInstances"]
                boto_errors=0
            except ClientError as e:
                boto_errors=0
                if e.response["Error"]["Code"] not in THROTTLE_CODES | {"DBInstanceNotFound"}:
                    raise Database_Service.services_database_aws_error(e) from None
                instances=[]
            except BotoCoreError as e:
                boto_errors+=1
                if boto_errors >= DB_POLL_BOTO_TOLERANCE:
                    raise Database_Service.services_database_aws_error(e) from None
                instances=[]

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


    # 허용 규칙 회수 - allow_from 이 넣은 것과 같은 모양만 지운다 (사용자가 직접 넣은 규칙은 그대로). 규칙이나 그룹이 이미 없으면 끝난 것으로 본다
    @staticmethod
    def services_database_revoke_from(session:boto3.Session, db_security_group_id:str, source_security_group_id:str, port:int=DB_PORT) -> None:
        try:
            session.client("ec2").revoke_security_group_ingress(
                GroupId=db_security_group_id,
                IpPermissions=[{"IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                                "UserIdGroupPairs": [{"GroupId": source_security_group_id}]}])
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("InvalidPermission.NotFound", "InvalidGroup.NotFound"):
                raise Database_Service.services_database_aws_error(e) from None
        except BotoCoreError as e:
            raise Database_Service.services_database_aws_error(e) from None


    # custom_sg 전략 - Express 의 networkConfiguration 값. 서브넷은 보내지 않고 Express 기본값에 맡긴다 (securityGroups 만 보내도 되는지는 실제 확인 전)
    @staticmethod
    def services_database_task_sg_params(handles:Database_Handles) -> dict:
        return {"securityGroups": [handles.security_group_id]}


    # url 형식 변수를 위해 비밀에 접속 주소를 덧붙인다 - 비밀번호는 읽은 값 그대로, 로그에는 남기지 않는다
    # secret_label: 오류 글에 보일 비밀 이름 (names.secret_name) - ARN 은 계정 번호가 들어 있어 배포 로그에 넣지 않는다
    @staticmethod
    def services_database_publish_url(session:boto3.Session, secret_arn:str, need:Database_Need, endpoint:Database_Endpoint,
                                      db_name:str=DB_NAME, on_progress:Callable[[str], None]|None=None, secret_label:str='deploy-wizard/db-*') -> None:
        if need.env_style != 'url':
            return
        secretsmanager=session.client("secretsmanager")
        current={}
        try:
            current=Database_Service.services_database_read_secret(secretsmanager, secret_arn, secret_label)
            current["url"]=f"postgresql://{current['username']}:{current['password']}@{endpoint.host}:{endpoint.port}/{db_name}"
            secretsmanager.put_secret_value(SecretId=secret_arn, SecretString=json.dumps(current))
        except (ClientError, BotoCoreError) as e:
            raise Database_Service.services_database_aws_error(e, hide=(str(current.get('password', '')),)) from None
        if on_progress:
            on_progress("DB 접속 주소를 비밀에 기록했습니다")


    # 스냅샷 이름 뒤에 붙이는 UTC 시각 글자
    @staticmethod
    def services_database_stamp(now:datetime|None=None) -> str:
        return (now or datetime.now(timezone.utc)).strftime("%Y%m%d%H%M%S")


    # 이 식별자의 DB 상태 - 못 찾으면 None, 한도(스로틀) 같은 다른 오류는 Database_Error
    @staticmethod
    def services_database_instance_status(rds, identifier:str) -> str|None:
        try:
            instances=rds.describe_db_instances(DBInstanceIdentifier=identifier)["DBInstances"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "DBInstanceNotFound":
                return None
            raise Database_Service.services_database_aws_error(e) from None
        except BotoCoreError as e:
            raise Database_Service.services_database_aws_error(e) from None
        return instances[0]["DBInstanceStatus"] if instances else None


    # 모호하게 실패한 호출 뒤에 DB 를 한 번 확인한다 - (확인했는지, 상태 또는 없으면 None). 확인 자체가 실패해도 올리지 않는다
    @staticmethod
    def services_database_probe(rds, identifier:str) -> tuple[bool, str|None]:
        try:
            return True, Database_Service.services_database_instance_status(rds, identifier)
        except Exception:
            return False, None


    # 기록의 이름이 마법사 이름 규칙(dw-db-<번호>)이 아니면 건드리지 않는다 - 남의 DB·그룹을 잘못 지우지 않게
    @staticmethod
    def services_database_check_owned(record:Database_Record, names:Database_Names) -> None:
        if record.identifier != names.identifier or (record.subnet_group_name and record.subnet_group_name != names.subnet_group):
            raise Database_Error("이 DB는 마법사가 만든 이름 규칙이 아니라 건드리지 않아요")


    # 스냅샷 식별자 중 가장 최근 것 - 이름 끝의 UTC 시각 글자로 비교하고, 같으면 최종 스냅샷을 앞세운다
    @staticmethod
    def services_database_newest_snapshot(ids:list[str], names:Database_Names) -> str|None:
        def key(i:str):
            final=i.startswith(names.final_snapshot_prefix)
            return (i[len(names.final_snapshot_prefix if final else names.stop_snapshot_prefix):], final)
        return max(ids, key=key) if ids else None


    # 수동 스냅샷 중 접두어로 시작하는 식별자 목록 (Marker 로 끝까지 읽는다)
    @staticmethod
    def services_database_list_snapshots(rds, prefixes:tuple[str, ...]) -> list[str]:
        found=[]
        marker=None
        try:
            while True:
                kwargs={"SnapshotType": "manual"}
                if marker:
                    kwargs["Marker"]=marker
                page=rds.describe_db_snapshots(**kwargs)
                found+=[x["DBSnapshotIdentifier"] for x in page["DBSnapshots"] if x["DBSnapshotIdentifier"].startswith(prefixes)]
                marker=page.get("Marker")
                if not marker:
                    return found
        except (ClientError, BotoCoreError) as e:
            raise Database_Service.services_database_aws_error(e) from None


    # 스냅샷이 available 이 될 때까지 기다린다 - 실패·시간 초과면 Database_Error (이때 DB 는 아직 그대로다). 연결 오류 한두 번은 견딘다 (DB_POLL_BOTO_TOLERANCE 번 연달아면 멈춘다)
    @staticmethod
    def services_database_wait_snapshot(session:boto3.Session, snapshot_id:str, on_progress:Callable[[str], None],
                                        timeout_seconds:int=DB_SNAPSHOT_TIMEOUT_SECONDS) -> None:
        rds=session.client("rds")
        deadline=time.monotonic() + timeout_seconds
        last_status=None
        boto_errors=0

        while True:
            try:
                snaps=rds.describe_db_snapshots(DBSnapshotIdentifier=snapshot_id)["DBSnapshots"]
                boto_errors=0
            except ClientError as e:
                boto_errors=0
                if e.response["Error"]["Code"] not in THROTTLE_CODES | {"DBSnapshotNotFound"}:
                    raise Database_Service.services_database_aws_error(e) from None
                snaps=[]
            except BotoCoreError as e:
                boto_errors+=1
                if boto_errors >= DB_POLL_BOTO_TOLERANCE:
                    raise Database_Service.services_database_aws_error(e) from None
                snaps=[]

            if snaps:
                status=snaps[0]["Status"]
                if status != last_status:
                    on_progress(f"스냅샷 상태: {status}")
                    last_status=status
                if status == "available":
                    return
                if status in {"failed", "deleting"} or status.startswith("incompatible"):
                    raise Database_Error(f"스냅샷 만들기가 실패했어요({status}). DB는 그대로 두었어요. AWS 콘솔의 RDS 이벤트를 확인해 주세요")

            if time.monotonic() >= deadline:
                raise Database_Error(f"스냅샷 만들기가 {timeout_seconds // 60}분을 넘었어요. DB는 그대로 두었어요. AWS 콘솔의 RDS 에서 상태를 확인해 주세요")
            time.sleep(settings.deploy_poll_seconds)


    # DB 가 완전히 사라질 때까지 기다린다 (DBInstanceNotFound 가 나오면 끝). 연결 오류 한두 번은 견딘다 (DB_POLL_BOTO_TOLERANCE 번 연달아면 멈춘다)
    @staticmethod
    def services_database_wait_gone(session:boto3.Session, identifier:str, on_progress:Callable[[str], None],
                                    timeout_seconds:int=DB_DELETE_TIMEOUT_SECONDS) -> None:
        rds=session.client("rds")
        deadline=time.monotonic() + timeout_seconds
        last_status=None
        boto_errors=0

        while True:
            try:
                instances=rds.describe_db_instances(DBInstanceIdentifier=identifier)["DBInstances"]
                boto_errors=0
            except ClientError as e:
                boto_errors=0
                code=e.response["Error"]["Code"]
                if code == "DBInstanceNotFound":
                    return
                if code not in THROTTLE_CODES:
                    raise Database_Service.services_database_aws_error(e) from None
                instances=[]
            except BotoCoreError as e:
                boto_errors+=1
                if boto_errors >= DB_POLL_BOTO_TOLERANCE:
                    raise Database_Service.services_database_aws_error(e) from None
                instances=[]

            if instances and instances[0]["DBInstanceStatus"] != last_status:
                last_status=instances[0]["DBInstanceStatus"]
                on_progress(f"DB 상태: {last_status}")
            if time.monotonic() >= deadline:
                raise Database_Error(f"DB 삭제가 {timeout_seconds // 60}분을 넘었어요. AWS 콘솔의 RDS 에서 상태를 확인해 주세요")
            time.sleep(settings.deploy_poll_seconds)


    # 자원 하나 지우기 - 이미 없으면(gone) 지운 것으로 보고, 의존성·만드는 중이라 못 지우면 몇 번 다시 시도한다. 정리 스크립트와 멈춤·삭제가 같이 쓴다
    # 반환: (이번에 지웠는지, 오류) - 오류가 None 이면 끝난 것. 오류는 AWS 오류 코드 (botocore 오류는 BOTO_ERROR_PREFIX 로 시작하는 글)
    @staticmethod
    def services_database_delete_retrying(call:Callable[[], None], gone:set[str]=CLEANUP_GONE_CODES) -> tuple[bool, str|None]:
        code=""
        for attempt in range(DB_CLEANUP_RETRIES):
            try:
                call()
                return True, None
            except ClientError as e:
                code=e.response["Error"]["Code"]
                if code in gone:
                    return False, None
                if code not in CLEANUP_RETRY_CODES:
                    return False, code
            except BotoCoreError as e:
                return False, f"{BOTO_ERROR_PREFIX} {mask_text(str(e))[:160]}"
            if attempt < DB_CLEANUP_RETRIES - 1:
                time.sleep(DB_CLEANUP_RETRY_SECONDS)
        return False, code


    # 비용이 없는 부속 자원 하나 지우기 - 의존성 때문에 못 지우면 몇 번 다시 시도하고, 끝내 못 지워도 실패로 만들지 않는다 (True=이번에 지움)
    @staticmethod
    def services_database_delete_quietly(call:Callable[[], None], label:str, on_progress:Callable[[str], None]) -> bool:
        deleted, error=Database_Service.services_database_delete_retrying(call)
        if error is None:
            return deleted
        if error in CLEANUP_RETRY_CODES:
            on_progress(f"경고: {label}을(를) 아직 쓰는 곳이 있어 지우지 못했어요. 비용은 들지 않으니 나중에 정리해도 돼요")
        elif error.startswith(BOTO_ERROR_PREFIX):
            on_progress(f"경고: {label}을(를) 지우지 못했어요. 비용은 들지 않으니 나중에 정리해도 돼요")
        else:
            on_progress(f"경고: {label}을(를) 지우지 못했어요 ({error}). 비용은 들지 않으니 나중에 정리해도 돼요")
        return False


    # 보안그룹 이름 - 없는 그룹이면 None, 그 밖의 오류는 그대로 올린다. 태그가 붙은 보안그룹이 우리 DB 보안그룹(이름이 OWN_SG_NAME_RE, 곧 dw-db-sg-<번호>)인지 가리는 데 쓴다
    @staticmethod
    def services_database_security_group_name(session:boto3.Session, group_id:str) -> str|None:
        try:
            groups=session.client("ec2").describe_security_groups(GroupIds=[group_id])["SecurityGroups"]
        except ClientError as e:
            if e.response["Error"]["Code"] in CLEANUP_GONE_CODES:
                return None
            raise
        return groups[0]["GroupName"] if groups else None


    # DB 보안그룹·서브넷 그룹 지우기(DB 가 사라진 뒤) - 보안그룹 id 를 모르면 이름으로 찾는다. 이번에 지운 이름을 돌려준다
    @staticmethod
    def services_database_remove_groups(session:boto3.Session, names:Database_Names, security_group_id:str|None,
                                        on_progress:Callable[[str], None]) -> list[str]:
        removed=[]
        rds=session.client("rds")
        ec2=session.client("ec2")
        if not security_group_id:
            try:
                found=ec2.describe_security_groups(Filters=[{"Name": "group-name", "Values": [names.sg_name]},
                                                            {"Name": f"tag:{settings.managed_tag_key}", "Values": [settings.managed_tag_value]}])["SecurityGroups"]
                security_group_id=found[0]["GroupId"] if found else None
            except (ClientError, BotoCoreError):
                on_progress("경고: 보안그룹을 찾지 못했어요. 비용은 들지 않으니 나중에 정리해도 돼요")
        if security_group_id and Database_Service.services_database_delete_quietly(
                lambda: ec2.delete_security_group(GroupId=security_group_id), "DB 보안그룹", on_progress):
            removed.append(names.sg_name)
        if Database_Service.services_database_delete_quietly(
                lambda: rds.delete_db_subnet_group(DBSubnetGroupName=names.subnet_group), "DB 서브넷 그룹", on_progress):
            removed.append(names.subnet_group)
        return removed


    # 이 스냅샷의 상태 - 없으면 None
    @staticmethod
    def services_database_snapshot_status(rds, snapshot_id:str) -> str|None:
        try:
            snaps=rds.describe_db_snapshots(DBSnapshotIdentifier=snapshot_id)["DBSnapshots"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "DBSnapshotNotFound":
                return None
            raise Database_Service.services_database_aws_error(e) from None
        except BotoCoreError as e:
            raise Database_Service.services_database_aws_error(e) from None
        return snaps[0]["Status"] if snaps else None


    # 멈춤 - 새 스냅샷이 available 이 된 뒤에만 DB 를 지운다. 스냅샷이 실패하면 DB 는 그대로 두고 Database_Error. 스냅샷 id 를 돌려준다
    # snapshot_id 를 주면 그 이름으로 만든다 (부른 쪽이 먼저 기록해 두면, 끊긴 멈춤을 같은 이름으로 이어서 끝낼 수 있다). 없으면 지금 시각으로 짓는다
    # 이어서 하기: DB 가 이미 지워졌거나(없음) 지우는 중이고 그 스냅샷이 available 이면 새로 만들지 않고 마무리만 한다
    # 스냅샷이 available 이 된 뒤 DB 삭제 요청이 받아들여졌으면 이후 실패한 Database_Error 에 snapshot_id·delete_requested=True 를 달아 올린다
    @staticmethod
    def services_database_stop(session:boto3.Session, record:Database_Record, on_progress:Callable[[str], None],
                               now:datetime|None=None, snapshot_id:str|None=None) -> str:
        names=Database_Service.services_database_names(record.d_id)
        Database_Service.services_database_check_owned(record, names)
        tags=[{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]
        snapshot_id=snapshot_id or f"{names.stop_snapshot_prefix}{Database_Service.services_database_stamp(now)}"
        rds=session.client("rds")

        status=Database_Service.services_database_instance_status(rds, record.identifier)
        if status is None or status == "deleting":
            if Database_Service.services_database_snapshot_status(rds, snapshot_id) != "available":
                raise Database_Error("멈출 DB가 이미 없어요. AWS 콘솔의 RDS 에서 확인해 주세요")
            on_progress("이전에 멈추던 DB예요. 스냅샷이 준비돼 있어 마무리합니다")
            try:
                if status == "deleting":
                    Database_Service.services_database_wait_gone(session, record.identifier, on_progress)
            except Database_Error as e:
                e.snapshot_id, e.delete_requested=snapshot_id, True
                raise
            Database_Service.services_database_remove_groups(session, names, record.security_group_id, on_progress)
            return snapshot_id

        on_progress("멈추기 전에 DB 스냅샷을 만듭니다")
        try:
            rds.create_db_snapshot(DBSnapshotIdentifier=snapshot_id, DBInstanceIdentifier=record.identifier, Tags=tags)
        except ClientError as e:
            code=e.response["Error"]["Code"]
            if code == "DBInstanceNotFound":
                raise Database_Error("멈출 DB가 이미 없어요. AWS 콘솔의 RDS 에서 확인해 주세요") from None
            if code != "DBSnapshotAlreadyExists":
                raise Database_Service.services_database_aws_error(e) from None
        except BotoCoreError as e:
            raise Database_Service.services_database_aws_error(e) from None

        Database_Service.services_database_wait_snapshot(session, snapshot_id, on_progress)

        on_progress("스냅샷이 준비됐어요. DB 를 지웁니다")
        try:
            rds.delete_db_instance(DBInstanceIdentifier=record.identifier, SkipFinalSnapshot=True, DeleteAutomatedBackups=True)
        except (ClientError, BotoCoreError) as e:
            error=Database_Service.services_database_aws_error(e)
            # 깨끗한 거절(4xx)이 아니면(연결·시간 초과·자격 증명 오류, 서버 쪽 5xx) 삭제가 갔는지 모른다 - 추측하지 않고 DB 를 한 번 확인한다
            # 사라졌거나 지우는 중이면 삭제 요청으로, 살아 있거나 확인을 못 했으면 snapshotting 으로 남겨 이어서 끝내게 한다 (snapshotted 로 두면 살아 있는 DB 를 아무도 못 본다)
            if isinstance(e, BotoCoreError) or e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) >= 500:
                known, now_status=Database_Service.services_database_probe(rds, record.identifier)
                if known and now_status in (None, "deleting"):
                    error.snapshot_id, error.delete_requested=snapshot_id, True
                else:
                    error.snapshot_id, error.resumable=snapshot_id, True
            raise error from None
        try:
            Database_Service.services_database_wait_gone(session, record.identifier, on_progress)
        except Database_Error as e:
            e.snapshot_id, e.delete_requested=snapshot_id, True
            raise

        Database_Service.services_database_remove_groups(session, names, record.security_group_id, on_progress)
        return snapshot_id


    # 복원 - 같은 식별자·스냅샷으로 DB 를 다시 만든다. 보안그룹·서브넷 그룹은 멈출 때 지웠으니 다시 만든다 (비밀은 그대로 둔다)
    # 보안그룹 id 가 새로 바뀔 수 있으니 호출한 쪽이 돌려받은 handles 로 허용 규칙을 다시 건다. url 형식이고 주소가 바뀌었으면 비밀의 접속 주소를 다시 쓴다
    @staticmethod
    def services_database_restore(session:boto3.Session, record:Database_Record, names:Database_Names, on_progress:Callable[[str], None],
                                  url_style_need:Database_Need|None=None) -> tuple[Database_Handles, Database_Endpoint]:
        Database_Service.services_database_check_owned(record, names)
        if not record.snapshot_id:
            raise Database_Error("복원할 스냅샷 기록이 없어요. AWS 콘솔의 RDS 스냅샷에서 확인해 주세요")
        if not record.secret_arn:
            raise Database_Error("DB 비밀 기록이 없어 복원할 수 없어요")
        tags=[{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}]
        try:
            vpc_id, subnet_ids=Database_Service.services_database_default_network(session)
            rds=session.client("rds")
            ec2=session.client("ec2")
            Database_Service.services_database_ensure_subnet_group(rds, names, subnet_ids, tags, on_progress)
            security_group_id=Database_Service.services_database_ensure_security_group(ec2, names, vpc_id, tags, on_progress)

            on_progress("스냅샷에서 DB 를 복원합니다")
            try:
                rds.restore_db_instance_from_db_snapshot(
                    DBInstanceIdentifier=record.identifier, DBSnapshotIdentifier=record.snapshot_id, DBInstanceClass=DB_INSTANCE_CLASS,
                    VpcSecurityGroupIds=[security_group_id], DBSubnetGroupName=names.subnet_group, PubliclyAccessible=False, CopyTagsToSnapshot=True, Tags=tags)
            except (ClientError, BotoCoreError) as e:
                if isinstance(e, ClientError) and e.response["Error"]["Code"] == "DBInstanceAlreadyExists":
                    on_progress("이전에 복원하던 DB 를 이어서 씁니다")
                else:
                    error=Database_Service.services_database_aws_error(e)
                    # 모호한 실패(연결·시간 초과, 5xx)는 복원이 갔는지 모른다 - DB 를 한 번 확인해 없으면 요청이 안 간 것, 있거나 확인을 못 했으면 간 것으로 본다
                    if isinstance(e, BotoCoreError) or e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) >= 500:
                        known, now_status=Database_Service.services_database_probe(rds, record.identifier)
                        error.restore_requested=not known or now_status is not None
                    raise error from None
        except Database_Error:
            raise
        except (ClientError, BotoCoreError) as e:
            raise Database_Service.services_database_aws_error(e) from None

        handles=Database_Handles(security_group_id=security_group_id, subnet_group_name=names.subnet_group,
                                 secret_arn=record.secret_arn, identifier=record.identifier)
        # 복원 요청이 받아들여진 뒤의 실패 - DB 가 이미 만들어지는 중이라 부른 쪽이 복원 중(restoring)으로 남겨 이어서 하게 한다
        try:
            endpoint=Database_Service.services_database_wait_available(session, record.identifier, on_progress)
            if url_style_need is not None and endpoint.host != record.endpoint:
                Database_Service.services_database_publish_url(session, record.secret_arn, url_style_need, endpoint, on_progress=on_progress,
                                                                  secret_label=names.secret_name)
        except Database_Error as e:
            e.restore_requested=True
            raise
        return handles, endpoint


    # 멈춤 스냅샷 정리 - 이 배포의 멈춤 접두어로 시작하고 keep 이 아닌 것만 지운다 (최종 스냅샷·사용자가 만든 것은 접두어가 달라 건드리지 않는다). 지운 수를 돌려준다
    @staticmethod
    def services_database_prune_stop_snapshots(session:boto3.Session, names:Database_Names, keep_snapshot_id:str,
                                               on_progress:Callable[[str], None]) -> int:
        rds=session.client("rds")
        try:
            found=Database_Service.services_database_list_snapshots(rds, (names.stop_snapshot_prefix,))
        except Database_Error:
            on_progress("경고: 이전 멈춤 스냅샷 목록을 읽지 못해 정리를 건너뜁니다")
            return 0
        count=0
        for snapshot_id in found:
            if snapshot_id == keep_snapshot_id:
                continue
            try:
                rds.delete_db_snapshot(DBSnapshotIdentifier=snapshot_id)
                count+=1
            except (ClientError, BotoCoreError):
                on_progress(f"경고: 이전 스냅샷 {snapshot_id}을(를) 지우지 못했어요. 나중에 정리해도 돼요")
        if count:
            on_progress(f"이전 멈춤 스냅샷 {count}개를 정리했습니다")
        return count


    # 삭제 - 정책 snapshot(최종 스냅샷을 남김)·keep(DB·스냅샷·비밀 그대로)·drop(모두 지움). 이미 멈춘(snapshotted) 기록은 DB 가 없으니 스냅샷에만 정책을 적용한다
    # 비밀은 drop 에서만 지운다 (복원한 DB 는 원래 비밀번호를 그대로 쓰므로 스냅샷을 남기면 비밀도 남긴다)
    @staticmethod
    def services_database_delete(session:boto3.Session, record:Database_Record, names:Database_Names, policy:str,
                                 on_progress:Callable[[str], None], now:datetime|None=None) -> dict:
        if policy not in ("snapshot", "keep", "drop"):
            raise Database_Error("DB 삭제 방식이 올바르지 않아요 (snapshot·keep·drop 중 하나)")
        Database_Service.services_database_check_owned(record, names)
        rds=session.client("rds")
        deleted=[]
        kept=[]
        own_prefixes=(names.stop_snapshot_prefix, names.final_snapshot_prefix)

        status=Database_Service.services_database_instance_status(rds, names.identifier)
        exists=status is not None

        if policy == "keep":
            on_progress("DB·스냅샷·비밀을 그대로 둡니다")
            try:
                own_ids=Database_Service.services_database_list_snapshots(rds, own_prefixes)
            except Database_Error:
                own_ids=[]
                on_progress("경고: 남아 있는 스냅샷 목록을 읽지 못했어요. 아무것도 지우지 않았으니 AWS 콘솔의 RDS 에서 확인해 주세요")
            if exists:
                kept+=[names.identifier, names.sg_name, names.subnet_group]
            snapshot_id=Database_Service.services_database_newest_snapshot(own_ids, names) or record.snapshot_id
            return {"policy": policy, "deleted": deleted, "kept": kept + own_ids + [names.secret_name], "snapshot_id": snapshot_id}

        # DB 삭제 요청이 받아들여졌거나 이미 지워지는 중(또는 사라진 available 기록)이다 - 이 뒤의 실패는 DB 가 살아 있다는 뜻이 아니라 부른 쪽이 기록을 되돌리면 안 된다
        requested=status == "deleting" or (not exists and record.state in ("available", "deleting"))
        own_ids=[]
        if policy == "snapshot":
            try:
                own_ids=Database_Service.services_database_list_snapshots(rds, own_prefixes)
            except Database_Error as e:
                e.delete_requested=e.delete_requested or requested
                raise
        final_id=None
        try:
            # 이미 지우는 중(deleting)이면 다시 지우라고 하지 않고 끝나기만 기다린다 - 이전 시도의 최종 스냅샷은 목록에 이미 있다
            if exists and status != "deleting":
                if policy == "snapshot":
                    final_id=f"{names.final_snapshot_prefix}{Database_Service.services_database_stamp(now)}"
                    on_progress("최종 스냅샷을 남기고 DB 를 지웁니다")
                    rds.delete_db_instance(DBInstanceIdentifier=names.identifier, SkipFinalSnapshot=False,
                                           FinalDBSnapshotIdentifier=final_id, DeleteAutomatedBackups=True)
                else:
                    on_progress("DB 를 지웁니다 (스냅샷 없이)")
                    rds.delete_db_instance(DBInstanceIdentifier=names.identifier, SkipFinalSnapshot=True, DeleteAutomatedBackups=True)
                requested=True
        except (ClientError, BotoCoreError) as e:
            error=Database_Service.services_database_aws_error(e)
            # 깨끗한 거절(4xx)이 아니면 삭제가 갔는지 모른다 - DB 를 한 번 확인해 사라졌거나 지우는 중이면 요청이 간 것으로 본다 (확인을 못 했거나 살아 있으면 가지 않은 것으로 본다)
            if isinstance(e, BotoCoreError) or e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) >= 500:
                known, now_status=Database_Service.services_database_probe(rds, names.identifier)
                if known and now_status in (None, "deleting"):
                    error.delete_requested=True
                    error.snapshot_id=final_id
            raise error from None

        try:
            if exists:
                Database_Service.services_database_wait_gone(session, names.identifier, on_progress)
                deleted.append(names.identifier)

            deleted+=Database_Service.services_database_remove_groups(session, names, record.security_group_id, on_progress)

            if policy == "snapshot":
                if final_id:
                    own_ids.append(final_id)
                snapshot_id=final_id or Database_Service.services_database_newest_snapshot(own_ids, names) or record.snapshot_id
                return {"policy": policy, "deleted": deleted, "kept": own_ids + [names.secret_name], "snapshot_id": snapshot_id}

            # drop - 멈춤·최종 스냅샷을 모두 지우고 비밀도 지운다
            all_ids=Database_Service.services_database_list_snapshots(rds, (names.stop_snapshot_prefix, names.final_snapshot_prefix))
            for old_id in all_ids:
                try:
                    rds.delete_db_snapshot(DBSnapshotIdentifier=old_id)
                    deleted.append(old_id)
                except (ClientError, BotoCoreError):
                    kept.append(old_id)
                    on_progress(f"경고: 스냅샷 {old_id}을(를) 지우지 못했어요. AWS 콘솔에서 지워 주세요")
            try:
                session.client("secretsmanager").delete_secret(SecretId=names.secret_name, ForceDeleteWithoutRecovery=True)
                deleted.append(names.secret_name)
            except ClientError as e:
                if e.response["Error"]["Code"] != "ResourceNotFoundException":
                    kept.append(names.secret_name)
                    on_progress(f"경고: 비밀 {names.secret_name}을(를) 지우지 못했어요. AWS 콘솔에서 지워 주세요")
            except BotoCoreError:
                kept.append(names.secret_name)
                on_progress(f"경고: 비밀 {names.secret_name}을(를) 지우지 못했어요. AWS 콘솔에서 지워 주세요")
            return {"policy": policy, "deleted": deleted, "kept": kept, "snapshot_id": None}
        except Database_Error as e:
            if requested:
                e.delete_requested=True
                e.snapshot_id=e.snapshot_id or final_id
            raise


    # ---------- 배포 단위 오케스트레이션 - DB 줄을 읽고, 동기 AWS 함수를 스레드로 돌리고, 상태를 커밋한다 ----------

    # 멈춤 - available 인 DB(또는 끊긴 멈춤을 이어갈 snapshotting)만 (allow_failed 면 만들다 실패한 기록도 인스턴스가 available 일 때). 스냅샷 이름을 AWS 를 부르기 전에 기록해 두고(snapshotting), 스냅샷 -> DB 삭제가 끝나면 snapshotted. 스냅샷 id (할 일이 없으면 None)
    # 이름을 먼저 기록하므로 서버가 꺼져도 snapshotting 으로 남아 같은 이름으로 이어서 끝낼 수 있다 (여기서 Exception 을 넓게 잡지 않는다)
    # Database_Error: 처음 하는 멈춤이 DB 삭제 요청 전에 실패하면 DB 가 살아 있으니 available (이번 스냅샷 이름은 기록에서 뺀다 - 남은 스냅샷은 다음 정리가 맡는다),
    # 이어서 하던 멈춤(snapshotting + 기록된 이름)의 실패는 이름을 지우지 않고 snapshotting 그대로 둔다,
    # 삭제 요청이 받아들여진 뒤면 DB 는 곧 사라지고 스냅샷은 안전하니 snapshotted 로 스냅샷 id 와 함께 남긴다. 어느 쪽이든 다시 올린다
    @staticmethod
    async def services_database_stop_for_deploy(db:AsyncSession, session:boto3.Session, deploy, buffer_add:Callable[..., None]|None=None,
                                                allow_failed:bool=False) -> str | None:
        d_id=deploy.d_id
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
        if row is None:
            return None
        names=Database_Service.services_database_names(d_id)
        was_failed=row.state == 'failed'
        if was_failed:
            # 만들다 실패한 기록(failed)도 인스턴스가 살아 있고 쓸 수 있으면(available) 멈춘다 - 명시적으로 허락했을 때만, AWS 에서 인스턴스를 확인한 뒤에
            if not allow_failed or await Database_Service.services_database_live_instance(session, deploy) != 'available':
                return None
        elif row.state not in DB_STOPPABLE_STATES:
            return None
        on_progress=buffer_add or (lambda message, level='info': None)

        # 끊긴 멈춤은 기록해 둔 이름으로 잇는다. 이름이 없으면 새로 짓는다
        resumed=row.state == 'snapshotting' and bool(row.snapshot_id)
        if resumed:
            snapshot_id=row.snapshot_id
        else:
            snapshot_id=f"{names.stop_snapshot_prefix}{Database_Service.services_database_stamp()}"
            await Database_Crud.crud_database_update(db, d_id, {"state": 'snapshotting', "snapshot_id": snapshot_id})
            await db.commit()
        record=Database_Record.model_validate(row).model_copy(update={"state": 'snapshotting', "snapshot_id": snapshot_id, "identifier": names.identifier})

        try:
            await asyncio.to_thread(Database_Service.services_database_stop, session, record, on_progress, None, snapshot_id)
        except Database_Error as e:
            await db.rollback()
            if e.delete_requested:
                await Database_Crud.crud_database_update(db, d_id, {"state": 'snapshotted', "snapshot_id": e.snapshot_id or snapshot_id})
            elif not resumed and not e.resumable:
                await Database_Crud.crud_database_update(db, d_id, {"state": 'failed' if was_failed else 'available', "snapshot_id": None})
            # 이어서 하던 멈춤, 또는 DB 가 사라졌다고 확인하지 못한 모호한 실패는 기록을 그대로 둔다 - DB 가 이미 지워지는 중일 수 있어 snapshotting(이름 포함)으로 남겨야 다시 이어갈 수 있다
            await db.commit()
            raise
        await Database_Crud.crud_database_update(db, d_id, {"state": 'snapshotted', "snapshot_id": snapshot_id})
        await db.commit()
        return snapshot_id


    # 다시 켜기 - snapshotted(또는 복원하다 끊긴 restoring)인 DB 를 스냅샷에서 복원해 available 로. (새 접속 정보, 새 이름표, 복원에 쓴 스냅샷 id)
    # 처음 복원이 요청이 받아들여지기 전에 실패하면 snapshotted 로, 받아들여진 뒤에 실패하거나 이미 restoring 으로 들어왔으면(앞선 시도의 DB 가 살아 있을 수 있다) restoring 으로 남겨 다시 켜기가 이어서 기다리게 한다 (스냅샷은 어느 쪽이든 그대로)
    # 이전 스냅샷 정리는 여기서 하지 않는다 (서비스가 running 이 된 뒤 prune_after_running)
    @staticmethod
    async def services_database_restore_for_deploy(db:AsyncSession, session:boto3.Session, deploy,
                                                   buffer_add:Callable[..., None]) -> tuple[Database_Handles, Database_Endpoint, str]:
        d_id=deploy.d_id
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
        if row is None or row.state not in DB_RESTORABLE_STATES:
            raise Database_Error("복원할 멈춘 DB가 없어요")
        record=Database_Record.model_validate(row)
        need=Database_Need.model_validate_json(row.need_json) if row.need_json else None
        url_style_need=need if need is not None and need.env_style == 'url' else None
        names=Database_Service.services_database_names(d_id)
        restored_id=row.snapshot_id
        entered_restoring=row.state == 'restoring'

        await Database_Crud.crud_database_update(db, d_id, {"state": 'restoring'})
        await db.commit()
        requested=False
        try:
            handles, endpoint=await asyncio.to_thread(Database_Service.services_database_restore, session, record, names, buffer_add, url_style_need)
            requested=True
            if DB_NETWORK_STRATEGY == 'custom_sg':
                await asyncio.to_thread(Database_Service.services_database_allow_from, session, handles.security_group_id,
                                        handles.security_group_id, endpoint.port)
        except Database_Error as e:
            await db.rollback()
            await Database_Crud.crud_database_update(db, d_id, {"state": 'restoring' if entered_restoring or requested or e.restore_requested else 'snapshotted'})
            await db.commit()
            raise
        await Database_Crud.crud_database_update(db, d_id, {"state": 'available', "security_group_id": handles.security_group_id,
                                                                   "subnet_group_name": handles.subnet_group_name, "endpoint": endpoint.host,
                                                                   "port": endpoint.port})
        await db.commit()
        return handles, endpoint, restored_id


    # 만들거나 복원하다 끊긴 DB(creating·restoring)의 실제 상태 - 살아 있는 인스턴스의 상태 글, 없으면 None. 읽기만 한다 (작업 종료가 요금 새는 곳을 알린다)
    @staticmethod
    async def services_database_live_instance(session:boto3.Session, deploy) -> str | None:
        names=Database_Service.services_database_names(deploy.d_id)
        return await asyncio.to_thread(Database_Service.services_database_instance_status, session.client("rds"), names.identifier)


    # 다시 켠 뒤 이전 멈춤 스냅샷 정리 - 서비스가 running 이 된 뒤에만 부른다. 복원에 쓴 스냅샷 id 가 비면 아무것도 하지 않는다 (빈 id 로 정리하면 멈춤 스냅샷이 전부 지워진다)
    # 지운 수를 돌려준다. 정리가 실패해도 경고만 남기고 올리지 않는다
    @staticmethod
    async def services_database_prune_after_running(db:AsyncSession, session:boto3.Session, deploy, restored_snapshot_id:str|None,
                                                    buffer_add:Callable[..., None]) -> int:
        if not restored_snapshot_id:
            buffer_add("복원에 쓴 스냅샷을 알 수 없어 이전 스냅샷 정리를 건너뜁니다", 'warn')
            return 0
        d_id=deploy.d_id
        try:
            row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
            if row is None or row.state != 'available':
                buffer_add("DB가 아직 쓸 수 있는 상태가 아니라 이전 스냅샷 정리를 건너뜁니다", 'warn')
                return 0
            names=Database_Service.services_database_names(d_id)
            return await asyncio.to_thread(Database_Service.services_database_prune_stop_snapshots, session, names, restored_snapshot_id, buffer_add)
        except Exception as e:
            buffer_add(f"이전 스냅샷 정리를 건너뜁니다 :{mask_text(str(e))[:200]}", 'warn')
            return 0


    # 삭제 - 정책은 인자, 없으면 기록의 값, 없으면 snapshot. 잘못된 값은 ValueError. DB 줄이 없거나 만든 적 없으면(detected) 아무것도 하지 않고 None
    # 실패하면 다시 올린다 - 다시 부르면 이어서 지운다. AWS 가 DB 삭제를 받아들이기 전의 실패는 상태를 처음대로 되돌리고, 받아들인 뒤의 실패는 deleting 으로 남긴다 (DB 는 곧 사라진다)
    # keep 은 DB·스냅샷·비밀을 그대로 두고 정책만 기록한다
    @staticmethod
    async def services_database_delete_for_deploy(db:AsyncSession, session:boto3.Session, deploy, policy:str|None=None,
                                                  buffer_add:Callable[..., None]|None=None) -> dict | None:
        d_id=deploy.d_id
        row=await Database_Crud.crud_database_get_by_d_id(db, d_id)
        chosen=policy or (row.delete_policy if row else None) or 'snapshot'
        if chosen not in DB_DELETE_POLICIES:
            raise ValueError("DB 삭제 방식이 올바르지 않아요 (snapshot·keep·drop 중 하나)")
        if row is None or row.state == 'deleted':
            return None
        if row.state == 'detected':
            await Database_Crud.crud_database_update(db, d_id, {"state": 'deleted', "delete_policy": chosen})
            await db.commit()
            return None

        previous=row.state
        record=Database_Record.model_validate(row)
        names=Database_Service.services_database_names(d_id)
        on_progress=buffer_add or (lambda message, level='info': None)

        await Database_Crud.crud_database_update(db, d_id, {"delete_policy": chosen, **({} if chosen == 'keep' else {"state": 'deleting'})})
        await db.commit()
        try:
            result=await asyncio.to_thread(Database_Service.services_database_delete, session, record, names, chosen, on_progress)
        except Exception as e:
            await db.rollback()
            if getattr(e, "delete_requested", False):
                # AWS 가 DB 삭제를 받아들였다 - 예전 상태(available 등)로 되돌리면 곧 사라질 DB 를 살아 있다고 남긴다. deleting 으로 두고 다시 지우면 이어서 끝낸다
                data={"state": 'deleting'}
                if getattr(e, "snapshot_id", None):
                    data["snapshot_id"]=e.snapshot_id
                await Database_Crud.crud_database_update(db, d_id, data)
            else:
                await Database_Crud.crud_database_update(db, d_id, {"state": previous})
            await db.commit()
            raise
        if chosen != 'keep':
            await Database_Crud.crud_database_update(db, d_id, {"state": 'deleted', "snapshot_id": result["snapshot_id"]})
            await db.commit()
        return result
