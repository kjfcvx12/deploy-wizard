import uuid
import pytest

from features.explains.services import Explain_Service
from features.explains.scheme import Explain_Result
from features.explains import services as explains_module
from shared.llm import LLM_Unavailable

# 에러 시그니처 캐싱 (M5) - 규칙엔 안 걸리고 LLM으로 처음 해설한 에러만 캐시한다


def fail(*_a, **_kw):
    raise AssertionError("규칙에 걸렸으면 LLM을 부르면 안 된다")


@pytest.mark.asyncio
async def test_explain_rule_hit_never_calls_llm(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("pushing", "Unable to locate credentials")

    assert result.source == "rule"
    assert result.cached is False


@pytest.mark.asyncio
@pytest.mark.parametrize("error_msg", [
    "Traceback (most recent call last):\nKeyError: 'DATABASE_URL'",
    "Error: Missing required environment variable STRIPE_KEY",
    "ReferenceError: API_BASE is not defined",
])
async def test_explain_rule_missing_env_matches(monkeypatch, error_msg):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("deploying", error_msg)

    assert result.source == "rule"
    assert result.summary == "필요한 환경변수가 설정되지 않았습니다."


# 앱이 변수 때문에 죽어 헬스체크가 같이 실패해도 구체적인 환경변수 규칙이 이긴다
@pytest.mark.asyncio
async def test_explain_rule_missing_env_wins_over_health_check(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("deploying", "Target.FailedHealthChecks", "KeyError: 'DATABASE_URL'")

    assert result.summary == "필요한 환경변수가 설정되지 않았습니다."


# 소문자 이름이나 일반 문구는 환경변수 규칙에 걸리지 않는다
@pytest.mark.asyncio
async def test_explain_rule_missing_env_ignores_lowercase(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("deploying", "ReferenceError: x is not defined, Target.FailedHealthChecks")

    assert result.summary == "헬스체크에 실패했습니다."


@pytest.mark.asyncio
async def test_explain_llm_result_is_cached(monkeypatch):
    calls=[]
    error_msg=f"unmapped weird build error {uuid.uuid4()}"

    async def fake_parse(system, prompt, scheme):
        calls.append(prompt)
        return Explain_Result(summary="처음 보는 에러입니다.", cause="원인", actions=["조치"])

    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fake_parse))

    first=await Explain_Service.services_explain_error("building", error_msg)
    second=await Explain_Service.services_explain_error("building", error_msg)

    assert len(calls) == 1
    assert first.source == "llm" and first.cached is False
    assert second.source == "llm" and second.cached is True
    assert second.summary == "처음 보는 에러입니다."


@pytest.mark.asyncio
async def test_explain_llm_unavailable_is_not_cached(monkeypatch):
    calls=[]
    error_msg=f"unmapped and llm down {uuid.uuid4()}"

    async def fake_parse(system, prompt, scheme):
        calls.append(prompt)
        raise LLM_Unavailable("LLM_ENABLED=false")

    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fake_parse))

    first=await Explain_Service.services_explain_error("building", error_msg)
    second=await Explain_Service.services_explain_error("building", error_msg)

    assert len(calls) == 2
    assert first.source == "none" and second.source == "none"


# Docker 엔진에 못 닿는 오류 - 윈도 named pipe 메시지와 리눅스 소켓 메시지 둘 다 같은 해설로 간다
@pytest.mark.asyncio
@pytest.mark.parametrize("error_msg", [
    "ERROR: failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.",
    "ERROR: Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
    "error during connect: Get http://%2F%2F.%2Fpipe%2Fdocker_engine/v1.24/info",
])
async def test_explain_rule_docker_unreachable_matches(monkeypatch, error_msg):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("building", error_msg)

    assert result.source == "rule"
    assert result.summary == "Docker가 실행 중이 아닙니다."


# 앱이 켜지자마자 죽어 Express 가 되돌릴 버전도 없이 실패한 경우 (2026-12-06 장애 시험 D2·D4) - 일반 배포 실패 안내가 아니라 앱 로그를 보라고 한다
@pytest.mark.asyncio
@pytest.mark.parametrize("error_msg, log_tail", [
    ("배포 실패 (ROLLBACK_FAILED) :No rollback candidate was found to run the rollback.",
     "Error: boom\n    at Object.<anonymous> (/app/server.js:2:7)"),
    ("배포 실패 (STOPPED) :Essential container in task exited", ""),
    ("배포 실패 (ROLLBACK_SUCCESSFUL) :ECS deployment circuit breaker: tasks failed to start.", ""),
])
async def test_explain_rule_app_crash_on_start(monkeypatch, error_msg, log_tail):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("deploying", error_msg, log_tail)

    assert result.source == "rule"
    assert result.summary == "앱이 켜지자마자 종료되어 배포하지 못했습니다."


# 배포 단계 실패의 로그 꼬리는 앱이 직접 쓴 글이다 - 앱이 쓴 AccessDenied 때문에 AWS 권한 문제로 해설하면 안 된다 (코드 검토 2026-12-06)
@pytest.mark.asyncio
async def test_explain_deploying_prefers_error_message_over_app_log():
    result=await Explain_Service.services_explain_error(
        "deploying",
        "배포 실패 (ROLLBACK_FAILED) :No rollback candidate was found to run the rollback.",
        "Error: AccessDenied: User is not authorized to perform s3:GetObject\n    at Object.<anonymous> (/app/server.js:2:7)")

    assert result.source == "rule"
    assert result.summary == "앱이 켜지자마자 종료되어 배포하지 못했습니다."



