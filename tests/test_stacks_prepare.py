import os

import pytest
from fastapi import HTTPException

from features.repos.scheme import Repo_App
from features.stacks.scan import Stack_Scan_Service
from features.stacks.scheme import Stack_Front, Stack_Plan, Stack_Rewrite
from features.stacks.services import Stack_Service


# 파일 만들기 - {상대 경로: 내용}
def make_files(base, files:dict):
    for name, content in files.items():
        path=base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


# 화면·백엔드 폴더와 바꿀 곳을 직접 정한 판정
def make_plan(back_dir="backend", front_dir="frontend", rewrites=()):
    back=Repo_App(language="python", support_level="official", app_dir=back_dir, manifest="requirements.txt")
    front=Repo_App(language="node", support_level="official", app_dir=front_dir, manifest="package.json")
    read=Stack_Front(framework="vite", rewrites=[Stack_Rewrite(path=p, line=n, before=b) for p, n, b in rewrites])
    return Stack_Plan(available=True, back=back, front=front, read=read)


# 폴더 안의 파일 목록과 내용
def snapshot(base):
    return {path.relative_to(base).as_posix(): path.read_bytes() for path in base.rglob("*") if path.is_file()}


SKIPPED=[".git/config", "node_modules/x/index.js", ".venv/pyvenv.cfg", "venv/pyvenv.cfg", "__pycache__/a.cpython.pyc",
         ".env", ".env.production", "a.pem", "server.key", "c.p12", "c.pfx", "s.jks", "s.keystore", "id_rsa",
         "id_ed25519.pub", "a.pyc", ".dockerignore", "Dockerfile", "Dockerfile.dw", "deep/er/.env",
         "deep/node_modules/y.js", "deep/Server.PEM", ".env.d/token", "credentials.json", ".aws/credentials",
         "secrets.yaml", "config/secrets.json", ".netrc", ".pypirc", ".envrc", "prod.env", "config/App.ENV",
         "deep/.netrc", "secrets.yml", "secrets.toml", "credentials.ini", "credentials.txt", "credentials.csv",
         "secrets.xml", "secrets.properties", ".git-credentials", "id_ecdsa", "id_dsa.pub", "key.ppk",
         ".env-local", ".env_production", ".env-dir/token", "Dockerfile.dockerignore", "deep/Web.DockerIgnore",
         "app.dockerignore"]
KEPT=["main.py", "secrets.py", "build/helper.py", "dist/keep.js", "src/credentials.ts", "src/dockerfile/make.py",
      ".npmrc", "env.example", "src/Credentials.css", "src/CredentialsForm.module.css", "src/CredentialsIcon.svg",
      "src/secrets.scss", "templates/credentials.j2", "src/dockerignore.js"]


def test_stack_prepare_excludes_secrets_and_keeps_source(tmp_path):
    repo=tmp_path / "repo"
    for app_dir in ("backend", "frontend"):
        make_files(repo / app_dir, {name: "x" for name in SKIPPED + KEPT})

    lines=Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert lines == []
    for copy in ("back", "front"):
        assert sorted(snapshot(tmp_path / "work" / copy)) == sorted(KEPT)


def test_stack_prepare_skips_links(tmp_path, monkeypatch):
    repo=tmp_path / "repo"
    for app_dir in ("backend", "frontend"):
        make_files(repo / app_dir, {"ok.py": "x", "link.txt": "secret", "linkdir/inner.py": "secret"})

    real_islink=os.path.islink
    monkeypatch.setattr(os.path, "islink",
                        lambda path: os.path.basename(path) in ("link.txt", "linkdir") or real_islink(path))

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    for copy in ("back", "front"):
        assert sorted(snapshot(tmp_path / "work" / copy)) == ["ok.py"]
        assert not (tmp_path / "work" / copy / "linkdir").exists()


