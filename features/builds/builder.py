import boto3
from pathlib import Path
from typing import Callable

from shared.settings import settings

from features.builds.remote import Remote_Builder
from features.builds.services import Build_Service

# 빌더 경계 - Docker 를 쓰는 일은 여기를 거친다. 지금은 이 서버의 Docker(local) 하나
# Build_Service 의 메서드는 호출할 때 찾는다 (미리 잡아 두지 않는다)


class Local_Builder:

    # 빌더 준비 - 이 서버의 Docker 는 따로 켤 것이 없다
    @staticmethod
    def services_builder_open(d_id:int, session:boto3.Session|None=None) -> None:
        return None


    # 빌더 정리 - 지울 것이 없고 여러 번 불러도 안전하다
    @staticmethod
    def services_builder_close(d_id:int) -> None:
        return None


    # 이 서버의 Docker 로 빌드
    @staticmethod
    def services_builder_build(d_id:int, app_path:Path, image_tag:str, support_level:str,
                               on_line:Callable[[str], None]|None=None, extra_instruction:str|None=None) -> str:
        return Build_Service.services_build_image(app_path, image_tag, support_level, on_line, extra_instruction=extra_instruction)


    # 빌더에 해당 태그 이미지가 남아 있는지
    @staticmethod
    def services_builder_image_exists(d_id:int, image_tag:str) -> bool:
        return Build_Service.services_build_image_exists(image_tag)


    # 빌더에 있는 이미지의 USER·ENTRYPOINT·CMD
    @staticmethod
    def services_builder_image_config(d_id:int, image_tag:str) -> dict:
        return Build_Service.services_build_image_config(image_tag)


    # 빌더의 이미지를 ECR 에 올리고 이미지 주소를 돌려준다
    @staticmethod
    def services_builder_push(d_id:int, session:boto3.Session, image_tag:str, repository_name:str, version:str,
                              on_line:Callable[[str], None]|None=None) -> str:
        return Build_Service.services_build_push(session, image_tag, repository_name, version, on_line)


    # 빌더의 이미지 삭제
    @staticmethod
    def services_builder_remove_local(d_id:int, image_tags:list[str]) -> None:
        Build_Service.services_build_remove_local(image_tags)


class Builder_Service:

    # 지금 설정이 원격 빌더(BUILDER=remote)인지 - 파이프라인이 서버 계정 세션을 넘길지 정할 때 쓴다
    @staticmethod
    def services_builder_is_remote() -> bool:
        return Remote_Builder.builder_is_remote()


    # 설정(BUILDER)에 맞는 빌더 - 모르는 값은 local 로 넘어가지 않고 멈춘다. remote 는 필요한 설정이 비면 빠진 이름을 알려 주며 멈춘다
    @staticmethod
    def services_builder_get() -> type[Local_Builder]|type[Remote_Builder]:
        name=settings.builder.strip().lower()
        if name in ("", "local"):
            return Local_Builder

        if name=="remote":
            required=(("BUILDER_BUCKET", settings.builder_bucket), ("BUILDER_LAUNCH_TEMPLATE_ID", settings.builder_launch_template_id),
                      ("BUILDER_JOB_ROLE_ARN", settings.builder_job_role_arn))
            missing=[env for env, value in required if not value.strip()]
            if missing:
                raise ValueError(f"BUILDER=remote 인데 .env 에 {', '.join(missing)} 값이 비어 있어요 - 서버 스택 출력값으로 채워 주세요")
            return Remote_Builder

        raise ValueError(f"BUILDER={settings.builder} 빌더는 아직 없어요 - .env 의 BUILDER 를 local 로 두거나 지워 주세요")
