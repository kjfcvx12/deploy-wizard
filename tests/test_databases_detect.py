from features.databases.scheme import Database_Need, Database_Unsupported, Database_Names
from features.databases.services import Database_Service, DB_USERNAME, DB_NAME
from features.envvars.scheme import Env_Found


# 코드에서 찾은 변수 한 건
def found(name:str, kind:str='unknown') -> Env_Found:
    return Env_Found(name=name, required=True, has_default=False, kind=kind, source='code', source_hint=None)


def test_detect_postgres_url():
    need=Database_Service.services_database_detect([found("DATABASE_URL", 'database'), found("PORT", 'config')], ["psycopg2-binary"])

    assert isinstance(need, Database_Need)
    assert need.engine == 'postgres' and need.env_style == 'url'
    assert need.env_names == ["DATABASE_URL"] and need.parts is None


def test_detect_url_prefers_database_url_name():
    need=Database_Service.services_database_detect([found("PG_CONN_URI", 'database'), found("DATABASE_URL", 'database')], ["pg"])

    assert need.env_names == ["DATABASE_URL"]


def test_detect_url_other_name_with_dsn():
    need=Database_Service.services_database_detect([found("APP_DB_DSN", 'database')], ["asyncpg"])

    assert need.env_style == 'url' and need.env_names == ["APP_DB_DSN"]


def test_detect_postgres_parts():
    names=["DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"]
    kinds={"DB_PASSWORD": 'secret', "DB_HOST": 'database', "DB_PORT": 'config'}
    need=Database_Service.services_database_detect([found(n, kinds.get(n, 'unknown')) for n in names], ["asyncpg"])

    assert isinstance(need, Database_Need)
    assert need.env_style == 'parts'
    assert need.parts == {"host": "DB_HOST", "port": "DB_PORT", "user": "DB_USER", "name": "DB_NAME", "password": "DB_PASSWORD"}
    assert set(need.env_names) == set(names)


def test_detect_parts_postgres_prefix_without_port():
    need=Database_Service.services_database_detect(
        [found("POSTGRES_HOST", 'database'), found("POSTGRES_USER", 'database'), found("POSTGRES_PASSWORD", 'database'), found("POSTGRES_DB", 'database')],
        ["postgres"])

    assert need.env_style == 'parts' and "port" not in need.parts
    assert need.parts["name"] == "POSTGRES_DB" and need.parts["password"] == "POSTGRES_PASSWORD"


def test_detect_parts_without_name_is_unsupported():
    result=Database_Service.services_database_detect(
        [found("DB_HOST", 'database'), found("DB_USER", 'database'), found("DB_PASSWORD", 'secret')], ["psycopg"])

    assert isinstance(result, Database_Unsupported)
    assert "DB 이름" in result.reason and "DB 사용자" not in result.reason


def test_detect_parts_without_user_is_unsupported():
    result=Database_Service.services_database_detect(
        [found("DB_HOST", 'database'), found("DB_NAME", 'database'), found("DB_PASSWORD", 'secret')], ["psycopg"])

    assert isinstance(result, Database_Unsupported)
    assert "DB 사용자" in result.reason


def test_detect_hints_are_case_insensitive():
    need=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], ["Psycopg2"])

    assert isinstance(need, Database_Need)


def test_detect_mongo_sanitize_alone_is_not_mongo():
    result=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], ["mongo-sanitize", "pg"])

    assert isinstance(result, Database_Need)


def test_detect_parts_needs_password_variable():
    result=Database_Service.services_database_detect([found("DB_HOST", 'database'), found("DB_USER", 'database')], ["psycopg"])

    assert isinstance(result, Database_Unsupported)


def test_detect_mysql_unsupported():
    result=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], ["pymysql"])

    assert isinstance(result, Database_Unsupported)
    assert "MySQL" in result.reason and "PostgreSQL" in result.reason


def test_detect_mongo_unsupported():
    result=Database_Service.services_database_detect([found("MONGO_URL", 'database')], ["mongoose"])

    assert isinstance(result, Database_Unsupported)


def test_detect_mixed_hints_unsupported():
    result=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], ["psycopg2", "pymongo"])

    assert isinstance(result, Database_Unsupported)


def test_detect_sqlalchemy_alone_is_unknown_engine():
    result=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], ["sqlalchemy"])

    assert isinstance(result, Database_Unsupported)
    assert "알 수 없" in result.reason


def test_detect_database_vars_without_hints_unsupported():
    result=Database_Service.services_database_detect([found("DATABASE_URL", 'database')], [])

    assert isinstance(result, Database_Unsupported)


def test_detect_no_database_none():
    assert Database_Service.services_database_detect([found("PORT", 'config'), found("API_KEY", 'external_api')], ["psycopg2"]) is None
    assert Database_Service.services_database_detect([], ["pg"]) is None
    assert Database_Service.services_database_detect([found("REDIS_URL", 'cache'), found("SECRET_KEY", 'secret')], ["pg"]) is None


def test_detect_lone_password_without_database_signal_is_none():
    assert Database_Service.services_database_detect([found("PASSWORD", 'secret'), found("HOST", 'config')], ["pg"]) is None


def test_inject_url_style_has_no_plain_password():
    need=Database_Need(engine='postgres', env_style='url', env_names=["DATABASE_URL"])

    environment, secrets=Database_Service.services_database_inject(need, "arn:aws:secretsmanager:ap-northeast-2:1:secret:x", "h.rds.amazonaws.com", 5432)

    assert environment == {}
    assert secrets == {"DATABASE_URL": "arn:aws:secretsmanager:ap-northeast-2:1:secret:x:url::"}


def test_inject_parts_style_splits_plain_and_secret():
    need=Database_Need(engine='postgres', env_style='parts', env_names=["DB_HOST", "DB_PASSWORD"],
                       parts={"host": "DB_HOST", "password": "DB_PASSWORD", "name": "DB_NAME", "user": "DB_USER", "port": "DB_PORT"})

    environment, secrets=Database_Service.services_database_inject(need, "arn:x", "h.rds.amazonaws.com", 5432)

    assert environment == {"DB_HOST": "h.rds.amazonaws.com", "DB_PORT": "5432", "DB_USER": DB_USERNAME, "DB_NAME": DB_NAME}
    assert secrets == {"DB_PASSWORD": "arn:x:password::"}
    assert not any("password" in v.lower() or "://" in v for v in environment.values())


def test_inject_parts_without_port_skips_port():
    need=Database_Need(engine='postgres', env_style='parts', env_names=["PGHOST", "PGUSER", "PGDATABASE", "PGPASSWORD"],
                       parts={"host": "PGHOST", "user": "PGUSER", "name": "PGDATABASE", "password": "PGPASSWORD"})

    environment, secrets=Database_Service.services_database_inject(need, "arn:x", "h", 5432, db_name="other", username="u2")

    assert environment == {"PGHOST": "h", "PGUSER": "u2", "PGDATABASE": "other"}
    assert secrets == {"PGPASSWORD": "arn:x:password::"}


def test_names_are_stable():
    names=Database_Service.services_database_names(7)

    assert names == Database_Names(identifier="dw-db-7", sg_name="dw-db-sg-7", subnet_group="dw-db-sng-7",
                                   secret_name="deploy-wizard/db-7", stop_snapshot_prefix="dw-stop-7-", final_snapshot_prefix="dw-final-7-")
    assert Database_Service.services_database_names(7) == names