def test_stack_prepare_does_not_follow_real_symlinks(tmp_path):
    repo=tmp_path / "repo"
    make_files(tmp_path / "outside", {"token.txt": "secret"})
    make_files(repo / "backend", {"ok.py": "x"})
    make_files(repo / "frontend", {"ok.js": "x"})

    try:
        os.symlink(tmp_path / "outside" / "token.txt", repo / "backend" / "file_link")
        os.symlink(tmp_path / "outside", repo / "frontend" / "dir_link", target_is_directory=True)
    except OSError:
        pytest.skip("심볼릭 링크를 만들 권한이 없는 PC")

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert sorted(snapshot(tmp_path / "work" / "back")) == ["ok.py"]
    assert sorted(snapshot(tmp_path / "work" / "front")) == ["ok.js"]
    assert not os.path.lexists(tmp_path / "work" / "back" / "file_link")
    assert not os.path.lexists(tmp_path / "work" / "front" / "dir_link")


def test_stack_prepare_rejects_linked_app_dir(tmp_path, monkeypatch):
    repo=tmp_path / "repo"
    make_files(repo, {"backend/main.py": "x", "frontend/a.js": "x"})

    real_islink=os.path.islink
    monkeypatch.setattr(os.path, "islink", lambda path: os.path.basename(path) == "frontend" or real_islink(path))

    with pytest.raises(HTTPException) as error:
        Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert "심볼릭 링크" in error.value.detail
    assert not (tmp_path / "work" / "front").exists()


def test_stack_prepare_root_back_leaves_out_front(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"main.py": "x", "frontend/src/a.js": "x", "docs/frontend/note.md": "x"})

    Stack_Service.services_stack_prepare(repo, make_plan(back_dir=".", front_dir="frontend"), tmp_path / "work")

    assert not (tmp_path / "work" / "back" / "frontend").exists()
    assert sorted(snapshot(tmp_path / "work" / "back")) == ["docs/frontend/note.md", "main.py"]
    assert sorted(snapshot(tmp_path / "work" / "front")) == ["src/a.js"]


def test_stack_prepare_root_front_leaves_out_back(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"src/a.js": "x", "server/main.py": "x"})

    Stack_Service.services_stack_prepare(repo, make_plan(back_dir="server", front_dir="."), tmp_path / "work")

    assert not (tmp_path / "work" / "front" / "server").exists()
    assert sorted(snapshot(tmp_path / "work" / "front")) == ["src/a.js"]
    assert sorted(snapshot(tmp_path / "work" / "back")) == ["main.py"]


def test_stack_prepare_removes_old_copy(tmp_path):
    repo=tmp_path / "repo"
    work=tmp_path / "work"
    make_files(repo, {"backend/main.py": "x", "frontend/a.js": "x"})
    make_files(work, {"back/old.py": "x", "front/old.js": "x", "other.txt": "x"})

    Stack_Service.services_stack_prepare(repo, make_plan(), work)

    assert sorted(snapshot(work)) == ["back/main.py", "front/a.js", "other.txt"]


# BOM, CRLF, UTF-8 이 아닌 바이트가 섞인 화면 파일
API_JS=(b'\xef\xbb\xbfconst A="http://localhost:8081"\r\n'
        b'// \xff\xfe http://localhost:8081\r\n'
        b'const B="http://localhost:8081/users"; const C="http://localhost:8081"\r\n')
CHANGED_JS=(b'\xef\xbb\xbfconst A="/api"\r\n'
            b'// \xff\xfe http://localhost:8081\r\n'
            b'const B="/api/users"; const C="/api"\r\n')
REWRITES=[("src/api.js", 1, "http://localhost:8081"), ("src/api.js", 3, "http://localhost:8081")]


def test_stack_prepare_rewrites_only_the_front_copy(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"frontend/src/api.js": API_JS, "backend/src/api.js": API_JS})
    original=snapshot(repo)

    lines=Stack_Service.services_stack_prepare(repo, make_plan(rewrites=REWRITES), tmp_path / "work")

    assert lines == ["frontend/src/api.js:1  http://localhost:8081 → /api",
                     "frontend/src/api.js:3  http://localhost:8081 → /api"]
    assert (tmp_path / "work" / "front" / "src" / "api.js").read_bytes() == CHANGED_JS
    assert (tmp_path / "work" / "back" / "src" / "api.js").read_bytes() == API_JS
    assert snapshot(repo) == original


