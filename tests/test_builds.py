import base64
import json
import os

import pytest

import features.builds.services as builds_module
from features.builds.services import Build_Service
from shared.proc import Proc_Error


class Fake_Ecr:
    def get_authorization_token(self):
        token=base64.b64encode(b"AWS:secret-pw").decode()
        return {"authorizationData": [{"authorizationToken": token, "proxyEndpoint": "https://123.dkr.ecr.ap-northeast-2.amazonaws.com"}]}

    def describe_repositories(self, repositoryNames):
        return {"repositories": [{"repositoryUri": "123.dkr.ecr.ap-northeast-2.amazonaws.com/r"}]}


class Fake_Session:
    def client(self, name):
        return Fake_Ecr()


# 전용 설정 폴더를 임시 폴더로 돌리고 docker 호출을 기록한다
@pytest.fixture
def docker_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(builds_module.settings, "docker_auth_dir", str(tmp_path / "docker-auth"))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    calls=[]

    def fake_proc_run(args, cwd=None, timeout=600, on_line=None, stdin_text=None, env=None):
        calls.append({"args": args, "stdin": stdin_text, "env": env})
        if args[:3] == ["docker", "context", "inspect"]:
            return "npipe:////./pipe/dockerDesktopLinuxEngine"
        return ""

    monkeypatch.setattr(builds_module, "proc_run", fake_proc_run)
    return calls


# 전용 설정 폴더에는 자격 증명 저장소(credsStore)가 없고, 엔진 주소가 넘어간다
def test_build_docker_env_isolates_config_and_keeps_host(docker_calls, tmp_path):
    config_dir=tmp_path / "one"
    env=Build_Service.services_build_docker_env(config_dir)

    config=json.loads((config_dir / "config.json").read_text(encoding="utf-8"))
    assert "credsStore" not in config
    assert env["DOCKER_CONFIG"] == str(config_dir)
    assert env["DOCKER_HOST"] == "npipe:////./pipe/dockerDesktopLinuxEngine"


# 동시에 도는 푸시끼리 설정 파일을 같이 쓰면 "error saving credentials ... Access is denied" (2026-12-06 D7) - 푸시마다 다른 폴더를 쓰고 끝나면 지운다
def test_build_push_uses_own_config_dir_and_removes_it(docker_calls):
    Build_Service.services_build_push(Fake_Session(), "img:1", "r", "v1")
    Build_Service.services_build_push(Fake_Session(), "img:2", "r", "v2")

    dirs=[c["env"]["DOCKER_CONFIG"] for c in docker_calls if c["args"][:2] == ["docker", "login"]]
    assert len(set(dirs)) == 2
    assert all(os.path.dirname(d) == str(builds_module.settings.docker_auth_path) for d in dirs)
    assert not any(os.path.exists(d) for d in dirs)


# 푸시가 실패해도 자격 증명이 든 폴더는 지운다
def test_build_push_failure_still_removes_config_dir(docker_calls, monkeypatch):
    seen=[]

    def fail_on_push(args, cwd=None, timeout=600, on_line=None, stdin_text=None, env=None):
        if args[:2] == ["docker", "push"]:
            seen.append(env["DOCKER_CONFIG"])
            raise Proc_Error("명령 실패 (exit 1) :docker push", "denied")
        return ""

    monkeypatch.setattr(builds_module, "proc_run", fail_on_push)
    monkeypatch.setenv("DOCKER_HOST", "tcp://example:2375")

    with pytest.raises(Proc_Error):
        Build_Service.services_build_push(Fake_Session(), "img:1", "r", "v1")

    assert seen and not os.path.exists(seen[0])


# 자격 증명 도우미가 든 폴더는 PATH 에서 빠지고, 나머지 폴더는 그대로다
def test_build_docker_env_drops_credential_helper_dirs(docker_calls, monkeypatch, tmp_path):
    helper_dir=tmp_path / "helpers"
    other_dir=tmp_path / "other"
    helper_dir.mkdir()
    other_dir.mkdir()
    (helper_dir / "docker-credential-wincred.exe").write_text("x")
    monkeypatch.setenv("PATH", os.pathsep.join([str(helper_dir), str(other_dir)]))

    env=Build_Service.services_build_docker_env()

    assert env["PATH"] == str(other_dir)


