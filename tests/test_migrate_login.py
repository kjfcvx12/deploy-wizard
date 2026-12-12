import importlib.util
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import Session

# 모델을 import 해야 Base.metadata 가 암호화 열·u_id 열을 안다
from features.accounts import models as account_models
from features.auth import models as auth_models
from features.databases import models as database_models
from features.gallery import models as gallery_models
from features.deploys import models as deploy_models
from features.envvars import models as envvar_models
from features.health import models as health_models
from features.incidents import models as incident_models
from features.notifications import models as notification_models

from features.accounts.models import Aws_Account, Github_Installation
from features.notifications.models import Push_Device
from shared.database import Base
from shared.secrets import encrypt_secret, blind_index
from shared.settings import settings
from shared.migrate import (migrate_backup, migrate_bootstrap, migrate_encrypted_columns, migrate_plaintext_count,
                            migrate_encrypt_plaintext, migrate_rotate, migrate_assign_owner, migrate_check_startup,
                            migrate_scrub, migrate_connection_owner_mismatch)

# 로그인 이전 시험 - 실제 data/wizard.db 는 절대 열지 않는다. tmp_path 에 옛 모양의 DB 를 만들어 쓴다

ROOT=Path(__file__).resolve().parent.parent
OLD_ROLE_ARN="arn:aws:iam::123456789012:role/old-migrate-role"
OLD_ACCOUNT_ID="123456789012"
OLD_LOGIN="old-migrate-login-name"
OLD_TOKEN="ExponentPushToken[old-migrate-device]"