def test_stack_prepare_twice_is_the_same(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"frontend/src/api.js": API_JS, "backend/main.py": "x"})
    plan=make_plan(rewrites=REWRITES)

    first=Stack_Service.services_stack_prepare(repo, plan, tmp_path / "work")
    copied=snapshot(tmp_path / "work")
    second=Stack_Service.services_stack_prepare(repo, plan, tmp_path / "work")

    assert first == second
    assert snapshot(tmp_path / "work") == copied


def test_stack_prepare_root_front_line_has_no_prefix(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"src/api.js": 'a="http://127.0.0.1:8000"', "server/main.py": "x"})
    plan=make_plan(back_dir="server", front_dir=".", rewrites=[("src/api.js", 1, "http://127.0.0.1:8000")])

    lines=Stack_Service.services_stack_prepare(repo, plan, tmp_path / "work")

    assert lines == ["src/api.js:1  http://127.0.0.1:8000 → /api"]


def test_stack_prepare_does_not_hit_a_longer_port(tmp_path):
    repo=tmp_path / "repo"
    make_files(repo, {"frontend/a.js": 'a="http://localhost:808"; b="http://localhost:8081"', "backend/main.py": "x"})
    plan=make_plan(rewrites=[("a.js", 1, "http://localhost:808")])

    Stack_Service.services_stack_prepare(repo, plan, tmp_path / "work")

    assert (tmp_path / "work" / "front" / "a.js").read_bytes() == b'a="/api"; b="http://localhost:8081"'


@pytest.mark.parametrize("rewrite", [
    # 그 줄에 주소가 없다
    ("a.js", 2, "http://localhost:8081"),
    # 더 긴 포트만 있다
    ("a.js", 1, "http://localhost:808"),
    # 줄이 모자란다
    ("a.js", 9, "http://localhost:8081"),
    ("a.js", 0, "http://localhost:8081"),
    # 파일이 없다
    ("none.js", 1, "http://localhost:8081"),
])
def test_stack_prepare_stops_when_the_address_is_not_there(tmp_path, rewrite):
    repo=tmp_path / "repo"
    make_files(repo, {"frontend/a.js": 'a="http://localhost:8081"\nb=1\n', "backend/main.py": "x"})

    with pytest.raises(HTTPException) as error:
        Stack_Service.services_stack_prepare(repo, make_plan(rewrites=[rewrite]), tmp_path / "work")

    assert f"frontend/{rewrite[0]}:{rewrite[1]}" in error.value.detail


@pytest.mark.parametrize("path", ["../back/a.js", "../../repo/frontend/a.js"])
def test_stack_prepare_rewrite_stays_inside_front_copy(tmp_path, path):
    repo=tmp_path / "repo"
    content='a="http://localhost:8081"'
    make_files(repo, {"frontend/a.js": content, "backend/a.js": content})

    with pytest.raises(HTTPException):
        Stack_Service.services_stack_prepare(repo, make_plan(rewrites=[(path, 1, "http://localhost:8081")]),
                                             tmp_path / "work")

    assert (tmp_path / "work" / "back" / "a.js").read_text() == content
    assert (repo / "frontend" / "a.js").read_text() == content


@pytest.mark.parametrize("repo_name, work_name", [
    ("work/front", "work"),
    ("work/back/repo", "work"),
    ("repo", "repo"),
    ("repo", "repo/frontend"),
])
def test_stack_prepare_never_touches_the_clone(tmp_path, repo_name, work_name):
    repo=tmp_path / repo_name
    make_files(repo, {"backend/main.py": "x", "frontend/a.js": "x"})
    original=snapshot(repo)

    with pytest.raises(HTTPException):
        Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / work_name)

    assert snapshot(repo) == original


def test_stack_prepare_needs_an_available_plan(tmp_path):
    with pytest.raises(HTTPException):
        Stack_Service.services_stack_prepare(tmp_path, Stack_Plan(available=False, reason="안 돼요"),
                                             tmp_path / "work")

    assert not (tmp_path / "work").exists()