# M7 RDS - provisioning_db 단계 실패는 LLM 없이 규칙으로 한국어 해설 (원인·조치 포함)
@pytest.mark.asyncio
@pytest.mark.parametrize("error_msg,summary,must_have", [
    ("연결된 AWS 계정에 DB를 만들 권한이 없어요. 계정 화면에서 [스택 업데이트]를 눌러 권한을 새로 받아 주세요", "DB를 만들 권한이 없습니다.", "스택 업데이트"),
    ("AWS 계정의 한도(DB 개수·저장 공간·보안그룹 등)에 걸렸어요. 쓰지 않는 DB나 보안그룹을 정리하거나 AWS에 한도 상향을 요청해 주세요", "AWS 계정의 한도에 걸렸습니다.", "한도 상향"),
    ("기본 VPC에 서로 다른 가용 영역의 서브넷이 2개 이상 있어야 해요", "DB를 놓을 네트워크가 없습니다.", "기본 VPC"),
    ("기본 VPC에 서로 다른 가용 영역의 서브넷이 2개 이상 있어야 해요. 이 계정에는 기본 VPC가 없어요", "DB를 놓을 네트워크가 없습니다.", "기본 VPC"),
    ("DB 준비 중 AWS 오류 :InternalFailure boom", "DB를 준비하지 못했습니다.", "RDS"),
])
async def test_explain_provisioning_db_rules_never_call_llm(monkeypatch, error_msg, summary, must_have):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("provisioning_db", error_msg)

    assert result.source == "rule"
    assert result.summary == summary
    assert must_have in result.cause + " ".join(result.actions)


@pytest.mark.asyncio
async def test_explain_provisioning_db_rules_do_not_leak_to_other_steps(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(lambda *a, **kw: (_ for _ in ()).throw(LLM_Unavailable("off"))))

    result=await Explain_Service.services_explain_error("building", "DB 준비 중 AWS 오류 :InternalFailure")

    assert result.source == "none"


# 메시지가 빈 예외(str(e) == "")도 DB 준비 단계에서는 규칙으로 해설한다
@pytest.mark.asyncio
async def test_explain_provisioning_db_empty_message_still_gets_rule(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))

    result=await Explain_Service.services_explain_error("provisioning_db", "")

    assert result.source == "rule"
    assert result.summary == "DB를 준비하지 못했습니다."



# 함께 배포의 화면 빌드 실패는 npm 규칙보다 먼저 걸린다 (M8)
def test_explain_rule_front_build_failure():
    result=Explain_Service.services_explain_by_rule("화면 빌드에 실패했어요 … npm ERR!")

    assert result.summary == "화면(프론트) 빌드가 실패했습니다."
    # 함께 배포는 화면 빌드 실패 뒤 [다시 배포]가 새 커밋을 받는다
    assert "[다시 배포]" in result.actions[-1] and "새 커밋" in result.actions[-1]


# 새 AWS 계정에는 ECS 서비스 연결 역할이 아직 없다 (2026-12-15 두 번째 계정 첫 배포) - 1분 기다리라는 안내가 아니라 역할을 만들라고 한다
@pytest.mark.asyncio
async def test_explain_rule_missing_ecs_service_linked_role(monkeypatch):
    monkeypatch.setattr(explains_module.LLM_Client, "llm_parse", staticmethod(fail))
    error_msg="An error occurred (InvalidParameterException) when calling the CreateExpressGatewayService operation: Unable to assume the service linked role. Please verify that the ECS service linked role exists."

    result=await Explain_Service.services_explain_error("deploying", error_msg)

    assert result.source == "rule"
    assert "서비스 연결 역할" in result.summary
    assert any("create-service-linked-role" in action for action in result.actions)


# 연결한 계정의 위임 역할로 전환이 거부되면 IAM 권한 부족이 아니라 연결(스택·신뢰 계정·ExternalId) 문제로 해설한다 (연결 회수 시험, 2026-12-21)
def test_assume_denied_on_delegated_role_points_to_the_stack():
    text=("An error occurred (AccessDenied) when calling the AssumeRole operation: User: arn:aws:iam::014936669480:user/x "
          "is not authorized to perform: sts:AssumeRole on resource: arn:aws:iam::051323263116:role/DeployWizardCrossAccountRole")
    result=Explain_Service.services_explain_by_rule(text)

    assert result is not None
    assert "역할을 더 이상 쓸 수 없습니다" in result.summary
    assert any("deploy-wizard 스택" in action for action in result.actions)
    assert "ecs:CreateExpressGatewayService" not in " ".join(result.actions)


# 같은 거부라도 다른 역할이면 지금처럼 일반 권한 부족 해설
def test_assume_denied_on_other_role_stays_generic():
    text="AccessDenied: User is not authorized to perform: sts:AssumeRole on resource: arn:aws:iam::051323263116:role/SomethingElse"
    result=Explain_Service.services_explain_by_rule(text)

    assert result is not None and "권한이 부족" in result.summary
