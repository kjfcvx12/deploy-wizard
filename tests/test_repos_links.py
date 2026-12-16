import os
from pathlib import Path

import pytest

from features.repos.services import Repo_Service
from features.repos import services as repos_module


DROP_MESSAGE="저장소 밖을 가리키는 링크 1개를 뺐어요"


# 폴더 링크 만들기 - Windows 는 권한이 필요 없는 정션을 쓴다
def make_dir_link(target:Path, link:Path) -> None:
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


# 파일 링크 만들기 - 권한이 없으면 건너뛴다 (target 은 상대 경로도 된다)
def make_file_link(target:Path|str, link:Path) -> None:
    try:
        os.symlink(target, link)
    except OSError as e:
        pytest.skip(f"파일 링크를 만들 수 없습니다 :{e}")


# 레포 폴더와 레포 밖 비밀 폴더 만들기
def make_repo(tmp_path:Path) -> tuple[Path, Path]:
    repo=tmp_path / "repo"
    outside=tmp_path / "outside"
    repo.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("server-secret", encoding="utf-8")
    return repo, outside


# 레포 밖 폴더를 가리키는 링크는 지우고, 밖의 파일은 건드리지 않는다
def test_repo_drop_links_outside_dir(tmp_path):
    repo, outside=make_repo(tmp_path)
    (repo / "src").mkdir()
    link=repo / "src" / "config"
    make_dir_link(outside, link)

    assert Repo_Service.services_repo_drop_outside_links(repo) == 1
    assert not os.path.lexists(link)
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "server-secret"


# 레포 안을 가리키는 링크는 남긴다
def test_repo_drop_links_keeps_inside(tmp_path):
    repo, _=make_repo(tmp_path)
    (repo / "real").mkdir()
    link=repo / "alias"
    make_dir_link(repo / "real", link)

    assert Repo_Service.services_repo_drop_outside_links(repo) == 0
    assert os.path.lexists(link)


# 루트 자체가 링크여도 안쪽 링크를 밖이라고 보지 않는다
def test_repo_drop_links_root_is_link(tmp_path):
    repo, _=make_repo(tmp_path)
    (repo / "real").mkdir()
    make_dir_link(repo / "real", repo / "alias")
    root_link=tmp_path / "root_link"
    make_dir_link(repo, root_link)

    assert Repo_Service.services_repo_drop_outside_links(root_link) == 0
    assert os.path.lexists(repo / "alias")


# 레포 밖 파일을 가리키는 리드미는 지워지고 읽히지 않는다
def test_repo_drop_links_outside_file(tmp_path):
    repo=tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "secret.txt").write_text("server-secret", encoding="utf-8")
    make_file_link(os.path.join("..", "secret.txt"), repo / "README.md")

    assert Repo_Service.services_repo_drop_outside_links(repo) == 1
    assert not os.path.lexists(repo / "README.md")
    assert Repo_Service.services_repo_readme(repo) is None


# 링크를 거쳐 밖으로 나가는 사슬과 대상 없는 밖 링크도 지운다
def test_repo_drop_links_chain(tmp_path):
    repo, outside=make_repo(tmp_path)
    make_file_link(outside / "secret.txt", repo / "b")
    make_file_link("b", repo / "a")
    make_file_link(outside / "missing.txt", repo / "c")

    assert Repo_Service.services_repo_drop_outside_links(repo) == 3
    assert not os.path.lexists(repo / "a")
    assert not os.path.lexists(repo / "b")
    assert not os.path.lexists(repo / "c")
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "server-secret"


# 클론 직후 밖 링크를 지우고 개수만 알린다 (밖의 경로는 로그에 남기지 않는다)
def test_repo_clone_drops_outside_links(tmp_path, monkeypatch):
    outside=tmp_path / "outside"
    outside.mkdir()
    dest=tmp_path / "clone" / "d"
    lines=[]

    def fake_proc_run(args, cwd=None, timeout=600, on_line=None, stdin_text=None):
        if args[:2] == ["git", "clone"]:
            dest.mkdir()
            make_dir_link(outside, dest / "leak")
        return "abc1234\n" if args[:2] == ["git", "rev-parse"] else ""

    monkeypatch.setattr(repos_module, "proc_run", fake_proc_run)

    sha=Repo_Service.services_repo_clone("https://github.com/o/r", None, dest, on_line=lines.append)

    assert sha == "abc1234"
    assert not os.path.lexists(dest / "leak")
    assert lines.count(DROP_MESSAGE) == 1
    assert not any("outside" in line for line in lines)