# 옛 모양의 DB - u_id 없는 deploys·connections·accounts, 평문 role_arn·계정 ID·로그인 이름·기기 토큰, notification_settings id=1
def make_old_db(path:Path) -> Path:
    conn=sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE deploys (d_id INTEGER PRIMARY KEY, repo_url VARCHAR(255) NOT NULL, status VARCHAR(20) NOT NULL,
                              aws_account_id INTEGER, github_installation_id INTEGER);
        CREATE TABLE aws_accounts (a_id INTEGER PRIMARY KEY, label VARCHAR(100) NOT NULL, role_arn TEXT, aws_account_id TEXT,
                                   external_id_encrypted TEXT NOT NULL, region VARCHAR(30), status VARCHAR(20) NOT NULL,
                                   last_verified_at TIMESTAMP, last_error TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                                   updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE github_installations (g_id INTEGER PRIMARY KEY, installation_id INTEGER NOT NULL UNIQUE, account_login TEXT NOT NULL,
                                           account_type VARCHAR(20), repository_selection VARCHAR(20), status VARCHAR(20) NOT NULL,
                                           suspended_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                                           updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE connections (c_id INTEGER PRIMARY KEY, label VARCHAR(100) NOT NULL, aws_account_id INTEGER, github_installation_id INTEGER,
                                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE notifications (n_id INTEGER PRIMARY KEY, u_id INTEGER, d_id INTEGER, i_id INTEGER, kind VARCHAR(30) NOT NULL,
                                    channel VARCHAR(10) NOT NULL, title VARCHAR(200) NOT NULL, body TEXT NOT NULL, status VARCHAR(10) NOT NULL,
                                    error TEXT, read_at TIMESTAMP, sent_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE push_devices (p_d_id INTEGER PRIMARY KEY, u_id INTEGER, expo_token VARCHAR(255) NOT NULL UNIQUE, platform VARCHAR(10) NOT NULL,
                                   created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE notification_settings (id INTEGER PRIMARY KEY, notify_email BOOLEAN NOT NULL, notify_push BOOLEAN NOT NULL,
                                            kinds TEXT NOT NULL, kinds_version INTEGER);
    """)
    conn.execute("INSERT INTO deploys (repo_url, status, aws_account_id, github_installation_id) VALUES ('https://github.com/o/r', 'running', 1, 1)")
    conn.execute("INSERT INTO aws_accounts (label, role_arn, aws_account_id, external_id_encrypted, status) VALUES ('old', ?, ?, ?, 'verified')",
                 (OLD_ROLE_ARN, OLD_ACCOUNT_ID, encrypt_secret("external-id-value")))
    conn.execute("INSERT INTO github_installations (installation_id, account_login, status) VALUES (777, ?, 'active')", (OLD_LOGIN,))
    conn.execute("INSERT INTO connections (label, aws_account_id, github_installation_id) VALUES ('block', 1, 1)")
    conn.execute("INSERT INTO notifications (kind, channel, title, body, status) VALUES ('deploy_failed', 'inapp', 't', 'b', 'sent')")
    conn.execute("INSERT INTO push_devices (expo_token, platform, created_at) VALUES (?, 'android', '2026-01-01 00:00:00')", (OLD_TOKEN,))
    conn.execute("INSERT INTO notification_settings (id, notify_email, notify_push, kinds) VALUES (1, 1, 1, '[]')")
    conn.commit()
    conn.close()
    return path


def sync_engine(path:Path):
    return create_engine(f"sqlite:///{path.as_posix()}")


# 사용자 한 명을 만든다 (ORM - 개인 정보는 암호화되어 저장된다)
def add_user(engine, email:str, sub:str) -> int:
    with Session(engine) as session:
        user=auth_models.User(google_sub=sub, google_sub_bidx=blind_index("google_sub", sub), email=email, email_bidx=blind_index("email", email))
        session.add(user)
        session.commit()
        return user.u_id


# scripts/*.py 를 모듈로 불러온다 (scripts 는 패키지가 아니다)
def load_script(name:str):
    spec=importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migrate_backup_is_openable(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")

    backup=migrate_backup(db_path, tmp_path / "backups", now=datetime(2026, 11, 17, 9, 30, 5))

    assert backup.name == "wizard-20261117-093005.db" and backup.is_file()
    copy=sqlite3.connect(backup)
    original=sqlite3.connect(db_path)
    try:
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for table in ("deploys", "aws_accounts", "github_installations", "connections", "notifications", "push_devices", "notification_settings"):
            assert copy.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == original.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    finally:
        copy.close()
        original.close()

    # 같은 초에 또 만들어도 덮어쓰지 않는다
    again=migrate_backup(db_path, tmp_path / "backups", now=datetime(2026, 11, 17, 9, 30, 5))
    assert again != backup and again.is_file()

    with pytest.raises(FileNotFoundError):
        migrate_backup(tmp_path / "none.db", tmp_path / "backups")
    assert not (tmp_path / "none.db").exists()


def test_migrate_encrypted_columns_lists_models():
    columns=set(migrate_encrypted_columns())

    assert {("aws_accounts", "role_arn"), ("aws_accounts", "aws_account_id"), ("github_installations", "account_login"),
            ("push_devices", "expo_token"), ("users", "email"), ("users", "google_sub")} <= columns
    assert ("aws_accounts", "external_id_encrypted") not in columns


def test_migrate_full_flow_on_old_db(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        added=migrate_bootstrap(conn)
        assert "deploys.u_id" in added and "connections.u_id" in added and "push_devices.expo_token_bidx" in added

        counts=migrate_plaintext_count(conn)
        assert counts["aws_accounts.role_arn"] == 1 and counts["aws_accounts.aws_account_id"] == 1
        assert counts["github_installations.account_login"] == 1 and counts["push_devices.expo_token"] == 1
        assert sum(counts.values()) == 4

        # 보기만 - 아무것도 바꾸지 않는다
        planned=migrate_encrypt_plaintext(conn, dry_run=True)
        assert planned["aws_accounts.role_arn"] == 1 and planned["push_devices.expo_token_bidx"] == 1
        assert sum(migrate_plaintext_count(conn).values()) == 4
        assert conn.execute(text("SELECT expo_token_bidx FROM push_devices")).scalar() is None

        done=migrate_encrypt_plaintext(conn, dry_run=False)
        assert done["aws_accounts.role_arn"] == 1 and done["github_installations.account_login"] == 1
        assert done["push_devices.expo_token"] == 1 and done["push_devices.expo_token_bidx"] == 1
        assert sum(migrate_plaintext_count(conn).values()) == 0

    engine.dispose()
    migrate_scrub(db_path)

    # ORM 으로 원래 값이 읽힌다
    engine=sync_engine(db_path)
    with Session(engine) as session:
        account=session.get(Aws_Account, 1)
        assert account.role_arn == OLD_ROLE_ARN and account.aws_account_id == OLD_ACCOUNT_ID
        assert session.get(Github_Installation, 1).account_login == OLD_LOGIN
        device=session.get(Push_Device, 1)
        assert device.expo_token == OLD_TOKEN and device.expo_token_bidx == blind_index("expo_token", OLD_TOKEN)

    # 두 번째 encrypt 는 아무것도 하지 않는다 (이중 암호화 없음)
    with engine.begin() as conn:
        before=conn.execute(text("SELECT role_arn FROM aws_accounts")).scalar()
        again=migrate_encrypt_plaintext(conn, dry_run=False)
        assert sum(n for key, n in again.items() if not key.endswith(".skipped")) == 0
        assert conn.execute(text("SELECT role_arn FROM aws_accounts")).scalar() == before
    engine.dispose()

    # 파일 바이트에 원래 값이 없다
    raw=db_path.read_bytes()
    for plain in (OLD_ROLE_ARN, OLD_LOGIN, OLD_TOKEN):
        assert plain.encode("utf-8") not in raw


def test_migrate_push_devices_dedupe_and_unreadable(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)
    owner_token="ExponentPushToken[shared-device]"

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        conn.execute(text("INSERT INTO users (u_id, google_sub, google_sub_bidx, email, email_bidx, status) VALUES (7, :s, 'b1', :e, 'b2', 'active')"),
                     {"s": encrypt_secret("sub"), "e": encrypt_secret("e@x")})
        # 옛 줄(평문, 주인 없음)과 새로 등록한 줄(암호문, 주인 있음)이 같은 토큰
        conn.execute(text("INSERT INTO push_devices (expo_token, platform, created_at) VALUES (:t, 'android', '2026-01-02 00:00:00')"), {"t": owner_token})
        conn.execute(text("INSERT INTO push_devices (u_id, expo_token, expo_token_bidx, platform, created_at) VALUES (7, :t, :b, 'android', '2025-12-01 00:00:00')"),
                     {"t": encrypt_secret(owner_token), "b": blind_index("expo_token", owner_token)})
        # 키가 달라 못 읽는 줄 - 지우지도 고치지도 않는다
        conn.execute(text("INSERT INTO push_devices (expo_token, platform) VALUES (:t, 'android')"),
                     {"t": Fernet(Fernet.generate_key()).encrypt(b"other-key-token").decode()})

        result=migrate_encrypt_plaintext(conn, dry_run=False)
        assert result["push_devices.duplicates"] == 1
        assert result["push_devices.skipped"] == 1

        rows=conn.execute(text("SELECT p_d_id, u_id, expo_token_bidx FROM push_devices ORDER BY p_d_id")).all()
        assert len(rows) == 3
        kept=[row for row in rows if row.expo_token_bidx == blind_index("expo_token", owner_token)]
        assert len(kept) == 1 and kept[0].u_id == 7
        assert any(row.expo_token_bidx is None for row in rows)
    engine.dispose()


def test_migrate_assign_owner_only_nulls(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)
    owner=add_user(engine, "owner@example.com", "sub-a")
    other=add_user(engine, "other@example.com", "sub-b")

    with engine.begin() as conn:
        # 미리 B 가 주인인 행
        conn.execute(text("INSERT INTO deploys (repo_url, status, u_id) VALUES ('https://github.com/o/b', 'running', :u)"), {"u": other})
        conn.execute(text("INSERT INTO notifications (u_id, kind, channel, title, body, status) VALUES (:u, 'deploy_failed', 'inapp', 't', 'b', 'sent')"), {"u": other})

        planned=migrate_assign_owner(conn, owner, dry_run=True)
        assert planned["deploys"] == 1
        assert conn.execute(text("SELECT COUNT(*) FROM deploys WHERE u_id IS NULL")).scalar() == 1

        done=migrate_assign_owner(conn, owner, dry_run=False)
        for table in ("deploys", "aws_accounts", "github_installations", "connections", "notifications", "push_devices", "notification_settings"):
            assert done[table] == 1, table
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table} WHERE u_id IS NULL")).scalar() == 0, table
        assert "users" not in done and "refresh_tokens" not in done and "api_tokens" not in done
        assert conn.execute(text("SELECT u_id FROM notification_settings WHERE id=1")).scalar() == owner

        # B 의 것은 그대로
        assert conn.execute(text("SELECT COUNT(*) FROM deploys WHERE u_id=:u"), {"u": other}).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM notifications WHERE u_id=:u"), {"u": other}).scalar() == 1

        # 다시 불러도 바꿀 것이 없다
        assert sum(n for key, n in migrate_assign_owner(conn, owner, dry_run=False).items() if not key.endswith(".skipped")) == 0
        assert migrate_connection_owner_mismatch(conn) == {"aws_accounts": 0, "github_installations": 0}

        # 블록이 남의 계정을 가리키면 보고만 한다
        conn.execute(text("UPDATE aws_accounts SET u_id=:u"), {"u": other})
        assert migrate_connection_owner_mismatch(conn)["aws_accounts"] == 1

        with pytest.raises(ValueError):
            migrate_assign_owner(conn, 999, dry_run=True)
    engine.dispose()


# DB 기록(deploy_databases)의 주인도 다른 표처럼 주인 없는 줄만 넘긴다 - 이미 주인이 있는 줄은 그대로
def test_migrate_assign_owner_moves_deploy_databases(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    conn=sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE deploy_databases (d_db_id INTEGER PRIMARY KEY, d_id INTEGER NOT NULL UNIQUE, u_id INTEGER, identifier VARCHAR(63) NOT NULL,
                                       state VARCHAR(20) NOT NULL);
        INSERT INTO deploy_databases (d_id, u_id, identifier, state) VALUES (1, NULL, 'dw-db-1', 'snapshotted');
    """)
    conn.commit()
    conn.close()
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)
    owner=add_user(engine, "owner@example.com", "sub-a")
    other=add_user(engine, "other@example.com", "sub-b")

    with engine.begin() as conn:
        conn.execute(text("INSERT INTO deploy_databases (d_id, u_id, identifier, state) VALUES (2, :u, 'dw-db-2', 'snapshotted')"), {"u": other})

        assert migrate_assign_owner(conn, owner, dry_run=True)["deploy_databases"] == 1
        assert migrate_assign_owner(conn, owner, dry_run=False)["deploy_databases"] == 1

        assert conn.execute(text("SELECT u_id FROM deploy_databases WHERE d_id=1")).scalar() == owner
        assert conn.execute(text("SELECT u_id FROM deploy_databases WHERE d_id=2")).scalar() == other
    engine.dispose()


def test_migrate_assign_owner_keeps_existing_setting(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)
    owner=add_user(engine, "owner@example.com", "sub-a")

    with engine.begin() as conn:
        # 로그인 뒤 이미 자기 설정 줄이 생겼으면 id=1 줄은 그대로 두고 건너뛴다 (u_id 는 유일)
        conn.execute(text("INSERT INTO notification_settings (id, u_id, notify_email, notify_push, kinds) VALUES (2, :u, 1, 1, '[]')"), {"u": owner})
        done=migrate_assign_owner(conn, owner, dry_run=False)
        assert done["notification_settings"] == 0 and done["notification_settings.skipped"] == 1
        assert conn.execute(text("SELECT u_id FROM notification_settings WHERE id=1")).scalar() is None
    engine.dispose()


def test_migrate_rotate_keys(tmp_path, monkeypatch):
    key_a=Fernet.generate_key().decode()
    key_b=Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "secret_key", key_a)
    monkeypatch.setattr(settings, "secret_keys_old", None)

    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)
    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)

    monkeypatch.setattr(settings, "secret_key", key_b)
    monkeypatch.setattr(settings, "secret_keys_old", key_a)
    with engine.begin() as conn:
        planned=migrate_rotate(conn, dry_run=True)
        assert planned["aws_accounts.role_arn"] == 1 and planned["aws_accounts.external_id_encrypted"] == 1
        done=migrate_rotate(conn, dry_run=False)
        assert done["aws_accounts.role_arn"] == 1 and done["github_installations.account_login"] == 1 and done["push_devices.expo_token"] == 1

    # 옛 키 없이도 읽힌다 (external_id 도 새 키로)
    monkeypatch.setattr(settings, "secret_keys_old", None)
    with Session(engine) as session:
        account=session.get(Aws_Account, 1)
        assert account.role_arn == OLD_ROLE_ARN
        from shared.secrets import decrypt_secret
        assert decrypt_secret(account.external_id_encrypted) == "external-id-value"
        assert session.get(Github_Installation, 1).account_login == OLD_LOGIN
    engine.dispose()


