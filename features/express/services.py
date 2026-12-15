import time
import logging
from datetime import datetime, timedelta
import boto3
from botocore.exceptions import ClientError, BotoCoreError
from typing import Callable

from shared.settings import settings
from shared.specs import specs_env_pair, specs_env_set

from features.express.scheme import Express_Status, Express_Resource

# ECS Express Mode 호출 (M1)
# 파라미터는 설치된 botocore 서비스 모델(1.43.98)과 공식 시작 안내서로 대조했다 (기획서 06장 "AI의 허구 API")
#   create_express_gateway_service / describe_... / update_... / delete_...
# 모든 함수는 session을 첫 인자로 받는다 (기획서 03장 설계 제약)

logger=logging.getLogger(__name__)

# 새 계정에 없을 수 있는 서비스 연결 역할의 서비스 이름 - ECS(Express 서비스), 로드밸런서, 오토스케일링 (2026-12-15 두 번째 계정 첫 배포에서 ECS 쪽이 없어 실패)
ECS_SERVICE_LINKED_ROLE_SERVICES=("ecs.amazonaws.com", "elasticloadbalancing.amazonaws.com", "ecs.application-autoscaling.amazonaws.com")

DEPLOY_DONE={"SUCCESSFUL"}
DEPLOY_FAILED={"STOPPED", "ROLLBACK_SUCCESSFUL", "ROLLBACK_FAILED"}
# scalingTarget 에 들어가는 항목 - 4개가 다 있을 때만 보낸다
SCALING_KEYS=("minTaskCount", "maxTaskCount", "autoScalingMetric", "autoScalingTargetValue")
# 이 PC 시계가 AWS 보다 빠를 수 있다 - 2026-12-06 실제로 2초 차이
DEPLOY_SINCE_SKEW_SECONDS=10
# 경보가 꺼진 것으로 보는 상태 - INSUFFICIENT_DATA 는 아직 판단할 데이터가 없다는 뜻이라 막지 않는다
ALARM_CLEAR_STATES={"OK", "INSUFFICIENT_DATA"}
# 태그 목록에서 DB 쪽 자원인 종류 - 정리 스크립트가 지우는 차례(DB 인스턴스 -> 스냅샷·서브넷 그룹·보안그룹 -> 비밀)와 같은 순서
DATABASE_KINDS=("rds_instance", "rds_snapshot", "rds_subnet_group", "security_group", "secret")


class Express_Error(Exception):
    pass


