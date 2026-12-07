from features.databases.services import Database_Service, DB_HINT_FILE_LIMIT

# DB 힌트 - 앱 루트의 매니페스트에서 의존성 이름(소문자)만 모은다 (파일 시험, 실제 AWS 호출 없음)


def test_hints_from_requirements_strips_versions_extras_and_comments(tmp_path):
    (tmp_path / "requirements.txt").write_text(
        "# 주석\nFastAPI==0.110\npsycopg[binary]>=3.1  # 드라이버\n-r other.txt\nSQLAlchemy ; python_version>'3'\n\nuvicorn @ https://x/y.whl\n", encoding="utf-8")
    (tmp_path / "requirements-dev.txt").write_text("pytest~=8.0\npsycopg2-binary\n", encoding="utf-8")

    hints=Database_Service.services_database_hints(tmp_path)

    assert {"fastapi", "psycopg", "sqlalchemy", "uvicorn", "pytest", "psycopg2-binary"} <= set(hints)
    assert all(h == h.lower() and h for h in hints)
    assert len(hints) == len(set(hints))


def test_hints_from_pyproject_pep621_and_poetry(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "app"\ndependencies = ["asyncpg>=0.29", "Django~=5.0"]\n'
        '[project.optional-dependencies]\npg = ["psycopg[binary]"]\n'
        '[tool.poetry.dependencies]\npython = "^3.12"\nPyMySQL = "^1.0"\n', encoding="utf-8")

    hints=Database_Service.services_database_hints(tmp_path)

    assert {"asyncpg", "django", "psycopg", "pymysql"} <= set(hints)
    assert "app" not in hints


def test_hints_from_broken_pyproject_falls_back_to_regex(tmp_path):
    (tmp_path / "pyproject.toml").write_text('dependencies = ["psycopg2>=2.9"\n  broken [[[', encoding="utf-8")

    assert "psycopg2" in Database_Service.services_database_hints(tmp_path)


def test_hints_from_package_json_dependencies_and_dev(tmp_path):
    (tmp_path / "package.json").write_text(
        '{"name": "web", "dependencies": {"pg": "^8", "Express": "4"}, "devDependencies": {"@types/pg": "1"}}', encoding="utf-8")

    hints=Database_Service.services_database_hints(tmp_path)

    assert {"pg", "express", "@types/pg"} <= set(hints)
    assert "web" not in hints


def test_hints_from_pipfile(tmp_path):
    (tmp_path / "Pipfile").write_text('[packages]\npsycopg2 = "*"\n[dev-packages]\nPytest = "*"\n', encoding="utf-8")

    assert {"psycopg2", "pytest"} <= set(Database_Service.services_database_hints(tmp_path))


def test_hints_ignore_unreadable_missing_and_nested_files(tmp_path):
    (tmp_path / "package.json").write_bytes(b"\xff\xfe{ not json")
    (tmp_path / "requirements.txt").mkdir()
    sub=tmp_path / "sub"
    sub.mkdir()
    (sub / "requirements.txt").write_text("psycopg\n", encoding="utf-8")

    assert Database_Service.services_database_hints(tmp_path) == []
    assert Database_Service.services_database_hints(tmp_path / "없는 폴더") == []


def test_hints_read_at_most_the_size_cap(tmp_path):
    filler="x" * 100 + "\n"
    text=filler * (DB_HINT_FILE_LIMIT // len(filler) + 10) + "psycopg\n"
    (tmp_path / "requirements.txt").write_text(text, encoding="utf-8")

    assert "psycopg" not in Database_Service.services_database_hints(tmp_path)
