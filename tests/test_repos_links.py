import os
import subprocess
from pathlib import Path

import pytest

from features.repos.services import Repo_Service
from features.repos import services as repos_module
from shared.proc import proc_run, Proc_Error


LINK_MESSAGE="심볼릭 링크 1개는 링크로 만들지 않고 일반 파일로 받았어요"


# 시험용 git 명령 (네트워크 없음)
def run_git(cwd:Path, *args:str, stdin:str|None=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, input=stdin, check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


# 로컬 원본 레포 만들기 - 링크 항목은 인덱스에 직접 넣어 링크 권한이 없어도 만들 수 있다
def make_source_repo(tmp_path:Path, link_target:str|None) -> Path:
    source=tmp_path / "source"
    source.mkdir()
    run_git(source, "init", "-q")
    (source / "app.py").write_text("print(1)\n", encoding="utf-8")
    run_git(source, "add", "app.py")

    if link_target:
        sha=run_git(source, "hash-object", "-w", "--stdin", stdin=link_target)
        run_git(source, "update-index", "--add", "--cacheinfo", f"120000,{sha},README.md")

    run_git(source, "-c", "user.name=test", "-c", "user.email=test@example.com",
            "-c", "commit.gpgsign=false", "commit", "-q", "-m", "init")
    return source


# 주소 검사는 로컬 경로를 막으므로 시험에서만 그대로 통과시킨다
@pytest.fixture
def local_url(monkeypatch):
    monkeypatch.setattr(Repo_Service, "services_repo_check_url", staticmethod(lambda url: url))
    monkeypatch.setattr(Repo_Service, "services_repo_auth_url", staticmethod(lambda url, token: url))


# 서버 파일을 가리키는 링크는 대상 경로가 적힌 일반 파일로 받고, 개수만 알린다
def test_repo_clone_writes_links_as_files(tmp_path, local_url):
    secret=tmp_path / "secret.txt"
    secret.write_text("server-secret", encoding="utf-8")
    source=make_source_repo(tmp_path, secret.as_posix())
    dest=tmp_path / "clone" / "d"
    lines=[]

    sha=Repo_Service.services_repo_clone(str(source), None, dest, on_line=lines.append)

    link=dest / "README.md"
    assert sha == run_git(source, "rev-parse", "HEAD")
    assert not os.path.islink(link)
    assert link.is_file()
    assert link.read_text(encoding="utf-8") == secret.as_posix()
    assert "server-secret" not in (Repo_Service.services_repo_readme(dest) or "")
    assert lines.count(LINK_MESSAGE) == 1


# 링크가 없는 레포는 링크 안내를 내지 않는다
def test_repo_clone_without_links_says_nothing(tmp_path, local_url):
    source=make_source_repo(tmp_path, None)
    lines=[]

    Repo_Service.services_repo_clone(str(source), None, tmp_path / "d", on_line=lines.append)

    assert not any("심볼릭 링크" in line for line in lines)


# 링크 목록을 읽지 못해도 클론은 성공한다
def test_repo_clone_survives_link_listing_failure(tmp_path, local_url, monkeypatch):
    source=make_source_repo(tmp_path, "secret.txt")
    lines=[]

    # 링크 목록 명령만 실패하게 하고 나머지는 진짜로 돌린다
    def fake_proc_run(args, **kwargs):
        if args[:2] == ["git", "ls-files"]:
            raise Proc_Error("명령 실패")
        return proc_run(args, **kwargs)

    monkeypatch.setattr(repos_module, "proc_run", fake_proc_run)

    sha=Repo_Service.services_repo_clone(str(source), None, tmp_path / "d", on_line=lines.append)

    assert sha == run_git(source, "rev-parse", "HEAD")
    assert not any("심볼릭 링크" in line for line in lines)


# Windows 의 git 은 원래 링크를 안 만들어 동작만으로는 퇴행을 못 잡는다 - 명령에 설정이 실렸는지 본다
def test_repo_clone_disables_symlinks_in_command(tmp_path, monkeypatch):
    calls=[]

    # 명령을 적기만 하고 git 은 돌리지 않는다
    def fake_proc_run(args, cwd=None, timeout=600, on_line=None, stdin_text=None):
        calls.append(args)
        return "abc1234\n" if args[:2] == ["git", "rev-parse"] else ""

    monkeypatch.setattr(repos_module, "proc_run", fake_proc_run)

    Repo_Service.services_repo_clone("https://github.com/o/r", "main", tmp_path / "d")

    clone_args=calls[0]
    index=clone_args.index("core.symlinks=false")
    assert clone_args[index - 1] == "-c"
    assert index < clone_args.index("--")
