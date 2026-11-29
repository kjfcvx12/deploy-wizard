import logging
import os
import time
import anthropic
from pydantic import BaseModel, ValidationError
from typing import Callable, TypeVar

from shared.settings import settings
from shared.masking import mask_text

# LLM은 "빈칸 채우기"로만 쓴다 (기획서 02장)
# 출력은 항상 pydantic 스키마로 고정하고, 자유 서술을 그대로 실행하지 않는다
# 제공자는 anthropic(Claude)·gemini(Google). LLM_PROVIDER 순서대로 시도하고 앞이 안 되면 다음으로 넘어간다 (docs/llm-notes.md)

T=TypeVar("T", bound=BaseModel)

logger=logging.getLogger("wizard.llm")

# 한 번 실패한 제공자를 다시 두드리지 않는 시간(초) - 인증·한도 문제는 바로 풀리지 않는다
COOLDOWN_SECONDS=60
# 이 종류로 실패하면 쿨다운에 넣는다
COOLDOWN_KINDS={"auth", "rate_limit", "setup"}
# 제공자가 안전 문제로 답을 안 낸 경우 (Gemini finish_reason / prompt_feedback.block_reason)
GEMINI_REFUSAL_REASONS={"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY", "MODEL_ARMOR", "JAILBREAK", "OTHER"}
GEMINI_TIMEOUT_MS=120_000
MAX_OUTPUT_TOKENS=16000


# LLM을 쓸 수 없을 때 (꺼짐·인증 없음·거절) -> 호출한 쪽에서 규칙 기반으로 넘어간다
# kind: disabled | auth | rate_limit | server | connection | refusal | truncated | invalid | setup | error (로그·쿨다운 판단용)
class LLM_Unavailable(Exception):
    def __init__(self, message:str="", kind:str="error", provider:str|None=None):
        super().__init__(message)
        self.kind=kind
        self.provider=provider


# 제공자 이름만 로그에 남긴다 - 프롬프트·키는 절대 남기지 않는다
def llm_redact(text:str, *secrets:str|None) -> str:
    result=mask_text(text)
    for secret in secrets:
        if secret and len(secret) >= 8:
            result=result.replace(secret, "****")

    return result


# Gemini 키 - .env(또는 같은 이름의 환경변수)의 GEMINI_API_KEY > GOOGLE_API_KEY 환경변수. 값은 SDK 에 직접 넘기므로 이 순서가 우선순위다
def llm_gemini_key() -> str | None:
    return settings.gemini_api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None


# 키가 어디서 오는지 위치만 알려준다 (값은 절대 아님) - 'env'(환경변수) | 'dotenv'(.env) | None
def llm_gemini_key_source() -> str | None:
    if settings.gemini_api_key:
        return "environment" if os.environ.get("GEMINI_API_KEY") else "dotenv"

    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "environment"

    return None


# Anthropic 키 - 설정(.env)에 있으면 그것을 SDK 에 넘기고, 없으면 SDK 가 직접 찾는다 (프로파일 로그인은 여기서 확인할 수 없다)
def llm_anthropic_key_source() -> str | None:
    if settings.anthropic_api_key:
        return "environment" if os.environ.get("ANTHROPIC_API_KEY") else "dotenv"

    if os.environ.get("ANTHROPIC_API_KEY"):
        return "environment"

    return None


# 두 제공자에 똑같이 들어가는 프롬프트 - 비밀 마스킹은 여기서 한 번만 (Hard rule 6)
def llm_prompt_build(prompt:str) -> str:
    return mask_text(prompt)


# 응답이 pydantic 스키마에 맞는지 다시 확인한다 - 틀리면 다음 제공자로 넘어가게 invalid
def llm_validate(scheme:type[T], value, provider:str) -> T:
    try:
        if isinstance(value, BaseModel):
            return scheme.model_validate(value.model_dump())

        if isinstance(value, (dict, list)):
            return scheme.model_validate(value)

        return scheme.model_validate_json(value)

    except (ValidationError, ValueError) as e:
        raise LLM_Unavailable(f"LLM 응답이 스키마와 맞지 않습니다 :{llm_redact(str(e))[:300]}", kind="invalid", provider=provider)