def test_startup_refuses_plaintext(tmp_path):
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        with pytest.raises(RuntimeError) as error:
            migrate_check_startup(conn)
        assert "암호화 전 값이 4건" in str(error.value) and "migrate_login.py backup" in str(error.value)
        assert OLD_ROLE_ARN not in str(error.value)

        migrate_encrypt_plaintext(conn, dry_run=False)
        assert migrate_check_startup(conn) is None
    engine.dispose()

    # 새 DB (표 없음 / 빈 표) 는 통과
    fresh=sync_engine(tmp_path / "fresh.db")
    with fresh.begin() as conn:
        assert migrate_check_startup(conn) is None
        Base.metadata.create_all(conn)
        assert migrate_check_startup(conn) is None
    fresh.dispose()


@pytest.mark.asyncio
async def test_startup_check_through_async_engine(tmp_path):
    engine=create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        # main.py lifespan 과 같은 방식
        async with engine.connect() as conn:
            await conn.run_sync(migrate_check_startup)
    finally:
        await engine.dispose()


def test_migrate_script_requires_yes(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]
    original=db_path.read_bytes()

    # 보기만 - 바뀌지 않고 백업도 만들지 않는다
    assert script.main(["encrypt"] + args) == 0
    assert db_path.read_bytes() == original and not backups.exists()
    assert script.main(["status"] + args) == 0
    assert db_path.read_bytes() == original

    # --yes 면 백업부터 만들고 암호화한다
    assert script.main(["encrypt", "--yes"] + args) == 0
    assert len(list(backups.glob("wizard-*.db"))) == 1
    assert OLD_ROLE_ARN.encode() not in db_path.read_bytes()

    # 두 번째 encrypt --yes 는 할 일이 없다 (백업도 더 만들지 않는다)
    assert script.main(["encrypt", "--yes"] + args) == 0
    assert len(list(backups.glob("wizard-*.db"))) == 1

    # 주인 지정 - 없는 이메일이면 먼저 로그인하라고 한다
    assert script.main(["assign-owner", "--email", "nobody@example.com", "--yes"] + args) == 1
    engine=sync_engine(db_path)
    owner=add_user(engine, "Owner@Example.com", "sub-a")
    engine.dispose()

    encrypted=db_path.read_bytes()
    assert script.main(["assign-owner", "--email", "owner@example.com"] + args) == 0
    assert db_path.read_bytes() == encrypted

    assert script.main(["assign-owner", "--email", "owner@example.com", "--yes"] + args) == 0
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT u_id FROM deploys").fetchone()[0] == owner
    finally:
        check.close()
    assert len(list(backups.glob("wizard-*.db"))) == 2

    # 출력에 값 원문·이메일이 없다
    out=capsys.readouterr().out
    for secret in (OLD_ROLE_ARN, OLD_LOGIN, OLD_TOKEN, "owner@example.com", "nobody@example.com", settings.secret_key):
        assert secret not in out