@pytest.mark.parametrize("name", [".npmrc", ".yarnrc", ".yarnrc.yml", ".NPMRC"])
@pytest.mark.parametrize("content", [
    "//registry.npmjs.org/:_authToken=abc",
    "_auth=YWJj",
    "//registry.example.com/:_password=YWJj",
    'npmAuthToken: "abc"',
    'npmRegistries:\n  "//r.example.com":\n    npmAuthIdent: "a:b"',
    "_authToken=abc".encode("utf-16"),
    "registry=https://user:pass@registry.example.com/",
    'npmRegistryServer: "https://token@r.example.com"',
])
def test_stack_prepare_leaves_out_package_rc_with_credential(tmp_path, name, content):
    repo=tmp_path / "repo"
    make_files(repo, {f"backend/{name}": content, "backend/main.py": "x", f"frontend/{name}": content,
                      "frontend/a.js": "x"})

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert sorted(snapshot(tmp_path / "work")) == ["back/main.py", "front/a.js"]


@pytest.mark.parametrize("name, content", [
    (".npmrc", "legacy-peer-deps=true\nalways-auth=true\n"),
    (".yarnrc", 'registry "https://registry.npmjs.org/"\n'),
    (".yarnrc.yml", "nodeLinker: node-modules\n"),
    # @ 가 경로나 범위 이름에 있는 것은 인증값이 아니다
    (".npmrc", "@scope:registry=https://npm.pkg.github.com\nregistry=https://r.example.com/@scope/\n"),
])
def test_stack_prepare_keeps_package_rc_without_credential(tmp_path, name, content):
    repo=tmp_path / "repo"
    make_files(repo, {f"frontend/{name}": content, "backend/main.py": "x"})

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert (tmp_path / "work" / "front" / name).read_bytes() == content.encode("utf-8")


def test_stack_prepare_skips_junctions(tmp_path, monkeypatch):
    repo=tmp_path / "repo"
    for app_dir in ("backend", "frontend"):
        make_files(repo / app_dir, {"ok.py": "x", "junction/inner.py": "secret"})

    monkeypatch.setattr(os.path, "isjunction", lambda path: os.path.basename(path) == "junction")

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert sorted(snapshot(tmp_path / "work")) == ["back/ok.py", "front/ok.py"]


# 진짜 정션 - Windows 는 권한 없이 만들 수 있다
def make_junction(target, link):
    winapi=pytest.importorskip("_winapi")
    winapi.CreateJunction(str(target), str(link))


def test_stack_prepare_does_not_follow_real_junctions(tmp_path):
    repo=tmp_path / "repo"
    make_files(tmp_path / "outside", {"token.js": 'a="http://localhost:9999"'})
    make_files(repo / "backend", {"main.py": "x"})
    make_files(repo / "frontend", {"ok.js": "x"})
    make_junction(tmp_path / "outside", repo / "frontend" / "linked")

    Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert sorted(snapshot(tmp_path / "work")) == ["back/main.py", "front/ok.js"]
    assert not (tmp_path / "work" / "front" / "linked").exists()
    # 주소 찾기도 정션 안을 읽지 않는다
    assert Stack_Scan_Service.services_stack_scan_files(repo / "frontend", set()).addresses == []


def test_stack_prepare_rejects_junction_app_dir(tmp_path):
    repo=tmp_path / "repo"
    make_files(tmp_path / "outside", {"a.js": "x"})
    make_files(repo / "backend", {"main.py": "x"})
    make_junction(tmp_path / "outside", repo / "frontend")

    with pytest.raises(HTTPException) as error:
        Stack_Service.services_stack_prepare(repo, make_plan(), tmp_path / "work")

    assert "심볼릭 링크" in error.value.detail
    assert Stack_Service.services_stack_is_front(repo / "frontend") is False
    assert Stack_Scan_Service.services_stack_scan_read(repo / "frontend") == (None, "link")
    assert not (tmp_path / "work" / "front").exists()