class LLM_Client:
    client:anthropic.AsyncAnthropic|None=None
    gemini_client=None

    # 마지막으로 답한 제공자·모델 (이름만) - 호출한 쪽이 로그에 쓸 수 있다. 실패하면 None
    last_provider:str|None=None
    last_model:str|None=None

    # 쿨다운 상태 (프로세스 안) - 제공자 이름 -> 다시 시도해도 되는 시각
    cooldown_until:dict[str, float]={}
    warned:set[str]=set()
    # 시험에서 바꿀 수 있는 시계
    clock:Callable[[], float]=time.monotonic

    # 시험·재설정용 - 클라이언트·쿨다운·경고 기록을 비운다
    @staticmethod
    def llm_reset_state() -> None:
        LLM_Client.client=None
        LLM_Client.gemini_client=None
        LLM_Client.last_provider=None
        LLM_Client.last_model=None
        LLM_Client.cooldown_until={}
        LLM_Client.warned=set()


    # 프로세스당 한 번만 경고를 남긴다 (키 값은 쓰지 않는다)
    @staticmethod
    def llm_warn_once(code:str, message:str) -> None:
        if code in LLM_Client.warned:
            return

        LLM_Client.warned.add(code)
        logger.warning(message)


    # Anthropic 클라이언트는 처음 쓸 때 한 번만 만든다
    @staticmethod
    def llm_get_client() -> anthropic.AsyncAnthropic:
        if not settings.llm_enabled:
            raise LLM_Unavailable("LLM_ENABLED=false", kind="disabled")

        if LLM_Client.client is None:
            # .env 에 키가 있으면 직접 넘기고, 없으면 SDK 가 환경에서 찾는다
            LLM_Client.client=anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key) if settings.anthropic_api_key else anthropic.AsyncAnthropic()

        return LLM_Client.client


    # Gemini 클라이언트 - google-genai 는 여기서 처음 불러온다 (없어도 Anthropic 경로는 그대로 동작)
    @staticmethod
    def llm_gemini_get_client():
        if not settings.llm_enabled:
            raise LLM_Unavailable("LLM_ENABLED=false", kind="disabled", provider="gemini")

        if LLM_Client.gemini_client is None:
            key=llm_gemini_key()
            if not key:
                raise LLM_Unavailable("Gemini 키가 없습니다 (GEMINI_API_KEY)", kind="auth", provider="gemini")

            try:
                from google import genai
                from google.genai import types

            except ImportError as e:
                raise LLM_Unavailable(f"google-genai 패키지가 없습니다 (pip install -r requirements.txt) :{e}", kind="setup", provider="gemini")

            LLM_Client.gemini_client=genai.Client(api_key=key, vertexai=False, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))

        return LLM_Client.gemini_client


    # 구조화 출력 요청 - scheme 인스턴스로 돌려준다. 제공자는 LLM_PROVIDER 순서대로
    @staticmethod
    async def llm_parse(system:str, prompt:str, scheme:type[T]) -> T:
        result, provider=await LLM_Client.llm_parse_with_provider(system, prompt, scheme)
        return result


    # llm_parse 와 같지만 어느 제공자가 답했는지(이름)도 같이 돌려준다 - 대체 제공자가 답했는지 로그에 남길 때
    @staticmethod
    async def llm_parse_with_provider(system:str, prompt:str, scheme:type[T]) -> tuple[T, str]:
        if not settings.llm_enabled:
            raise LLM_Unavailable("LLM_ENABLED=false", kind="disabled")

        LLM_Client.last_provider=None
        LLM_Client.last_model=None
        masked=llm_prompt_build(prompt)
        failures:list[LLM_Unavailable]=[]
        providers=settings.llm_provider_list

        for provider in providers:
            # 키가 없는 제공자는 조용히 건너뛴다 (경고는 한 번만)
            if provider == "gemini" and not llm_gemini_key():
                LLM_Client.llm_warn_once("gemini-nokey", "Gemini 키가 없어 Gemini 는 건너뜁니다 (GEMINI_API_KEY)")
                failures.append(LLM_Unavailable("Gemini 키가 없습니다 (GEMINI_API_KEY)", kind="auth", provider=provider))
                continue

            now=LLM_Client.clock()
            until=LLM_Client.cooldown_until.get(provider)
            if until is not None and now < until:
                failures.append(LLM_Unavailable(f"{provider} 는 잠시 쉬는 중입니다 ({int(until - now) + 1}초)", kind="cooldown", provider=provider))
                continue

            try:
                if provider == "gemini":
                    result=await LLM_Client.llm_gemini_parse(system, masked, scheme)
                else:
                    result=await LLM_Client.llm_anthropic_parse(system, masked, scheme)

            except LLM_Unavailable as e:
                e.provider=e.provider or provider
                if e.kind in COOLDOWN_KINDS:
                    LLM_Client.cooldown_until[provider]=LLM_Client.clock() + COOLDOWN_SECONDS

                logger.warning("LLM 제공자 실패 provider=%s kind=%s", provider, e.kind)
                failures.append(e)
                continue

            LLM_Client.last_provider=provider
            LLM_Client.last_model=settings.llm_model_for(provider)
            if provider != providers[0]:
                logger.info("LLM 대체 제공자가 답했습니다 provider=%s", provider)

            return result, provider

        # 한 곳뿐이면 그 제공자의 메시지를 그대로, 여럿이면 제공자별로 이어서
        if len(providers) == 1 and len(failures) == 1:
            raise LLM_Unavailable(str(failures[0]), kind=failures[0].kind, provider=failures[0].provider)

        detail=" / ".join(f"{f.provider}: {f}" for f in failures)
        raise LLM_Unavailable(f"사용할 수 있는 LLM 이 없습니다 - {detail}", kind=failures[-1].kind if failures else "error")


    # Anthropic 호출 (기존 동작 그대로)
    @staticmethod
    async def llm_anthropic_parse(system:str, masked_prompt:str, scheme:type[T]) -> T:
        client=LLM_Client.llm_get_client()

        try:
            response=await client.messages.parse(
                model=settings.llm_model_for("anthropic"),
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=[{"role": "user", "content": masked_prompt}],
                output_format=scheme,
                # 안전 분류기가 거절하면 서버에서 다른 모델로 다시 실행
                extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
                extra_body={"fallbacks": "default"},
            )

        except anthropic.AuthenticationError as e:
            raise LLM_Unavailable(f"LLM 인증 실패 :{e}", kind="auth", provider="anthropic")

        except anthropic.RateLimitError as e:
            raise LLM_Unavailable(f"LLM 호출 한도 초과 :{e}", kind="rate_limit", provider="anthropic")

        except anthropic.APIStatusError as e:
            kind="server" if e.status_code >= 500 else "error"
            raise LLM_Unavailable(f"LLM 오류 {e.status_code} :{e.message}", kind=kind, provider="anthropic")

        except anthropic.APIConnectionError as e:
            raise LLM_Unavailable(f"LLM 연결 실패 :{e}", kind="connection", provider="anthropic")

        except Exception as e:
            # 자격증명을 아예 못 찾으면 SDK가 요청 전에 일반 예외를 던진다
            lowered=str(e).lower()
            kind="auth" if ("authentication" in lowered or "api_key" in lowered or "api key" in lowered) else "error"
            raise LLM_Unavailable(f"LLM 호출 실패 :{e}", kind=kind, provider="anthropic")

        if response.stop_reason == "refusal":
            raise LLM_Unavailable("LLM이 요청을 거절했습니다", kind="refusal", provider="anthropic")

        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise LLM_Unavailable("LLM 응답이 잘렸습니다", kind="truncated", provider="anthropic")

        return response.parsed_output


    # Gemini 호출 - google-genai 의 generate_content (JSON 응답 + response_json_schema), 받은 뒤 pydantic 으로 다시 검증
    @staticmethod
    async def llm_gemini_parse(system:str, masked_prompt:str, scheme:type[T]) -> T:
        client=LLM_Client.llm_gemini_get_client()

        try:
            response=await client.aio.models.generate_content(
                model=settings.llm_model_for("gemini"),
                contents=masked_prompt,
                config={
                    "system_instruction": system,
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                    "response_mime_type": "application/json",
                    "response_json_schema": scheme.model_json_schema(),
                },
            )

        except LLM_Unavailable:
            raise

        except Exception as e:
            raise LLM_Client.llm_gemini_error(e)

        return LLM_Client.llm_gemini_extract(response, scheme)


    # Gemini SDK 예외를 LLM_Unavailable 로 바꾼다 - google.genai.errors 의 APIError 는 .code(HTTP 상태)·.status·.message 를 가진다
    @staticmethod
    def llm_gemini_error(e:Exception) -> LLM_Unavailable:
        key=llm_gemini_key()
        code=getattr(e, "code", None)
        status=str(getattr(e, "status", "") or "")
        detail=llm_redact(str(getattr(e, "message", None) or e), key)[:300]

        if isinstance(code, int):
            if code == 429 or code == 402 or status == "RESOURCE_EXHAUSTED":
                return LLM_Unavailable(f"LLM 호출 한도 초과 (Gemini) :{detail}", kind="rate_limit", provider="gemini")

            # 틀린 키는 400 INVALID_ARGUMENT(API_KEY_INVALID) 로도, 403 PERMISSION_DENIED 로도 온다 (공식 문서·SDK 확인)
            if code in (401, 403) or "API_KEY_INVALID" in str(getattr(e, "details", "")) or "api key" in detail.lower():
                return LLM_Unavailable(f"LLM 인증 실패 (Gemini) :{detail}", kind="auth", provider="gemini")

            if code >= 500:
                return LLM_Unavailable(f"LLM 오류 {code} (Gemini) :{detail}", kind="server", provider="gemini")

            return LLM_Unavailable(f"LLM 오류 {code} (Gemini) :{detail}", kind="error", provider="gemini")

        if isinstance(e, (TimeoutError, ConnectionError)) or type(e).__name__ in ("TimeoutException", "ConnectError", "ReadTimeout", "ConnectTimeout", "NetworkError"):
            return LLM_Unavailable(f"LLM 연결 실패 (Gemini) :{detail}", kind="connection", provider="gemini")

        return LLM_Unavailable(f"LLM 호출 실패 (Gemini) :{detail}", kind="error", provider="gemini")


    # Gemini 응답에서 스키마 인스턴스를 꺼낸다 - 안전 차단·잘림·비어 있음·스키마 불일치는 모두 LLM_Unavailable
    @staticmethod
    def llm_gemini_extract(response, scheme:type[T]) -> T:
        feedback=getattr(response, "prompt_feedback", None)
        block=getattr(feedback, "block_reason", None) if feedback is not None else None
        block_name=getattr(block, "name", str(block)) if block else ""
        if block_name and block_name != "BLOCKED_REASON_UNSPECIFIED":
            raise LLM_Unavailable("LLM이 요청을 거절했습니다 (Gemini)", kind="refusal", provider="gemini")

        candidates=getattr(response, "candidates", None) or []
        if candidates:
            reason=getattr(candidates[0], "finish_reason", None)
            reason_name=getattr(reason, "name", str(reason)) if reason else ""
            if reason_name in GEMINI_REFUSAL_REASONS:
                raise LLM_Unavailable("LLM이 요청을 거절했습니다 (Gemini)", kind="refusal", provider="gemini")

            if reason_name == "MAX_TOKENS":
                raise LLM_Unavailable("LLM 응답이 잘렸습니다 (Gemini)", kind="truncated", provider="gemini")

        parsed=getattr(response, "parsed", None)
        if parsed is not None:
            return llm_validate(scheme, parsed, "gemini")

        text=getattr(response, "text", None)
        if not text:
            raise LLM_Unavailable("LLM 응답이 비어 있습니다 (Gemini)", kind="invalid", provider="gemini")

        return llm_validate(scheme, text, "gemini")