def test_migrate_script_error_hides_values(tmp_path, monkeypatch, capsys, caplog):
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    monkeypatch.setattr(script, "WRITE_TIMEOUT", 0.2)
    db_path=make_old_db(tmp_path / "wizard.db")

    # 열은 미리 더하고 기기 줄은 비워 둔다 - 첫 쓰기가 role_arn UPDATE(파라미터에 원래 ARN)가 되게
    engine=sync_engine(db_path)
    with engine.begin() as conn:
        migrate_bootstrap(conn)
        conn.execute(text("DELETE FROM push_devices"))
    engine.dispose()

    # 다른 프로그램이 쓰기 잠금을 쥐고 있다 → 진짜 OperationalError (database is locked)
    holder=sqlite3.connect(db_path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        code=script.main(["encrypt", "--yes", "--db", str(db_path), "--backup-dir", str(tmp_path / "backups")])
    finally:
        holder.execute("ROLLBACK")
        holder.close()

    captured=capsys.readouterr()
    output=captured.out + captured.err + caplog.text
    assert code == 1
    assert "OperationalError" in output and "다른 프로그램" in output
    for plain in (OLD_ROLE_ARN, OLD_ACCOUNT_ID, OLD_LOGIN, "[parameters", "[SQL"):
        assert plain not in output

    # 바뀐 것이 없다
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT role_arn FROM aws_accounts").fetchone()[0] == OLD_ROLE_ARN
    finally:
        check.close()


def test_migrate_engines_hide_parameters(tmp_path):
    script=load_script("migrate_login")
    db_path=make_old_db(tmp_path / "wizard.db")
    from shared.migrate import migrate_readonly_engine

    for engine in (script.writable_engine(db_path), migrate_readonly_engine(db_path)):
        assert engine.hide_parameters is True
        engine.dispose()


def test_migrate_script_refuses_while_server_runs(tmp_path, monkeypatch):
    script=load_script("migrate_login")
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]
    first=migrate_backup(db_path, backups)
    original=db_path.read_bytes()

    monkeypatch.setattr(script, "port_in_use", lambda port=8081: True)
    assert script.main(["restore", "--from", str(first), "--yes"] + args) == 1
    assert script.main(["encrypt", "--yes"] + args) == 1
    assert script.main(["rotate-keys", "--yes"] + args) == 1
    assert db_path.read_bytes() == original

    # 서버가 꺼져 있으면 되돌린다 - 지금 파일도 먼저 백업한다
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    assert script.main(["encrypt", "--yes"] + args) == 0
    assert OLD_ROLE_ARN.encode() not in db_path.read_bytes()
    count=len(list(backups.glob("wizard-*.db")))

    assert script.main(["restore", "--from", str(first)] + args) == 0
    assert OLD_ROLE_ARN.encode() not in db_path.read_bytes()

    assert script.main(["restore", "--from", str(first), "--yes"] + args) == 0
    assert len(list(backups.glob("wizard-*.db"))) == count + 1
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT role_arn FROM aws_accounts").fetchone()[0] == OLD_ROLE_ARN
    finally:
        check.close()


# 이전 전 DB 를 흉내 낸 비동기 엔진 - 연결 계정 하나(평문 role_arn, verified)
async def make_unmigrated_async(tmp_path):
    db_path=tmp_path / "unmigrated.db"
    engine=create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("INSERT INTO aws_accounts (label, role_arn, external_id_encrypted, status) VALUES ('linked', :r, :e, 'verified')"),
                           {"r": OLD_ROLE_ARN, "e": encrypt_secret("external-id-value")})
    return db_path, engine


