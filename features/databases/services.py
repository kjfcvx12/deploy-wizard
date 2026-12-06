import re

from features.databases.scheme import Database_Need, Database_Unsupported, Database_Names
from features.envvars.scheme import Env_Found


DB_USERNAME='appuser'
DB_NAME='appdb'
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
