import pytest

import features.builds.services as builds_module
from features.builds.services import Build_Service
from features.databases.services import Database_Service

# RDS PostgreSQL 15 이상은 SSL 접속만 받는다 - 인증서까지 확인해 접속하게 한다 (소유자 2026-12-08)
# 환경변수 값이 실제 라이브러리(node-pg, postgres.js, psycopg, psycopg2, asyncpg)에서 통하는지는 로컬 컨테이너로 확인했다 (docs/worklog/2026-12-08.md)

SECRETS={"DATABASE_URL": "arn:s:url::"}


# DB 를 연결하면 인증서를 확인하는 접속 설정이 같이 들어간다
def test_merge_environment_adds_ssl_check_when_db_injected():
    merged, dropped=Database_Service.services_database_merge_environment({}, {}, SECRETS)

    path=merged["PGSSLROOTCERT"]
    assert merged == {"PGSSLMODE": "verify-full", "PGSSL": "verify-full",
                      "PGSSLROOTCERT": path, "NODE_EXTRA_CA_CERTS": path}
    assert dropped == []


# 사용자가 같은 이름에 넣은 값은 사용자 것이 이긴다 (DB 접속 값과 달리 이것은 기본값이다)
def test_merge_environment_keeps_user_ssl_values():
    merged, dropped=Database_Service.services_database_merge_environment({"PGSSLMODE": "require"}, {}, SECRETS)

    assert merged["PGSSLMODE"] == "require"
    assert merged["PGSSL"] == "verify-full"
    assert dropped == []


# 인증서는 항상 있는 최상위 폴더에 둔다 - ADD --chmod=644 는 새로 만드는 폴더도 644 로 만들어 root 아닌 앱이 못 읽는다
def test_database_ca_instruction_puts_cert_where_env_points():
    instruction=Database_Service.services_database_ca_instruction()
    merged, _=Database_Service.services_database_merge_environment({}, {}, SECRETS)

    keyword, flag, url, path=instruction.split()
    assert (keyword, flag) == ("ADD", "--chmod=644")
    assert url == "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem"
    assert path == merged["PGSSLROOTCERT"] == merged["NODE_EXTRA_CA_CERTS"]
    assert path.count("/") == 1


# 덧붙일 줄이 있으면 복사본으로 빌드한다 - 원래 Dockerfile(레포의 것일 수 있다)은 그대로 둔다
@pytest.mark.parametrize("original", ["FROM node:22\nUSER node\n", "FROM node:22\nUSER node"])
def test_build_image_appends_instruction_to_a_copy(tmp_path, monkeypatch, original):
    calls=[]
    monkeypatch.setattr(builds_module, "proc_run", lambda args, **kw: calls.append(args))
    (tmp_path / "Dockerfile").write_text(original, encoding="utf-8", newline="\n")

    Build_Service.services_build_image(tmp_path, "img:1", "official", extra_instruction="ADD x /y")

    args=calls[0]
    assert args[args.index("-f") + 1] == "Dockerfile.dw"
    assert args[args.index("--platform") + 1] == "linux/amd64"
    assert args[-1] == "."
    assert (tmp_path / "Dockerfile.dw").read_text(encoding="utf-8") == "FROM node:22\nUSER node\nADD x /y\n"
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8") == original


# 덧붙일 것이 없으면 지금처럼 Dockerfile 그대로 빌드한다
def test_build_image_without_instruction_uses_dockerfile_as_is(tmp_path, monkeypatch):
    calls=[]
    monkeypatch.setattr(builds_module, "proc_run", lambda args, **kw: calls.append(args))

    Build_Service.services_build_image(tmp_path, "img:1", "official")

    assert "-f" not in calls[0]
    assert not (tmp_path / "Dockerfile.dw").exists()