@pytest.mark.asyncio
async def test_session_end_warns_on_unmigrated_accounts(tmp_path, monkeypatch, capsys):
    script=load_script("session_end")
    db_path, engine=await make_unmigrated_async(tmp_path)

    async def fake_bootstrap():
        return []

    # 개발 계정은 평소처럼 점검한다
    async def fake_build_session(db, a_id):
        return object()

    def fake_list_managed(session):
        from types import SimpleNamespace
        return [SimpleNamespace(kind="ecs_service", arn="arn:aws:ecs:dev-service", name="dev")]

    monkeypatch.setattr(script, "AsyncSessionLocal", async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False))
    monkeypatch.setattr(script, "bootstrap_schema", fake_bootstrap)
    monkeypatch.setattr(settings, "db_url", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    monkeypatch.setattr(script.Aws_Account_Service, "services_aws_account_build_session", staticmethod(fake_build_session))
    monkeypatch.setattr(script.Express_Service, "services_express_list_managed", staticmethod(fake_list_managed))

    try:
        code=await script.run(dry_run=True, keep_images=False)
    finally:
        await engine.dispose()

    out=capsys.readouterr().out
    assert code != 0
    assert "arn:aws:ecs:dev-service" in out
    # 계정 목록 읽기에서 죽지 않고 못 읽었다고 적는다
    assert "확인 못 함  연결한 AWS 계정 전체" in out
    assert "python scripts/migrate_login.py backup" in out and "encrypt --yes" in out
    assert OLD_ROLE_ARN not in out


def test_cleanup_warns_on_unmigrated_accounts(tmp_path, monkeypatch, capsys):
    script=load_script("cleanup")
    db_path=make_old_db(tmp_path / "wizard.db")

    monkeypatch.setattr(settings, "db_url", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    monkeypatch.setattr(script, "get_aws_session", lambda: object())
    monkeypatch.setattr(script.Express_Service, "services_express_list_managed", staticmethod(lambda session: []))
    monkeypatch.setattr("sys.argv", ["cleanup.py"])
    original=db_path.read_bytes()

    with pytest.raises(SystemExit) as exited:
        script.main()

    out=capsys.readouterr().out
    assert exited.value.code != 0
    assert "python scripts/migrate_login.py backup" in out and "encrypt --yes" in out
    assert OLD_ROLE_ARN not in out
    # 읽기만 한다
    assert db_path.read_bytes() == original


# 다른 키로 만든 암호문이 든 계정 줄 - 지금 키로는 못 읽는다 (키를 바꿨거나 옛 키를 잃은 DB 를 흉내 낸다)
def add_unreadable_account(db_path:Path) -> str:
    foreign=Fernet(Fernet.generate_key()).encrypt(b"other-key-arn").decode()
    conn=sqlite3.connect(db_path)
    try:
        conn.execute("INSERT INTO aws_accounts (label, role_arn, external_id_encrypted, status) VALUES ('lost', ?, ?, 'verified')",
                     (foreign, encrypt_secret("lost-external-id")))
        conn.commit()
    finally:
        conn.close()
    return foreign


# 평문 네 값이 그대로인지 - 옛 DB 를 sqlite3 로 직접 읽는다
def old_values_intact(db_path:Path) -> bool:
    conn=sqlite3.connect(db_path)
    try:
        return (conn.execute("SELECT role_arn, aws_account_id FROM aws_accounts WHERE a_id=1").fetchone() == (OLD_ROLE_ARN, OLD_ACCOUNT_ID)
                and conn.execute("SELECT account_login FROM github_installations").fetchone()[0] == OLD_LOGIN
                and conn.execute("SELECT expo_token FROM push_devices").fetchone()[0] == OLD_TOKEN)
    finally:
        conn.close()


def test_migrate_encrypt_scrub_failure_does_not_claim_rollback(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]

    def failing_scrub(path):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(script, "migrate_scrub", failing_scrub)
    code=script.main(["encrypt", "--yes"] + args)

    out=capsys.readouterr().out
    assert code == 1
    assert "암호화는 끝났지만 옛 값 지우기(VACUUM)에 실패했습니다" in out
    assert "되돌려" not in out
    assert "encrypt --yes" in out
    for plain in (OLD_ROLE_ARN, OLD_LOGIN, OLD_TOKEN):
        assert plain not in out

    # 암호화 결과는 이미 저장되어 있다 (옛 값만 파일 빈 공간에 남아 있을 수 있다)
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT role_arn FROM aws_accounts").fetchone()[0] != OLD_ROLE_ARN
    finally:
        check.close()

    # 같은 명령을 다시 실행하면 할 일이 없어도 지우기를 다시 한다 (백업은 더 만들지 않는다)
    calls=[]
    monkeypatch.setattr(script, "migrate_scrub", lambda path: calls.append(path))
    assert script.main(["encrypt", "--yes"] + args) == 0
    assert calls == [db_path]
    assert len(list(backups.glob("wizard-*.db"))) == 1
    assert "옛 값 지우기" in capsys.readouterr().out


def test_migrate_rotate_scrub_failure_has_its_own_hint(tmp_path, monkeypatch, capsys):
    key_a=Fernet.generate_key().decode()
    key_b=Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "secret_key", key_a)
    monkeypatch.setattr(settings, "secret_keys_old", None)
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)
    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)
    engine.dispose()
    monkeypatch.setattr(settings, "secret_key", key_b)
    monkeypatch.setattr(settings, "secret_keys_old", key_a)
    args=["--db", str(db_path), "--backup-dir", str(tmp_path / "backups")]

    def failing_scrub(path):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(script, "migrate_scrub", failing_scrub)
    code=script.main(["rotate-keys", "--yes"] + args)

    out=capsys.readouterr().out
    assert code == 1
    assert "키 회전은 끝났지만 옛 값 지우기(VACUUM)에 실패했습니다" in out
    assert "rotate-keys --yes" in out
    # 바꿀 것이 없으면 지우기만 다시 한다는 말은 rotate-keys 에는 맞지 않는다 (다시 실행하면 모두 새로 암호화하고 백업을 더 만든다)
    assert "바꿀 것이 없으면" not in out
    assert "백업" in out and "새로 암호화" in out


