import base64
import json
import os
import re
import shutil
import uuid
import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pathlib import Path
from typing import Callable

from shared.settings import settings
from shared.masking import MASK
from shared.proc import proc_run, Proc_Error

# 이미지 빌드와 ECR 푸시 (M2)
# 모든 AWS 호출은 session을 첫 인자로 받는다 (기획서 03장 설계 제약)

# Docker 엔진에 못 닿는 오류 - 리눅스·맥 소켓 메시지와 윈도 named pipe 메시지를 함께 본다
DOCKER_UNREACHABLE=re.compile(
    r"Cannot connect to the Docker daemon|docker daemon is not running|error during connect"
    r"|failed to connect to the docker API|dockerDesktopLinuxEngine|//\./pipe/docker", re.I)

# 이미지의 실행 설정 중 필요한 세 칸만 묻는다 - proc_run 이 출력을 가리므로 Env 까지 받으면 ENV SECRET_KEY= 같은 줄에서 JSON 이 잘린다
IMAGE_CONFIG_FORMAT='{"User":{{json .Config.User}},"Entrypoint":{{json .Config.Entrypoint}},"Cmd":{{json .Config.Cmd}}}'


class Build_Service:

    # 덧붙일 줄이 있으면 복사본(Dockerfile.dw)으로 빌드한다 - 원래 Dockerfile(레포의 것일 수 있다)은 고치지 않는다. 없으면 빈 목록
    @staticmethod
    def services_build_extra_dockerfile(app_path:Path, extra_instruction:str|None) -> list[str]:
        if not extra_instruction:
            return []

        original=(app_path / "Dockerfile").read_text(encoding="utf-8", errors="replace").rstrip("\n")
        (app_path / "Dockerfile.dw").write_text(f"{original}\n{extra_instruction}\n", encoding="utf-8", newline="\n")
        return ["-f", "Dockerfile.dw"]


    # docker 빌드 - 맥에서 만든 arm64 이미지는 Fargate에서 exec format error로 죽는다 (기획서 06장)
    @staticmethod
    def services_build_image(app_path:Path, image_tag:str, support_level:str,
                             on_line:Callable[[str], None]|None=None, extra_instruction:str|None=None) -> str:
        timeout=settings.build_timeout_official
        if support_level == "experimental":
            # Java·Rust는 Node 기준 타임아웃이면 정상 빌드도 실패로 처리된다
            timeout=settings.build_timeout_experimental

        file_args=Build_Service.services_build_extra_dockerfile(app_path, extra_instruction)

        return proc_run(
            ["docker", "build", "--platform", "linux/amd64", "--progress", "plain", *file_args, "-t", image_tag, "."],
            cwd=str(app_path),
            timeout=timeout,
            on_line=on_line,
        )


    # ECR 리포지토리 없으면 생성 - 우리 태그를 붙인다
    @staticmethod
    def services_build_ensure_repository(session:boto3.Session, repository_name:str) -> str:
        ecr=session.client("ecr")

        try:
            result=ecr.describe_repositories(repositoryNames=[repository_name])
            return result["repositories"][0]["repositoryUri"]

        except ecr.exceptions.RepositoryNotFoundException:
            result=ecr.create_repository(
                repositoryName=repository_name,
                imageScanningConfiguration={"scanOnPush": True},
                tags=[{"Key": settings.managed_tag_key, "Value": settings.managed_tag_value}],
            )
            return result["repository"]["repositoryUri"]


    # 푸시 한 번이 쓸 docker 설정 폴더 - 동시에 도는 푸시끼리 config.json 을 같이 쓰면 저장이 충돌한다 (2026-12-06 D7)
    @staticmethod
    def services_build_new_config_dir() -> Path:
        return settings.docker_auth_path / uuid.uuid4().hex


    # 그 폴더에 docker 자격 증명 도우미(docker-credential-*)가 있는지
    @staticmethod
    def services_build_has_credential_helper(directory:str) -> bool:
        try:
            return any(Path(directory).glob("docker-credential-*"))
        except OSError:
            return False


    # 로그인·푸시용 docker 환경 -전용 설정 폴더를 쓴다. 전역 자격 증명 저장소(Windows의 desktop)는 ECR 토큰이 길어 저장에 실패한다
    @staticmethod
    def services_build_docker_env(config_dir:Path|None=None) -> dict[str, str]:
        config_dir=config_dir or Build_Service.services_build_new_config_dir()
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.json").write_text('{"auths": {}}', encoding="utf-8")

        env=dict(os.environ)
        env["DOCKER_CONFIG"]=str(config_dir)

        # docker 는 credsStore 가 비어 있어도 PATH 에서 docker-credential-* 을 찾아 기본 저장소로 쓴다 - 이 명령들의 PATH 에서만 뺀다
        env["PATH"]=os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if p and not Build_Service.services_build_has_credential_helper(p))

        # 설정 폴더를 바꾸면 현재 context(desktop-linux 등)를 잃으므로 엔진 주소를 직접 넘긴다
        if not env.get("DOCKER_HOST"):
            try:
                lines=proc_run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=30).splitlines()
                if lines and lines[-1].strip():
                    env["DOCKER_HOST"]=lines[-1].strip()
            except Proc_Error:
                pass

        return env


    # ECR 로그인 정보 - (사용자 이름, 비밀번호, 레지스트리 주소). 토큰은 12시간이면 만료되니 매번 새로 받는다
    @staticmethod
    def services_build_ecr_credentials(session:boto3.Session) -> tuple[str, str, str]:
        auth=session.client("ecr").get_authorization_token()["authorizationData"][0]
        username, password=base64.b64decode(auth["authorizationToken"]).decode("utf-8").split(":", 1)

        return username, password, auth["proxyEndpoint"].removeprefix("https://")


    # ECR 로그인 - 토큰은 12시간이면 만료된다. 매번 새로 받는다 (기획서 06장)
    @staticmethod
    def services_build_login(session:boto3.Session, env:dict[str, str]|None=None) -> str:
        username, password, registry=Build_Service.services_build_ecr_credentials(session)

        # 비밀번호는 인자가 아니라 stdin으로 넘긴다 (프로세스 목록·로그에 남지 않게)
        try:
            proc_run(["docker", "login", "--username", username, "--password-stdin", registry],
                     timeout=60, stdin_text=password, env=env)
        except Proc_Error as e:
            # 실패 이유(출력)를 메시지에 남긴다 - 이것 없이는 원인을 알 수 없다
            raise Proc_Error(f"ECR 로그인 실패 :{e.output[-300:]}", e.output)

        return registry


    # 태그 붙여서 푸시 -> 배포에 쓸 이미지 주소
    @staticmethod
    def services_build_push(session:boto3.Session, image_tag:str, repository_name:str, version:str,
                            on_line:Callable[[str], None]|None=None) -> str:
        repository_uri=Build_Service.services_build_ensure_repository(session, repository_name)
        config_dir=Build_Service.services_build_new_config_dir()
        image_uri=f"{repository_uri}:{version}"

        # 로그인 정보가 평문으로 남는 폴더라 성공·실패와 관계없이 지운다
        try:
            env=Build_Service.services_build_docker_env(config_dir)
            Build_Service.services_build_login(session, env)
            proc_run(["docker", "tag", image_tag, image_uri], timeout=60, env=env)
            proc_run(["docker", "push", image_uri], timeout=1800, on_line=on_line, env=env)
        finally:
            shutil.rmtree(config_dir, ignore_errors=True)

        return image_uri


    # 빌드 출력이 "Docker 엔진에 연결 못 함"인지 - 이 경우 Dockerfile 을 고쳐도 소용없다
    @staticmethod
    def services_build_docker_unreachable(output:str) -> bool:
        return bool(DOCKER_UNREACHABLE.search(output or ""))


    # 올려 둔 이미지가 ECR 에 아직 있는지 - 수명 주기 규칙·손으로 지운 경우 배포 단계만 돌리면 작업이 이미지를 받지 못해 멈춘다 (2026-12-06 O4).
    # BatchGetImage 는 위임 역할에 이미 허락돼 있다. 없다고 확실할 때만 False, 알 수 없으면(권한·네트워크) True 로 예전처럼 진행한다
    @staticmethod
    def services_build_registry_has_image(session:boto3.Session, repository_name:str, tag:str) -> bool:
        try:
            result=session.client("ecr").batch_get_image(repositoryName=repository_name, imageIds=[{"imageTag": tag}])
        except ClientError as e:
            return e.response.get("Error", {}).get("Code") != "RepositoryNotFoundException"
        except BotoCoreError:
            return True

        if result.get("images"):
            return True

        codes={failure.get("failureCode") for failure in result.get("failures") or []}
        return "ImageNotFound" not in codes


    # 로컬에 해당 태그 이미지가 남아 있는지 - 이어하기에서 빌드를 건너뛸지 판단 (기획서 04장)
    @staticmethod
    def services_build_image_exists(image_tag:str) -> bool:
        try:
            proc_run(["docker", "image", "inspect", image_tag], timeout=30)
            return True
        except Proc_Error:
            return False


    # 로컬 이미지의 USER·ENTRYPOINT·CMD - 가려진 값이 있으면 망가진 시작 명령을 쓰지 않고 멈춘다
    @staticmethod
    def services_build_image_config(image_tag:str) -> dict:
        output=proc_run(["docker", "image", "inspect", "--format", IMAGE_CONFIG_FORMAT, image_tag], timeout=30)

        # 표준 오류의 경고 줄이 섞여 올 수 있다
        line=next((line for line in reversed(output.splitlines()) if line.startswith("{")), None)
        if line is None or MASK in line:
            raise ValueError("백엔드 이미지의 시작 명령을 읽을 수 없어요 - 명령에 비밀값을 직접 적지 말고 환경변수로 넣어 주세요")

        return json.loads(line)


    # 로컬 이미지 삭제 - 실패해도 무시
    @staticmethod
    def services_build_remove_local(image_tags:list[str]) -> None:
        for image_tag in image_tags:
            try:
                proc_run(["docker", "image", "rm", image_tag], timeout=60)
            except Exception:
                pass
