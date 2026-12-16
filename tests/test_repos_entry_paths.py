import json
import os
from pathlib import Path

import pytest

from features.repos.services import Repo_Service
from features.repos.scheme import Repo_App


DETECT=Repo_App(language="node", support_level="official", app_dir=".", manifest="package.json")


# 시험용 파일 쓰기 - 부모 폴더까지 만든다
def write(path:Path, text:str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# 앱 폴더 만들기 - package.json 의 main 만 바꿔 가며 본다. index.js 는 늘 있는 정상 진입점
def make_app(tmp_path:Path, main) -> Path:
    app=tmp_path / "app"
    write(app / "package.json", json.dumps({"main": main}))
    write(app / "index.js", "console.log(1)\n")
    return app


# 진입점으로 읽힌 파일의 (경로 목록, 전체 덤프)
def collect(app:Path) -> tuple[list[str], str]:
    result=Repo_Service.services_repo_collect(app, DETECT)
    return [entry.path for entry in result.entry_files], result.model_dump_json()


# 앱 폴더 밖을 가리키는 상대 경로는 읽지 않는다
def test_repo_entry_main_outside_relative(tmp_path):
    write(tmp_path / "secret.txt", "server-secret")
    app=make_app(tmp_path, "../secret.txt")

    paths, dumped=collect(app)

    assert paths == ["index.js"]
    assert "server-secret" not in dumped


# 절대 경로도 읽지 않는다
def test_repo_entry_main_absolute(tmp_path):
    secret=write(tmp_path / "secret.txt", "server-secret")
    app=make_app(tmp_path, secret.as_posix())

    paths, dumped=collect(app)

    assert paths == ["index.js"]
    assert "server-secret" not in dumped


# 문자열이 아닌 main 은 건너뛴다 (멈추지 않는다)
@pytest.mark.parametrize("main", [5, ["../secret.txt"], {"a": "b"}, True])
def test_repo_entry_main_not_string(tmp_path, main):
    app=make_app(tmp_path, main)

    paths, _=collect(app)

    assert paths == ["index.js"]


# 쓸 수 없는 경로 글자(NUL)가 있어도 건너뛴다
def test_repo_entry_main_bad_path(tmp_path):
    app=make_app(tmp_path, "a\u0000b")

    paths, _=collect(app)

    assert paths == ["index.js"]


# 제외 폴더 안의 파일은 main 이 가리켜도 읽지 않는다 (.git 에는 토큰·설정이 있다)
@pytest.mark.parametrize("main", [".git/config", "node_modules/x.js", "lib/../.git/config", "src/node_modules/x.js"])
def test_repo_entry_main_excluded_folder(tmp_path, main):
    app=make_app(tmp_path, main)
    write(app / ".git" / "config", "hidden-value")
    write(app / "node_modules" / "x.js", "hidden-value")
    write(app / "src" / "node_modules" / "x.js", "hidden-value")
    (app / "lib").mkdir()

    paths, dumped=collect(app)

    assert paths == ["index.js"]
    assert "hidden-value" not in dumped


# 앱 폴더 안의 링크가 밖을 가리키면 읽지 않는다 (링크 권한이 없는 PC 에서는 건너뜀)
def test_repo_entry_main_link_outside(tmp_path):
    secret=write(tmp_path / "secret.txt", "server-secret")
    app=make_app(tmp_path, "start.js")
    try:
        os.symlink(secret, app / "start.js")
    except OSError:
        pytest.skip("심볼릭 링크를 만들 권한이 없어요")

    paths, dumped=collect(app)

    assert paths == ["index.js"]
    assert "server-secret" not in dumped


# 앱 폴더 안을 가리키는 정상 main 은 그대로 읽는다
@pytest.mark.parametrize("main", ["src/server.js", "./lib/start.js"])
def test_repo_entry_main_normal(tmp_path, main):
    app=make_app(tmp_path, main)
    write(app / main, "console.log(2)\n")

    paths, _=collect(app)

    assert paths[0] == main.removeprefix("./")