def test_migrate_failure_message_names_all_value_changes(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path=make_old_db(tmp_path / "wizard.db")

    def exploding_status(path):
        raise RuntimeError("status exploded")

    monkeypatch.setattr(script, "command_status", exploding_status)
    assert script.main(["status", "--db", str(db_path)]) == 1

    out=capsys.readouterr().out
    assert "암호화·키 회전·주인 지정" in out and "되돌려졌" in out


def test_migrate_encrypt_refuses_unreadable_values(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    foreign=add_unreadable_account(db_path)
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]
    original=db_path.read_bytes()

    code=script.main(["encrypt", "--yes"] + args)

    out=capsys.readouterr().out
    assert code == 1
    assert "SECRET_KEY" in out and "못 읽는" in out and "aws_accounts.role_arn" in out
    assert foreign not in out and OLD_ROLE_ARN not in out
    # 아무것도 쓰지 않았다 (백업도 만들지 않았다)
    assert db_path.read_bytes() == original and not backups.exists()

    # 보기만 하는 실행은 거절하지 않고 경고를 함께 보인다
    assert script.main(["encrypt"] + args) == 0
    assert "못 읽는" in capsys.readouterr().out
    assert db_path.read_bytes() == original


def test_migrate_status_prints_unreadable_count(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path=make_old_db(tmp_path / "wizard.db")
    foreign=add_unreadable_account(db_path)

    assert script.main(["status", "--db", str(db_path)]) == 0

    out=capsys.readouterr().out
    line=[row for row in out.splitlines() if row.strip().startswith("aws_accounts.role_arn") and "1건" in row]
    assert len(line) == 2
    assert "못 읽는" in out and foreign not in out


def test_startup_check_warns_on_unreadable_values(tmp_path, caplog):
    db_path=make_old_db(tmp_path / "wizard.db")
    foreign=add_unreadable_account(db_path)
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
        migrate_encrypt_plaintext(conn, dry_run=False)
        with caplog.at_level("WARNING", logger="shared.migrate"):
            assert migrate_check_startup(conn) is None
    engine.dispose()

    assert any("못 읽는" in record.getMessage() and "aws_accounts.role_arn" in record.getMessage() for record in caplog.records)
    assert foreign not in caplog.text and OLD_ROLE_ARN not in caplog.text


def test_migrate_encrypt_failure_midway_rolls_back_values(tmp_path, monkeypatch, capsys):
    import shared.migrate as migrate_module

    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]
    real_encrypt=migrate_module.encrypt_secret
    calls=[]

    def flaky_encrypt(value):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("encrypt exploded")
        return real_encrypt(value)

    monkeypatch.setattr(migrate_module, "encrypt_secret", flaky_encrypt)
    code=script.main(["encrypt", "--yes"] + args)

    captured=capsys.readouterr()
    output=captured.out + captured.err
    assert code == 1 and len(calls) >= 2
    # 첫 값도 도로 평문이다 (값 변경은 모두 되돌려졌다)
    assert old_values_intact(db_path)
    assert "되돌려졌" in output
    for plain in (OLD_ROLE_ARN, OLD_ACCOUNT_ID, OLD_LOGIN, OLD_TOKEN):
        assert plain not in output

    # 열·인덱스를 더하는 일은 이미 반영돼 있고, 같은 명령을 다시 실행하면 이어서 끝난다 (여러 번 해도 안전)
    check=sqlite3.connect(db_path)
    try:
        assert "u_id" in [row[1] for row in check.execute("PRAGMA table_info(deploys)")]
    finally:
        check.close()
    monkeypatch.setattr(migrate_module, "encrypt_secret", real_encrypt)
    assert script.main(["encrypt", "--yes"] + args) == 0
    assert OLD_ROLE_ARN.encode() not in db_path.read_bytes()


# 깨끗한 프로세스에서 진입점(스크립트·main)이 가져오는 모델만으로 잡힌 암호화 열 / 모든 features/*/models.py 를 가져온 뒤의 암호화 열
COLLECT_COLUMNS_CODE="""
import sys, json, importlib, importlib.util
from pathlib import Path

root=Path(sys.argv[1])
sys.path.insert(0, str(root))
mode=sys.argv[2]

if mode == "script":
    spec=importlib.util.spec_from_file_location("script_migrate_login", root / "scripts" / "migrate_login.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
elif mode == "main":
    import main

from shared.migrate import migrate_encrypted_columns

before=sorted(migrate_encrypted_columns())
for models in sorted((root / "features").glob("*/models.py")):
    importlib.import_module(f"features.{models.parent.name}.models")
after=sorted(migrate_encrypted_columns())
print(json.dumps({"before": before, "after": after}))
"""


# 하위 프로세스로 열 목록을 모은다 (이 프로세스는 이미 모델을 다 불러 놓았으니 깨끗한 상태가 필요하다)
def collect_encrypted_columns(mode:str) -> dict:
    import json
    import os
    import subprocess
    import sys

    result=subprocess.run([sys.executable, "-I", "-c", COLLECT_COLUMNS_CODE, str(ROOT), mode], capture_output=True, text=True,
                          encoding="utf-8", env=dict(os.environ), timeout=120)
    assert result.returncode == 0, result.stderr[-800:]
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("mode", ["script", "main"])
def test_migrate_entrypoints_import_every_models_module(mode):
    columns=collect_encrypted_columns(mode)

    # 모든 features/*/models.py 의 Encrypted_Text 열이 진입점이 가져온 모델만으로 이미 잡혀 있다 - 새 모델 모듈을 빠뜨리면 여기서 실패한다
    assert columns["before"] == columns["after"]
    assert ["users", "email"] in columns["after"] and ["aws_accounts", "role_arn"] in columns["after"] and ["push_devices", "expo_token"] in columns["after"]


def test_migrate_columns_check_detects_missing_import():
    # 대조군 - 아무 모델도 가져오지 않는 진입점이면 열이 모자라다 (위 검사가 실제로 빠진 모듈을 잡아낸다)
    columns=collect_encrypted_columns("bare")

    assert columns["before"] != columns["after"] and len(columns["after"]) > len(columns["before"])


# 서버 시작 - 암호화 전 값이 남은 옛 DB 는 표·열을 더하기 전에 거절한다 (거절한 DB 의 모양이 바뀌지 않는다)
@pytest.mark.asyncio
async def test_lifespan_refuses_old_db_before_changing_schema(tmp_path, monkeypatch):
    import main
    from shared.database import bootstrap_schema

    db_path=make_old_db(tmp_path / "wizard.db")
    engine=create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")

    # 표·열·인덱스 모양 전체
    def schema_of() -> list:
        conn=sqlite3.connect(db_path)
        try:
            return conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        finally:
            conn.close()

    before=schema_of()
    monkeypatch.setattr(main, "async_engine", engine)
    monkeypatch.setattr(main, "bootstrap_schema", lambda: bootstrap_schema(engine))
    monkeypatch.setattr(settings, "auth_enabled", False)

    try:
        with pytest.raises(RuntimeError) as error:
            async with main.lifespan(main.app):
                pass
    finally:
        await engine.dispose()

    assert "암호화 전 값이 4건" in str(error.value) and "migrate_login.py backup" in str(error.value)
    assert OLD_ROLE_ARN not in str(error.value)
    assert schema_of() == before


# --- 보안 관문 계획 Task 6 - 서버 AWS 계정 허락과 관문 점검 ---

# 이전을 끝낸 옛 DB (열·표 보정과 암호화까지) 와 인자
def make_migrated_db(tmp_path:Path, script, monkeypatch):
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]
    assert script.main(["encrypt", "--yes"] + args) == 0
    return db_path, backups, args


def server_aws_of(db_path:Path, u_id:int) -> int:
    check=sqlite3.connect(db_path)
    try:
        return check.execute("SELECT server_aws_allowed FROM users WHERE u_id=?", (u_id,)).fetchone()[0]
    finally:
        check.close()


def test_migrate_server_aws_set_function(tmp_path):
    from shared.migrate import migrate_server_aws_set
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        migrate_bootstrap(conn)
    user=add_user(engine, "owner@example.com", "sub-a")

    with engine.begin() as conn:
        # 보기만 - 바뀔 것이면 True, 쓰지 않는다
        assert migrate_server_aws_set(conn, user, True, dry_run=True) is True
        assert conn.execute(text("SELECT server_aws_allowed FROM users WHERE u_id=:u"), {"u": user}).scalar() == 0
        assert migrate_server_aws_set(conn, user, False, dry_run=True) is False

        assert migrate_server_aws_set(conn, user, True, dry_run=False) is True
        assert conn.execute(text("SELECT server_aws_allowed FROM users WHERE u_id=:u"), {"u": user}).scalar() == 1
        assert migrate_server_aws_set(conn, user, True, dry_run=False) is False
        assert migrate_server_aws_set(conn, user, False, dry_run=False) is True
        assert conn.execute(text("SELECT server_aws_allowed FROM users WHERE u_id=:u"), {"u": user}).scalar() == 0

        with pytest.raises(ValueError) as error:
            migrate_server_aws_set(conn, 999, True, dry_run=True)
        assert "999" in str(error.value)
    engine.dispose()