class Express_Service:

    # 필수 역할 확인 - 없으면 어떻게 만드는지 알려준다
    @staticmethod
    def services_express_check_roles() -> tuple[str, str]:
        if not settings.ecs_execution_role_arn or not settings.ecs_infrastructure_role_arn:
            raise Express_Error(
                ".env에 ECS_EXECUTION_ROLE_ARN, ECS_INFRASTRUCTURE_ROLE_ARN 이 필요합니다. "
                "scripts/setup_roles.py 를 한 번 실행하면 만들어 줍니다."
            )
        return settings.ecs_execution_role_arn, settings.ecs_infrastructure_role_arn


    # 서비스를 만들기 전에 서비스 연결 역할을 만들어 둔다 - 이미 있으면 AWS 가 "이미 있음"으로 거절하니 넘어간다. 권한이 없는 옛 템플릿이나 예상 못 한 오류도 배포를 막지 않는다 (만든 역할 이름만 돌려준다)
    @staticmethod
    def services_express_ensure_service_linked_roles(session:boto3.Session) -> list[str]:
        created=[]

        # 클라이언트를 못 만들어도 배포를 막지 않는다 (최선 노력)
        try:
            iam=session.client("iam")
        except Exception as e:
            logger.warning("IAM 클라이언트를 만들지 못해 서비스 연결 역할 확인을 건너뜁니다: %s", type(e).__name__)
            return created

        for service_name in ECS_SERVICE_LINKED_ROLE_SERVICES:
            try:
                result=iam.create_service_linked_role(AWSServiceName=service_name)
                created.append(result["Role"]["RoleName"])

            except ClientError as e:
                code=e.response.get("Error", {}).get("Code", "")
                # 이미 있는 역할 - 정상
                if code == "InvalidInput" and "has been taken" in str(e):
                    continue
                logger.warning("서비스 연결 역할(%s)을 만들지 못했습니다: %s", service_name, code)

            except BotoCoreError as e:
                logger.warning("서비스 연결 역할(%s)을 만들지 못했습니다: %s", service_name, type(e).__name__)

        return created


    # 서비스 생성 - role_arns 는 연결된 사용자 계정(M6)에 배포할 때만 넘긴다. 없으면 .env 의 개발 계정 역할
    # cpu·memory 는 인자 > .env 값(둘 다 있고 프리셋 쌍일 때만) > 보내지 않음. scaling 은 SCALING_KEYS 4개가 모두 있을 때만 scalingTarget 으로 보낸다 (처음 만들 때만 - 갱신은 사양을 바꾸지 않는다)
    # secrets 는 {변수 이름: 비밀 참조(valueFrom)} - 값이 아니라 참조만 보낸다. network 는 networkConfiguration 그대로 (비었으면 보내지 않아 Express 기본값)
    @staticmethod
    def services_express_create(session:boto3.Session, service_name:str, image_uri:str, port:int,
                                health_check_path:str="/", environment:dict[str, str]|None=None,
                                role_arns:tuple[str, str]|None=None,
                                on_progress:Callable[[str], None]|None=None,
                                cpu:str|None=None, memory:str|None=None, scaling:dict|None=None,
                                secrets:dict[str, str]|None=None, network:dict|None=None) -> Express_Status:
        execution_role_arn, infrastructure_role_arn=role_arns or Express_Service.services_express_check_roles()
        ecs=session.client("ecs")

        primary_container={"image": image_uri, "containerPort": port}
        if environment:
            primary_container["environment"]=[{"name": k, "value": v} for k, v in environment.items()]
        if secrets:
            primary_container["secrets"]=[{"name": k, "valueFrom": v} for k, v in secrets.items()]

        params={
            "executionRoleArn": execution_role_arn,
            "infrastructureRoleArn": infrastructure_role_arn,
            "serviceName": service_name,
            "healthCheckPath": health_check_path,
            "primaryContainer": primary_container,
            "tags": settings.managed_tags,
        }

        if network:
            params["networkConfiguration"]=network

        # 배포별 사양이 없을 때만 .env 를 본다 - 비용 추정(Pricing_Service.services_pricing_default_spec)과 같은 규칙. 쌍이 틀렸으면 무시하고 경고
        if not cpu and not memory:
            env_pair=specs_env_pair()
            if env_pair is not None:
                cpu, memory=env_pair
            elif specs_env_set():
                logger.warning(".env 의 ECS_CPU/ECS_MEMORY 가 둘 다 있고 정해진 사양 조합이어야 쓸 수 있어 무시합니다 (AWS 기본 사양으로 만듭니다)")

        if cpu:
            params["cpu"]=cpu
        if memory:
            params["memory"]=memory

        if scaling and all(scaling.get(key) is not None for key in SCALING_KEYS):
            params["scalingTarget"]={key: scaling[key] for key in SCALING_KEYS}

        # 멈춤·삭제 직후에는 같은 이름의 옛 서비스가 DRAINING 이라 만들 수 없다 - 끝날 때까지 기다렸다가 다시 만든다 (2026-11-15 실제 확인)
        deadline=time.monotonic() + settings.deploy_timeout
        announced=False

        while True:
            try:
                result=ecs.create_express_gateway_service(**params)
                break

            except ClientError as e:
                if "still Draining" not in str(e) or time.monotonic() >= deadline:
                    raise

                if on_progress and not announced:
                    on_progress("같은 이름의 이전 서비스가 아직 정리 중입니다. 끝날 때까지 기다립니다")
                    announced=True

                time.sleep(settings.deploy_poll_seconds)

        return Express_Service.services_express_to_status(result["service"])


    # 새 이미지로 재배포 - primaryContainer 를 통째로 바꾸므로 환경변수와 비밀 참조도 매번 다시 보낸다
    @staticmethod
    def services_express_update(session:boto3.Session, service_arn:str, image_uri:str, port:int,
                                health_check_path:str="/", environment:dict[str, str]|None=None,
                                secrets:dict[str, str]|None=None) -> None:
        ecs=session.client("ecs")

        primary_container={"image": image_uri, "containerPort": port}
        if environment:
            primary_container["environment"]=[{"name": k, "value": v} for k, v in environment.items()]
        if secrets:
            primary_container["secrets"]=[{"name": k, "valueFrom": v} for k, v in secrets.items()]

        ecs.update_express_gateway_service(
            serviceArn=service_arn,
            healthCheckPath=health_check_path,
            primaryContainer=primary_container,
        )


    # 현재 상태 조회 - 서비스 상태 + 최신 배포 상태 + 주소
    @staticmethod
    def services_express_describe(session:boto3.Session, service_arn:str) -> Express_Status:
        ecs=session.client("ecs")

        result=ecs.describe_express_gateway_service(serviceArn=service_arn)
        status=Express_Service.services_express_to_status(result["service"])

        try:
            deployments=ecs.list_service_deployments(service=service_arn, maxResults=1)["serviceDeployments"]
            if deployments:
                detail=ecs.describe_service_deployments(
                    serviceDeploymentArns=[deployments[0]["serviceDeploymentArn"]]
                )["serviceDeployments"]
                if detail:
                    status.deployment_status=detail[0].get("status")
                    status.deployment_reason=detail[0].get("statusReason")
                    status.lifecycle_stage=detail[0].get("lifecycleStage")
                    status.deployment_created_at=detail[0].get("createdAt")

        except ecs.exceptions.ClientError:
            # 생성 직후에는 배포 기록이 아직 없을 수 있다
            pass

        return status


    # 작업이 쓰는 보안그룹 - describe 응답의 activeConfigurations[].networkConfiguration.securityGroups 합집합 (순서 유지, 중복 없음). 못 읽으면 빈 목록
    # 응답에 이 값이 실제로 채워져 오는지는 아직 확인 전이다 (docs/aws-notes.md M7)
    @staticmethod
    def services_express_task_security_groups(session:boto3.Session, service_arn:str) -> list[str]:
        try:
            service=session.client("ecs").describe_express_gateway_service(serviceArn=service_arn).get("service") or {}
        except (ClientError, BotoCoreError) as e:
            logger.warning("작업 보안그룹 읽기 실패, 빈 목록으로 본다 (%s) :%s", service_arn, e)
            return []

        groups=[]
        for config in service.get("activeConfigurations") or []:
            for group in (config.get("networkConfiguration") or {}).get("securityGroups") or []:
                if group not in groups:
                    groups.append(group)
        return groups


    # 응답 -> Express_Status
    @staticmethod
    def services_express_to_status(service:dict) -> Express_Status:
        endpoint=None
        for config in service.get("activeConfigurations") or []:
            for ingress in config.get("ingressPaths") or []:
                if ingress.get("accessType") == "PUBLIC" and ingress.get("endpoint"):
                    endpoint=ingress["endpoint"]

        if endpoint and not endpoint.startswith("http"):
            endpoint=f"https://{endpoint}"

        state=service.get("status") or {}

        return Express_Status(
            service_arn=service["serviceArn"],
            service_name=service.get("serviceName"),
            status_code=state.get("statusCode"),
            status_reason=state.get("statusReason"),
            endpoint=endpoint,
        )


    # 배포가 끝날 때까지 폴링 - 진행 상황은 on_progress로 알린다
    # since 를 주면 그 뒤에 생긴 배포만 본다. 갱신 직후 몇 초는 직전 배포(이미 SUCCESSFUL)가 최신으로 나오기 때문 (2026-12-06 실제 확인)
    @staticmethod
    def services_express_wait(session:boto3.Session, service_arn:str,
                              on_progress:Callable[[str], None]|None=None,
                              since:datetime|None=None) -> Express_Status:
        deadline=time.monotonic() + settings.deploy_timeout
        last_message=None

        while time.monotonic() < deadline:
            status=Express_Service.services_express_describe(session, service_arn)
            # 아직 이번 배포가 목록에 안 나왔다 - 끝난 것도 실패한 것도 아니다
            not_started=since is not None and (status.deployment_created_at is None
                                              or status.deployment_created_at < since - timedelta(seconds=DEPLOY_SINCE_SKEW_SECONDS))

            message=" / ".join(filter(None, [
                f"서비스 {status.status_code}",
                "배포 시작 대기" if not_started else None,
                f"배포 {status.deployment_status}" if status.deployment_status and not not_started else None,
                status.lifecycle_stage if not not_started else None,
            ]))
            if on_progress and message != last_message:
                on_progress(message)
                last_message=message

            if not not_started and status.deployment_status in DEPLOY_DONE and status.endpoint:
                return status

            if not not_started and status.deployment_status in DEPLOY_FAILED:
                raise Express_Error(
                    f"배포 실패 ({status.deployment_status}) :{status.deployment_reason or status.status_reason or '사유 없음'}"
                )

            if status.status_code == "INACTIVE":
                raise Express_Error(f"서비스가 비활성 상태입니다 :{status.status_reason or '사유 없음'}")

            time.sleep(settings.deploy_poll_seconds)

        raise Express_Error(f"배포 대기 시간 초과 ({settings.deploy_timeout}초)")


    # Express 배포 경보(RollbackAlarm) 상태 - ALARM / OK / None(모름). 읽기만 한다, 경보·배포 설정은 바꾸지 않는다
    # 템플릿 v4 이하 계정은 cloudwatch:DescribeAlarms 가 없어 AccessDenied - None 을 돌려 복구가 예전처럼 진행되게 한다
    @staticmethod
    def services_express_rollback_alarm_state(session:boto3.Session, service_arn:str) -> str | None:
        # service/<클러스터>/<이름> - 클러스터가 없는 옛 형식은 확인하지 않는다 (services_express_drop_gone 과 같은 방식)
        parts=service_arn.split(":service/", 1)[-1].split("/")
        if len(parts) < 2:
            return None

        try:
            described=session.client("ecs").describe_services(cluster=parts[0], services=[service_arn])
            services=described.get("services") or []
            if not services:
                return None

            # Express Mode 가 만든 경보 이름이 배포 설정에 걸려 있다 (2026-12-06 실제 확인)
            alarm_names=((services[0].get("deploymentConfiguration") or {}).get("alarms") or {}).get("alarmNames") or []
            if not alarm_names:
                return None

            # 지표 수식 경보도 MetricAlarms 에 들어온다 (2026-12-06 실제 확인)
            alarms=session.client("cloudwatch").describe_alarms(AlarmNames=list(alarm_names)).get("MetricAlarms") or []

        except (ClientError, BotoCoreError) as e:
            logger.warning("배포 경보 상태 확인 실패, 모르는 것으로 본다 (%s) :%s", service_arn, e)
            return None

        states=[alarm.get("StateValue") for alarm in alarms]
        if "ALARM" in states:
            return "ALARM"
        if states and all(state in ALARM_CLEAR_STATES for state in states):
            return "OK"
        return None


    # 앱 컨테이너 로그 꼬리 - 가장 최근에 뜬 작업 스트림의 마지막 limit 줄(오래된 것부터). 읽기만 한다, 못 읽으면 빈 목록
    # 로그 위치는 activeConfigurations[0].primaryContainer.awsLogsConfiguration.logGroup, 스트림은 ecs/Main/<작업 id> (2026-12-06 실제 확인)
    @staticmethod
    def services_express_app_log_tail(session:boto3.Session, service_arn:str, limit:int=30) -> list[str]:
        try:
            service=session.client("ecs").describe_express_gateway_service(serviceArn=service_arn).get("service") or {}
            configs=service.get("activeConfigurations") or []
            logs_config=((configs[0].get("primaryContainer") or {}).get("awsLogsConfiguration") or {}) if configs else {}
            log_group=logs_config.get("logGroup")
            if not log_group:
                return []

            logs=session.client("logs")
            streams=logs.describe_log_streams(logGroupName=log_group, orderBy="LastEventTime",
                                              descending=True, limit=5).get("logStreams") or []
            if not streams:
                return []

            # 가장 나중에 만들어진 스트림 = 가장 최근에 뜬 작업. 실패한 재배포에서는 옛 작업이 아직 로그를 쓰고 있어 마지막 기록 순이 맞지 않다
            newest=max(streams, key=lambda stream: stream.get("creationTime") or 0)
            events=logs.get_log_events(logGroupName=log_group, logStreamName=newest["logStreamName"],
                                       limit=limit, startFromHead=False).get("events") or []

        except (ClientError, BotoCoreError) as e:
            logger.warning("앱 로그 읽기 실패, 건너뛴다 (%s) :%s", service_arn, e)
            return []

        return [(event.get("message") or "").rstrip() for event in events]


    # 서비스 삭제 - 반드시 사용자가 요청했을 때만 부른다 (기획서 03장)
    @staticmethod
    def services_express_delete(session:boto3.Session, service_arn:str) -> None:
        ecs=session.client("ecs")
        ecs.delete_express_gateway_service(serviceArn=service_arn)


    # 태그 API 가 돌려준 ARN 의 종류 - 모르는 것은 None (엉뚱한 지우기 경로로 가지 않게 목록에서 뺀다). 이름은 정리 스크립트가 호출 인자로 쓴다
    # RDS·비밀·보안그룹의 필터 문자열은 ARN 에 들어 있는 서비스·종류 그대로다 (rds:db·rds:snapshot·rds:subgrp·secretsmanager:secret·ec2:security-group)
    @staticmethod
    def services_express_resource_of(arn:str) -> Express_Resource | None:
        parts=arn.split(":", 5)
        if len(parts) < 6:
            return None
        service, rest=parts[2], parts[5]

        if service == "ecs":
            return Express_Resource(kind="ecs_service", arn=arn, name=arn.split("/", 1)[-1])
        if service == "ecr":
            return Express_Resource(kind="ecr_repository", arn=arn, name=arn.split("/", 1)[-1])
        if service == "rds":
            kind, _, name=rest.partition(":")
            # 자동 스냅샷(이름이 rds: 로 시작)은 우리가 만든 것도 지울 수 있는 것도 아니다
            if kind == "db" and name:
                return Express_Resource(kind="rds_instance", arn=arn, name=name)
            if kind == "snapshot" and name and not name.startswith("rds:"):
                return Express_Resource(kind="rds_snapshot", arn=arn, name=name)
            if kind == "subgrp" and name:
                return Express_Resource(kind="rds_subnet_group", arn=arn, name=name)
            return None
        if service == "secretsmanager" and rest.startswith("secret:"):
            # 비밀 ARN 은 이름 뒤에 AWS 가 "-" 와 6글자를 붙인다
            name=rest[len("secret:"):]
            if len(name) > 7 and name[-7] == "-":
                name=name[:-7]
            return Express_Resource(kind="secret", arn=arn, name=name)
        if service == "ec2" and rest.startswith("security-group/"):
            return Express_Resource(kind="security_group", arn=arn, name=rest.split("/", 1)[1])
        return None


    # 화면·로그에 보일 한 줄 - 비밀은 ARN 대신 이름만 (ARN 은 비밀 이름을 그대로 담고 있어 출력에 남기지 않는다), 나머지는 ARN
    @staticmethod
    def services_express_resource_label(resource:Express_Resource) -> str:
        return f"[{resource.kind}] {resource.name if resource.kind == 'secret' else resource.arn}"


    # 우리 태그가 붙은 리소스 찾기 - 정리 스크립트용 (기획서 05장). ECS 서비스·ECR 저장소에 더해 DB 자원(RDS 인스턴스·스냅샷·서브넷 그룹, 비밀, 보안그룹)도 본다
    @staticmethod
    def services_express_list_managed(session:boto3.Session) -> list[Express_Resource]:
        tagging=session.client("resourcegroupstaggingapi")
        resources=[]

        paginator=tagging.get_paginator("get_resources")
        pages=paginator.paginate(
            TagFilters=[{"Key": settings.managed_tag_key, "Values": [settings.managed_tag_value]}],
            ResourceTypeFilters=["ecs:service", "ecr:repository", "rds:db", "rds:snapshot", "rds:subgrp", "secretsmanager:secret", "ec2:security-group"],
        )

        for page in pages:
            for item in page["ResourceTagMappingList"]:
                # CloudFormation 스택이 만든 리소스(운영 서버 스택 등)는 우리 배포 리소스가 아니다 - 정리 대상에서 뺀다
                if any(tag.get("Key") == "aws:cloudformation:stack-name" for tag in item.get("Tags", [])):
                    continue
                resource=Express_Service.services_express_resource_of(item["ResourceARN"])
                if resource is not None:
                    resources.append(resource)

        return Express_Service.services_express_drop_gone(session, resources)


    # 삭제가 끝난(INACTIVE)·이미 없는(MISSING) 서비스는 목록에서 뺀다 - 태그 API 는 이런 서비스도 계속 돌려준다
    @staticmethod
    def services_express_drop_gone(session:boto3.Session, resources:list[Express_Resource]) -> list[Express_Resource]:
        gone=set()
        by_cluster:dict[str, list[str]]={}

        for resource in resources:
            if resource.kind != "ecs_service":
                continue
            # service/<클러스터>/<이름> - 클러스터가 없는 옛 형식은 확인하지 않고 남긴다
            parts=resource.arn.split(":service/", 1)[-1].split("/")
            if len(parts) < 2:
                continue
            by_cluster.setdefault(parts[0], []).append(resource.arn)

        if not by_cluster:
            return resources

        ecs=session.client("ecs")
        for cluster, arns in by_cluster.items():
            # describe_services 는 한 번에 10개까지
            for start in range(0, len(arns), 10):
                batch=arns[start:start + 10]
                try:
                    described=ecs.describe_services(cluster=cluster, services=batch)
                except ClientError as e:
                    # 상태를 모르면 남겨 둔다 - 지우지 못하는 쪽이 안전하다
                    logger.warning("서비스 상태 확인 실패, 목록에 그대로 둔다 (%s) :%s", cluster, e)
                    continue

                for service in described.get("services") or []:
                    if service.get("status") == "INACTIVE":
                        gone.add(service["serviceArn"])
                for failure in described.get("failures") or []:
                    if failure.get("reason") == "MISSING":
                        gone.add(failure["arn"])

        return [resource for resource in resources if resource.arn not in gone]


    # ECR 리포지토리 삭제 (이미지 포함)
    @staticmethod
    def services_express_delete_repository(session:boto3.Session, repository_name:str) -> None:
        ecr=session.client("ecr")
        ecr.delete_repository(repositoryName=repository_name, force=True)