# DOCKER_HOST 를 이미 정했으면 그 값을 존중한다
def test_build_docker_env_respects_existing_host(docker_calls, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://example:2375")

    env=Build_Service.services_build_docker_env()

    assert env["DOCKER_HOST"] == "tcp://example:2375"
    assert not any(c["args"][:3] == ["docker", "context", "inspect"] for c in docker_calls)


# 푸시는 로그인·태그·푸시 모두 같은 전용 환경으로, 비밀번호는 인자가 아니라 stdin 으로
def test_build_push_uses_isolated_env_and_stdin_password(docker_calls):
    uri=Build_Service.services_build_push(Fake_Session(), "img:1", "r", "v1")

    assert uri.endswith("/r:v1")
    docker_only=[c for c in docker_calls if c["args"][:2] != ["docker", "context"]]
    assert [c["args"][1] for c in docker_only] == ["login", "tag", "push"]
    assert len({c["env"]["DOCKER_CONFIG"] for c in docker_only}) == 1
    assert docker_only[0]["stdin"] == "secret-pw"
    assert all("secret-pw" not in " ".join(c["args"]) for c in docker_calls)


# 로그인이 실패하면 docker 가 남긴 이유가 메시지에 들어간다
def test_build_login_failure_keeps_reason(monkeypatch):
    def fail(args, **kw):
        raise Proc_Error("명령 실패 (exit 1) :docker login --username", "error saving credentials: stub received bad data")

    monkeypatch.setattr(builds_module, "proc_run", fail)

    with pytest.raises(Proc_Error) as info:
        Build_Service.services_build_login(Fake_Session())

    assert "stub received bad data" in str(info.value)


# ECR 로그인 정보는 (이름, 비밀번호, https 뺀 주소) 로 나오고, 로그인은 그것을 stdin 으로 쓴다 (동작 그대로)
def test_builds_ecr_credentials_and_login_unchanged(docker_calls):
    assert Build_Service.services_build_ecr_credentials(Fake_Session())==("AWS", "secret-pw", "123.dkr.ecr.ap-northeast-2.amazonaws.com")

    registry=Build_Service.services_build_login(Fake_Session(), {"DOCKER_CONFIG": "x"})

    assert registry == "123.dkr.ecr.ap-northeast-2.amazonaws.com"
    call=docker_calls[-1]
    assert call["args"] == ["docker", "login", "--username", "AWS", "--password-stdin", registry]
    assert call["stdin"] == "secret-pw" and call["env"] == {"DOCKER_CONFIG": "x"}


# Docker 엔진 연결 불가 판별 - 윈도 named pipe·리눅스 소켓은 true, 일반 빌드 오류는 false
@pytest.mark.parametrize("output, expected", [
    ("ERROR: failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.", True),
    ("ERROR: Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", True),
    ("error during connect: this error may indicate that the docker daemon is not running", True),
    ("npm ERR! code ERESOLVE\nERROR: failed to solve: process \"/bin/sh -c npm ci\" did not complete successfully", False),
    ("", False),
])
def test_build_docker_unreachable_detects_engine_errors(output, expected):
    assert Build_Service.services_build_docker_unreachable(output) is expected


# ECR 이미지 확인 - 이미지가 있으면 True, 없다고 확실할 때(ImageNotFound·저장소 없음)만 False, 알 수 없으면 True
class Fake_Ecr_Images:
    def __init__(self, result=None, error=None):
        self.result=result
        self.error=error
        self.calls=[]

    def batch_get_image(self, repositoryName, imageIds):
        self.calls.append((repositoryName, imageIds))
        if self.error:
            raise self.error
        return self.result


class Fake_Session_Images:
    def __init__(self, ecr):
        self.ecr=ecr

    def client(self, name):
        return self.ecr


def test_registry_has_image_cases():
    from botocore.exceptions import ClientError, EndpointConnectionError

    ecr=Fake_Ecr_Images({"images": [{"imageId": {}}], "failures": []})
    assert Build_Service.services_build_registry_has_image(Fake_Session_Images(ecr), "r", "abc") is True
    assert ecr.calls == [("r", [{"imageTag": "abc"}])]

    gone=Fake_Ecr_Images({"images": [], "failures": [{"failureCode": "ImageNotFound"}]})
    assert Build_Service.services_build_registry_has_image(Fake_Session_Images(gone), "r", "abc") is False

    no_repo=Fake_Ecr_Images(error=ClientError({"Error": {"Code": "RepositoryNotFoundException"}}, "BatchGetImage"))
    assert Build_Service.services_build_registry_has_image(Fake_Session_Images(no_repo), "r", "abc") is False

    denied=Fake_Ecr_Images(error=ClientError({"Error": {"Code": "AccessDeniedException"}}, "BatchGetImage"))
    assert Build_Service.services_build_registry_has_image(Fake_Session_Images(denied), "r", "abc") is True

    offline=Fake_Ecr_Images(error=EndpointConnectionError(endpoint_url="x"))
    assert Build_Service.services_build_registry_has_image(Fake_Session_Images(offline), "r", "abc") is True


# 이미지 설정은 USER·ENTRYPOINT·CMD 만 묻는다 - 앞에 섞인 경고 줄은 건너뛴다
def test_build_image_config_asks_only_run_settings(monkeypatch):
    calls=[]

    def fake_proc_run(args, **kw):
        calls.append(args)
        return 'WARNING: something\n{"User":"app","Entrypoint":null,"Cmd":["sh","-c","uvicorn main:app"]}'

    monkeypatch.setattr(builds_module, "proc_run", fake_proc_run)

    config=Build_Service.services_build_image_config("deploy-wizard-3-back:ab0179c")

    assert config == {"User": "app", "Entrypoint": None, "Cmd": ["sh", "-c", "uvicorn main:app"]}
    assert calls == [["docker", "image", "inspect", "--format",
                      '{"User":{{json .Config.User}},"Entrypoint":{{json .Config.Entrypoint}},"Cmd":{{json .Config.Cmd}}}',
                      "deploy-wizard-3-back:ab0179c"]]


# 출력이 가려졌거나(시작 명령에 비밀값 모양) 설정이 없으면 망가진 명령으로 이어 가지 않는다
@pytest.mark.parametrize("output", [
    '{"User":"app","Entrypoint":null,"Cmd":["sh","-c","SECRET_KEY=**** node x.js"]}',
    '{"User":"app","Entrypoint":null,"Cmd":["sh","-c","SECRET_KEY=****',
    "",
])
def test_build_image_config_rejects_unusable_output(monkeypatch, output):
    monkeypatch.setattr(builds_module, "proc_run", lambda args, **kw: output)

    with pytest.raises(ValueError):
        Build_Service.services_build_image_config("img:1")


# 덧붙일 줄이 있으면 Dockerfile.dw 를 쓰고 -f 인자를 돌려준다 (원본은 그대로)
@pytest.mark.parametrize("original", ["FROM node:22\nUSER node\n", "FROM node:22\nUSER node"])
def test_builds_extra_dockerfile(tmp_path, original):
    (tmp_path / "Dockerfile").write_text(original, encoding="utf-8", newline="\n")

    assert Build_Service.services_build_extra_dockerfile(tmp_path, "ADD x /y") == ["-f", "Dockerfile.dw"]
    assert (tmp_path / "Dockerfile.dw").read_text(encoding="utf-8") == "FROM node:22\nUSER node\nADD x /y\n"
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8") == original


# 덧붙일 줄이 없으면 빈 목록이고 파일도 만들지 않는다
@pytest.mark.parametrize("extra", [None, ""])
def test_builds_extra_dockerfile_none(tmp_path, extra):
    assert Build_Service.services_build_extra_dockerfile(tmp_path, extra) == []
    assert not (tmp_path / "Dockerfile.dw").exists()