def test_migrate_server_aws_set_needs_column(tmp_path):
    from shared.migrate import migrate_server_aws_set
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    # 열을 더하기 전(users 표만 옛 모양)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (u_id INTEGER PRIMARY KEY, status VARCHAR(10))"))
        conn.execute(text("INSERT INTO users (u_id, status) VALUES (1, 'active')"))
        with pytest.raises(ValueError) as error:
            migrate_server_aws_set(conn, 1, True, dry_run=True)
    assert "encrypt --yes" in str(error.value)
    engine.dispose()


# 암호화는 끝났고 새 열(users.server_aws_allowed)만 없을 때 - "암호화 전"이 아니라 실제 원인을 말한다 (최종 수정 m4). 암호화 전이면 옛 문구 그대로
def test_migrate_new_column_missing_message(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    add_user(engine, "owner@example.com", "sub-a")
    engine.dispose()

    check=sqlite3.connect(db_path)
    try:
        check.execute("ALTER TABLE users DROP COLUMN server_aws_allowed")
        check.commit()
    finally:
        check.close()
    capsys.readouterr()

    for command in (["assign-owner"], ["server-aws", "--allow"]):
        assert script.main(command + ["--email", "owner@example.com", "--yes"] + args) == 1
        out=capsys.readouterr().out
        assert "users.server_aws_allowed" in out and "새 열" in out and "아직 없습니다" in out
        assert "아직 암호화" not in out and "owner@example.com" not in out

    # 암호화 전(평문이 남은 옛 DB)은 지금처럼 이전 안내
    old_path=make_old_db(tmp_path / "old.db")
    old_args=["--db", str(old_path), "--backup-dir", str(tmp_path / "old-backups")]
    assert script.main(["server-aws", "--allow", "--email", "owner@example.com"] + old_args) == 1
    assert "아직 암호화(이전) 전입니다" in capsys.readouterr().out


def test_migrate_assign_owner_grants_server_aws(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    owner=add_user(engine, "owner@example.com", "sub-a")
    engine.dispose()
    capsys.readouterr()

    # 보기만 - 계획만 보이고 아무것도 바뀌지 않는다 (백업도 없다)
    before=len(list(backups.glob("wizard-*.db")))
    assert script.main(["assign-owner", "--email", "owner@example.com"] + args) == 0
    plan=capsys.readouterr().out
    assert "서버 AWS 계정 사용 허락" in plan
    assert server_aws_of(db_path, owner) == 0
    assert len(list(backups.glob("wizard-*.db"))) == before

    # --yes - 주인 지정과 함께 허락, 백업 하나
    assert script.main(["assign-owner", "--email", "owner@example.com", "--yes"] + args) == 0
    out=capsys.readouterr().out
    assert "서버 AWS 계정 사용 허락" in out
    assert server_aws_of(db_path, owner) == 1
    assert len(list(backups.glob("wizard-*.db"))) == before + 1
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT u_id FROM deploys").fetchone()[0] == owner
    finally:
        check.close()

    # 이메일·값이 출력에 없다
    for secret in ("owner@example.com", OLD_ROLE_ARN, OLD_ACCOUNT_ID, OLD_LOGIN, OLD_TOKEN):
        assert secret not in plan + out

    # 다시 해도 바꿀 것이 없다 - 백업도 더 만들지 않는다
    assert script.main(["assign-owner", "--email", "owner@example.com", "--yes"] + args) == 0
    assert len(list(backups.glob("wizard-*.db"))) == before + 1
    assert server_aws_of(db_path, owner) == 1


# 주인 지정을 이미 한 뒤에도 assign-owner 를 다시 돌리면 허락만 더해진다 (P3 의 "이미 돌렸다면" 경로와 같은 결과)
def test_migrate_assign_owner_grants_when_rows_already_assigned(tmp_path, monkeypatch):
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    owner=add_user(engine, "owner@example.com", "sub-a")
    with engine.begin() as conn:
        migrate_assign_owner(conn, owner, dry_run=False)
    engine.dispose()

    before=len(list(backups.glob("wizard-*.db")))
    assert server_aws_of(db_path, owner) == 0
    assert script.main(["assign-owner", "--email", "owner@example.com", "--yes"] + args) == 0
    assert server_aws_of(db_path, owner) == 1
    assert len(list(backups.glob("wizard-*.db"))) == before + 1


# 주인 지정과 허락은 한 트랜잭션 - 허락이 실패하면 주인 지정도 되돌려진다
def test_migrate_assign_owner_grant_is_atomic(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    owner=add_user(engine, "owner@example.com", "sub-a")
    engine.dispose()

    real=script.migrate_server_aws_set
    def boom(conn, u_id, allowed, dry_run=True):
        if dry_run:
            return real(conn, u_id, allowed, dry_run)
        raise RuntimeError("허락 쓰기 실패")
    monkeypatch.setattr(script, "migrate_server_aws_set", boom)

    assert script.main(["assign-owner", "--email", "owner@example.com", "--yes"] + args) == 1
    check=sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT COUNT(*) FROM deploys WHERE u_id IS NULL").fetchone()[0] == 1
    finally:
        check.close()
    assert server_aws_of(db_path, owner) == 0
    assert "owner@example.com" not in capsys.readouterr().out


def test_migrate_server_aws_allow_deny(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    user=add_user(engine, "Someone@Example.com", "sub-s")
    engine.dispose()
    base=len(list(backups.glob("wizard-*.db")))
    capsys.readouterr()

    # --yes 없이는 바뀌지 않고 백업도 없다
    original=db_path.read_bytes()
    assert script.main(["server-aws", "--email", "someone@example.com", "--allow"] + args) == 0
    assert db_path.read_bytes() == original and len(list(backups.glob("wizard-*.db"))) == base

    # 허락 - 백업을 먼저 만든다
    assert script.main(["server-aws", "--email", "someone@example.com", "--allow", "--yes"] + args) == 0
    assert server_aws_of(db_path, user) == 1
    assert len(list(backups.glob("wizard-*.db"))) == base + 1

    # 같은 값이면 바꿀 것이 없다 (백업도 더 만들지 않는다)
    assert script.main(["server-aws", "--email", "someone@example.com", "--allow", "--yes"] + args) == 0
    assert len(list(backups.glob("wizard-*.db"))) == base + 1

    # 거두기
    assert script.main(["server-aws", "--email", "someone@example.com", "--deny", "--yes"] + args) == 0
    assert server_aws_of(db_path, user) == 0
    assert len(list(backups.glob("wizard-*.db"))) == base + 2

    # 없는 이메일 - 한국어 안내와 1, 아무것도 바뀌지 않는다
    snapshot=db_path.read_bytes()
    assert script.main(["server-aws", "--email", "nobody@example.com", "--allow", "--yes"] + args) == 1
    err=capsys.readouterr().out
    assert "사용자가 없습니다" in err
    assert db_path.read_bytes() == snapshot and len(list(backups.glob("wizard-*.db"))) == base + 2

    # --allow 와 --deny 둘 다 없으면 인자 오류
    with pytest.raises(SystemExit):
        script.main(["server-aws", "--email", "someone@example.com"] + args)

    # 이메일이 출력에 없다
    assert "someone@example.com" not in err.lower()


def test_migrate_server_aws_before_column_is_added(tmp_path, monkeypatch, capsys):
    script=load_script("migrate_login")
    monkeypatch.setattr(script, "port_in_use", lambda port=8081: False)
    db_path=make_old_db(tmp_path / "wizard.db")
    backups=tmp_path / "backups"
    args=["--db", str(db_path), "--backup-dir", str(backups)]

    # 암호화 이전 전 - 안내하고 1, 파일은 그대로
    original=db_path.read_bytes()
    assert script.main(["server-aws", "--email", "owner@example.com", "--allow", "--yes"] + args) == 1
    assert "encrypt --yes" in capsys.readouterr().out
    assert db_path.read_bytes() == original and not backups.exists()


def test_migrate_status_reports_gates(tmp_path, monkeypatch, capsys):
    from shared.migrate import migrate_gate_counts
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)

    with engine.begin() as conn:
        # 설치: 옛 줄 하나(확인 안 됨) + 확인 안 된 하나 + 확인된 하나 → 확인 안 됨 2
        conn.execute(text("INSERT INTO github_installations (installation_id, account_login, status) VALUES (801, 'x', 'active')"))
        conn.execute(text("INSERT INTO github_installations (installation_id, account_login, status, claim_verified_at) VALUES (802, 'y', 'active', CURRENT_TIMESTAMP)"))
        # 배포: 옛 줄(계정 1, 묶음 NULL) 하나 + 서버 묶음 / 묶음 NULL·계정 없음 / 지워진 서버 묶음 / 끊긴 연결 2 / 정상 계정 연결 하나
        for binding, account, state in (("server", None, "running"), (None, None, "stopped"), ("server", None, "deleted"),
                                        ("account", None, "running"), ("account", None, "stopped"), ("account", 1, "running")):
            conn.execute(text("INSERT INTO deploys (repo_url, status, aws_account_id, aws_binding) VALUES ('https://github.com/o/z', :s, :a, :b)"),
                         {"s": state, "a": account, "b": binding})

    with engine.connect() as conn:
        counts=migrate_gate_counts(conn)
    engine.dispose()

    assert counts == {"github_unverified": 2, "deploys_server": 2, "deploys_unlinked": 2, "accounts_unvetted": 0}

    capsys.readouterr()
    snapshot=db_path.read_bytes()
    assert script.main(["status"] + args) == 0
    out=capsys.readouterr().out
    assert db_path.read_bytes() == snapshot
    for needle in ("claim_verified_at 없음", "aws_binding server", "연결이 끊긴"):
        assert any(needle in line and line.rstrip().endswith("2건") for line in out.splitlines()), (needle, out)


# 옛 모양 DB(열이 아직 없다)에서도 status 가 죽지 않는다
def test_migrate_gate_counts_on_old_db(tmp_path):
    from shared.migrate import migrate_gate_counts
    db_path=make_old_db(tmp_path / "wizard.db")
    engine=sync_engine(db_path)

    with engine.connect() as conn:
        counts=migrate_gate_counts(conn)
    engine.dispose()

    # 설치 1줄은 확인 표시가 없고, 배포 1줄은 계정이 있어 서버 계정 배포가 아니다
    assert counts == {"github_unverified": 1, "deploys_server": 0, "deploys_unlinked": 0, "accounts_unvetted": 0}


# 보안 관문 점검: 검증 안 된 역할이 last_verified_at 과 함께 남은 계정 수 (멈춤·삭제에 쓰일 수 있는 옛 행) - 개수만 보이고 값은 보이지 않는다
def test_migrate_status_counts_unvetted_role_accounts(tmp_path, monkeypatch, capsys):
    from shared.migrate import migrate_gate_counts
    script=load_script("migrate_login")
    db_path, backups, args=make_migrated_db(tmp_path, script, monkeypatch)
    engine=sync_engine(db_path)
    secret_arn="arn:aws:iam::444444444444:role/unvetted-secret-role"

    with engine.begin() as conn:
        # (status, role_arn, last_verified_at) - 세어지는 것은 verified 가 아니고 역할이 있고 확인된 적이 있는 행뿐
        for state, role, verified_at in (("invalid", secret_arn, "2026-11-01 00:00:00"), ("pending", secret_arn, "2026-11-02 00:00:00"),
                                         ("invalid", secret_arn, None), ("invalid", None, "2026-11-01 00:00:00"),
                                         ("verified", secret_arn, "2026-11-01 00:00:00")):
            conn.execute(text("INSERT INTO aws_accounts (label, role_arn, external_id_encrypted, status, last_verified_at) VALUES ('t', :r, 'x', :s, :v)"),
                         {"r": role, "s": state, "v": verified_at})

    with engine.connect() as conn:
        counts=migrate_gate_counts(conn)
    engine.dispose()

    assert counts["accounts_unvetted"] == 2

    capsys.readouterr()
    snapshot=db_path.read_bytes()
    assert script.main(["status"] + args) == 0
    out=capsys.readouterr().out
    assert db_path.read_bytes() == snapshot and secret_arn not in out
    assert any("last_verified_at" in line and line.rstrip().endswith("2건") for line in out.splitlines()), out
