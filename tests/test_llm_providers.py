import builtins
import json
import logging
from types import SimpleNamespace
from typing import Literal

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from shared.llm import LLM_Client, LLM_Unavailable, COOLDOWN_SECONDS, llm_gemini_key, llm_gemini_key_source, llm_anthropic_key_source
from shared.settings import settings

# LLM 제공자(Anthropic·Gemini) 선택·순서·대체·쿨다운 - 실제 네트워크 호출 없이 가짜 클라이언트로만 확인한다

FAKE_GEMINI_KEY="test-gemini-key-not-real-0123456789"


class Pick(BaseModel):
    kind:Literal["a", "b"]
    n:int


class Fake_Gemini_Error(Exception):
    # google.genai.errors.APIError 와 같은 모양 (.code .status .message .details)
    def __init__(self, code, status="", message="", details=None):
        super().__init__(f"{code} {status}. {message}")
        self.code=code
        self.status=status
        self.message=message
        self.details=details


class Recorder:
    def __init__(self):
        self.calls=[]


# 설정·환경·클라이언트 상태를 시험마다 깨끗하게 - 실제 키·네트워크가 섞이지 않게
@pytest.fixture(autouse=True)
def llm_env(monkeypatch):
    monkeypatch.setattr(settings, "llm_enabled", True)
    monkeypatch.setattr(settings, "llm_provider", "anthropic,gemini")
    monkeypatch.setattr(settings, "llm_model", None)
    monkeypatch.setattr(settings, "llm_model_anthropic", None)
    monkeypatch.setattr(settings, "llm_model_gemini", None)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_KEY)

    now=[1000.0]
    monkeypatch.setattr(LLM_Client, "clock", lambda: now[0])
    LLM_Client.llm_reset_state()
    yield now
    LLM_Client.llm_reset_state()


def make_anthropic(monkeypatch, outcome):
    # outcome: 예외 인스턴스면 던지고, 아니면 응답 값을 돌려준다
    rec=Recorder()

    async def parse(**kwargs):
        rec.calls.append(kwargs)
        if isinstance(outcome, Exception):
            raise outcome

        return outcome

    client=SimpleNamespace(messages=SimpleNamespace(parse=parse))
    monkeypatch.setattr(LLM_Client, "llm_get_client", staticmethod(lambda: client))
    return rec


def make_gemini(monkeypatch, outcome):
    rec=Recorder()

    async def generate_content(**kwargs):
        rec.calls.append(kwargs)
        if isinstance(outcome, Exception):
            raise outcome

        return outcome

    client=SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(LLM_Client, "llm_gemini_get_client", staticmethod(lambda: client))
    return rec


def anthropic_ok(value=None):
    return SimpleNamespace(stop_reason="end_turn", parsed_output=value or Pick(kind="a", n=1))


def gemini_text(value:dict|None=None, **extra):
    data=value if value is not None else {"kind": "b", "n": 2}
    return SimpleNamespace(prompt_feedback=None, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))], parsed=None, text=json.dumps(data), **extra)


def http_response(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://example.invalid/v1/messages"))


# ---- 설정: 제공자 목록·모델 ----

@pytest.mark.parametrize("raw,expected", [
    ("anthropic", ["anthropic"]),
    ("gemini", ["gemini"]),
    ("anthropic,gemini", ["anthropic", "gemini"]),
    (" Gemini , ANTHROPIC ", ["gemini", "anthropic"]),
    ("anthropic,anthropic,gemini", ["anthropic", "gemini"]),
    ("openai,gemini", ["gemini"]),
    ("", ["anthropic"]),
    ("nonsense", ["anthropic"]),
])
def test_llm_provider_list_parsing(monkeypatch, raw, expected):
    monkeypatch.setattr(settings, "llm_provider", raw)
    assert settings.llm_provider_list == expected


def test_llm_default_provider_is_anthropic_then_gemini():
    from shared.settings import Settings

    assert Settings.model_fields["llm_provider"].default == "anthropic,gemini"
    assert Settings.model_fields["llm_model"].default is None


def test_llm_default_model_per_provider():
    assert settings.llm_model_for("anthropic") == "claude-opus-5"
    assert settings.llm_model_for("gemini") == "gemini-3.5-flash-lite"


def test_llm_model_legacy_applies_to_primary_only(monkeypatch):
    monkeypatch.setattr(settings, "llm_model", "claude-custom")
    assert settings.llm_model_for("anthropic") == "claude-custom"
    assert settings.llm_model_for("gemini") == "gemini-3.5-flash-lite"

    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    monkeypatch.setattr(settings, "llm_model", "gemini-custom")
    assert settings.llm_model_for("gemini") == "gemini-custom"
    assert settings.llm_model_for("anthropic") == "claude-opus-5"


def test_llm_model_of_other_provider_is_ignored(monkeypatch):
    # 주 제공자를 gemini 로 바꿨는데 옛 LLM_MODEL=claude-… 가 남아 있어도 Gemini 에 보내지 않는다
    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    monkeypatch.setattr(settings, "llm_model", "claude-opus-5")
    assert settings.llm_model_for("gemini") == "gemini-3.5-flash-lite"


def test_llm_model_specific_wins(monkeypatch):
    monkeypatch.setattr(settings, "llm_model", "claude-legacy")
    monkeypatch.setattr(settings, "llm_model_anthropic", "claude-specific")
    monkeypatch.setattr(settings, "llm_model_gemini", "gemini-specific")
    assert settings.llm_model_for("anthropic") == "claude-specific"
    assert settings.llm_model_for("gemini") == "gemini-specific"


def test_llm_gemini_key_precedence(monkeypatch):
    # .env(설정) > GEMINI_API_KEY 환경변수 > GOOGLE_API_KEY 환경변수
    monkeypatch.setenv("GOOGLE_API_KEY", "google-key-0000000")
    assert llm_gemini_key() == FAKE_GEMINI_KEY
    assert llm_gemini_key_source() == "environment"

    monkeypatch.setattr(settings, "gemini_api_key", "from-dotenv-key-0000")
    assert llm_gemini_key() == "from-dotenv-key-0000"
    # 같은 이름의 환경변수도 있으면 pydantic-settings 가 환경변수 값을 줬다고 본다
    assert llm_gemini_key_source() == "environment"

    monkeypatch.delenv("GEMINI_API_KEY")
    assert llm_gemini_key() == "from-dotenv-key-0000"
    assert llm_gemini_key_source() == "dotenv"

    monkeypatch.setattr(settings, "gemini_api_key", None)
    assert llm_gemini_key() == "google-key-0000000"
    assert llm_gemini_key_source() == "environment"

    monkeypatch.delenv("GOOGLE_API_KEY")
    assert llm_gemini_key() is None
    assert llm_gemini_key_source() is None


def test_llm_gemini_blank_values_count_as_missing(monkeypatch):
    # tests/conftest.py 처럼 빈 문자열로 비워 두면 '키 없음'
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    assert llm_gemini_key() is None
    assert llm_gemini_key_source() is None


def test_llm_anthropic_key_source(monkeypatch):
    assert llm_anthropic_key_source() is None

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    assert llm_anthropic_key_source() == "environment"

    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-dotenv-not-real")
    assert llm_anthropic_key_source() == "dotenv"


def test_llm_anthropic_client_gets_key_from_settings(monkeypatch):
    seen=[]

    class Fake_Anthropic:
        def __init__(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setattr(anthropic, "AsyncAnthropic", Fake_Anthropic)

    # .env 에 키가 없으면 SDK 가 환경에서 찾게 인자를 주지 않는다
    LLM_Client.llm_get_client()
    assert seen == [{}]

    LLM_Client.llm_reset_state()
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-dotenv-not-real")
    LLM_Client.llm_get_client()
    assert seen[-1] == {"api_key": "sk-dotenv-not-real"}


def test_llm_gemini_client_gets_key_from_settings(monkeypatch):
    genai=pytest.importorskip("google.genai")
    seen=[]

    class Fake_Genai_Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setattr(genai, "Client", Fake_Genai_Client)
    monkeypatch.setattr(settings, "gemini_api_key", "from-dotenv-key-0000")

    LLM_Client.llm_gemini_get_client()

    assert seen[0]["api_key"] == "from-dotenv-key-0000"
    assert seen[0]["vertexai"] is False


def test_llm_settings_read_keys_from_env_file(tmp_path, monkeypatch):
    # .env 의 값이 설정에 들어온다 (환경변수에는 들어가지 않는다)
    from shared.settings import Settings

    env_file=tmp_path / "dot.env"
    env_file.write_text("GEMINI_API_KEY=dotenv-gemini-0000" + chr(10) + "ANTHROPIC_API_KEY=dotenv-anthropic-0000" + chr(10), encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    loaded=Settings(_env_file=str(env_file))

    assert loaded.gemini_api_key == "dotenv-gemini-0000"
    assert loaded.anthropic_api_key == "dotenv-anthropic-0000"
    import os
    assert os.environ.get("GEMINI_API_KEY") is None


# ---- 순서 ----

@pytest.mark.asyncio
async def test_llm_order_anthropic_first_gemini_untouched(monkeypatch):
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())

    result=await LLM_Client.llm_parse("sys", "hi", Pick)

    assert result == Pick(kind="a", n=1)
    assert len(a.calls) == 1 and g.calls == []
    assert LLM_Client.last_provider == "anthropic"
    assert LLM_Client.last_model == "claude-opus-5"


@pytest.mark.asyncio
async def test_llm_order_gemini_first_anthropic_untouched(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())

    result, provider=await LLM_Client.llm_parse_with_provider("sys", "hi", Pick)

    assert result == Pick(kind="b", n=2)
    assert provider == "gemini"
    assert len(g.calls) == 1 and a.calls == []
    assert LLM_Client.last_provider == "gemini"
    assert LLM_Client.last_model == "gemini-3.5-flash-lite"


@pytest.mark.asyncio
async def test_llm_single_provider_anthropic_only(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())

    assert await LLM_Client.llm_parse("sys", "hi", Pick) == Pick(kind="a", n=1)
    assert g.calls == [] and len(a.calls) == 1


@pytest.mark.asyncio
async def test_llm_single_provider_failure_keeps_original_message(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    make_anthropic(monkeypatch, anthropic.AuthenticationError("bad key", response=http_response(401), body=None))
    make_gemini(monkeypatch, gemini_text())

    with pytest.raises(LLM_Unavailable, match="LLM 인증 실패") as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert info.value.kind == "auth"
    assert LLM_Client.last_provider is None


@pytest.mark.asyncio
async def test_llm_single_provider_gemini_only(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())

    assert await LLM_Client.llm_parse("sys", "hi", Pick) == Pick(kind="b", n=2)
    assert a.calls == [] and len(g.calls) == 1


# ---- 대체: Anthropic 이 실패하는 모든 종류 -> Gemini 가 답한다 ----

ANTHROPIC_FAILURES=[
    ("auth", lambda: anthropic.AuthenticationError("bad", response=http_response(401), body=None)),
    ("rate_limit", lambda: anthropic.RateLimitError("slow", response=http_response(429), body=None)),
    ("server", lambda: anthropic.InternalServerError("boom", response=http_response(500), body=None)),
    ("server", lambda: anthropic.APIStatusError("overloaded", response=http_response(529), body=None)),
    ("connection", lambda: anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))),
    ("connection", lambda: anthropic.APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))),
    ("refusal", lambda: anthropic_stop("refusal")),
    ("truncated", lambda: anthropic_stop("max_tokens")),
    ("truncated", lambda: SimpleNamespace(stop_reason="end_turn", parsed_output=None)),
    ("error", lambda: ValueError("pydantic validation failed")),
    ("auth", lambda: TypeError("Could not resolve authentication method. Expected api_key to be set")),
]


def anthropic_stop(reason):
    return SimpleNamespace(stop_reason=reason, parsed_output=Pick(kind="a", n=9))


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,build", ANTHROPIC_FAILURES)
async def test_llm_anthropic_failure_falls_back_to_gemini(monkeypatch, kind, build):
    outcome=build()
    a=make_anthropic(monkeypatch, outcome)
    g=make_gemini(monkeypatch, gemini_text())

    result, provider=await LLM_Client.llm_parse_with_provider("sys", "hi", Pick)

    assert provider == "gemini" and result == Pick(kind="b", n=2)
    assert len(a.calls) == 1 and len(g.calls) == 1
    assert LLM_Client.last_provider == "gemini"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,build", ANTHROPIC_FAILURES)
async def test_llm_anthropic_failure_kind_mapping(monkeypatch, kind, build):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    make_anthropic(monkeypatch, build())

    with pytest.raises(LLM_Unavailable) as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert info.value.kind == kind
    assert info.value.provider == "anthropic"


# ---- 대체: Gemini 가 주일 때 Gemini 의 모든 실패 종류 -> Anthropic ----

GEMINI_FAILURES=[
    ("rate_limit", lambda: Fake_Gemini_Error(429, "RESOURCE_EXHAUSTED", "quota")),
    ("rate_limit", lambda: Fake_Gemini_Error(402, "RESOURCE_EXHAUSTED", "credits")),
    ("auth", lambda: Fake_Gemini_Error(403, "PERMISSION_DENIED", "key blocked")),
    ("auth", lambda: Fake_Gemini_Error(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.", {"error": {"details": [{"reason": "API_KEY_INVALID"}]}})),
    ("server", lambda: Fake_Gemini_Error(503, "UNAVAILABLE", "overloaded")),
    ("server", lambda: Fake_Gemini_Error(500, "INTERNAL", "oops")),
    ("error", lambda: Fake_Gemini_Error(400, "INVALID_ARGUMENT", "bad request")),
    ("connection", lambda: TimeoutError("read timed out")),
    ("connection", lambda: ConnectionError("reset")),
    ("error", lambda: RuntimeError("something odd")),
    ("refusal", lambda: SimpleNamespace(prompt_feedback=SimpleNamespace(block_reason=SimpleNamespace(name="SAFETY")), candidates=None, parsed=None, text=None)),
    ("refusal", lambda: SimpleNamespace(prompt_feedback=None, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="SAFETY"))], parsed=None, text='{"kind":"a","n":1}')),
    ("truncated", lambda: SimpleNamespace(prompt_feedback=None, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="MAX_TOKENS"))], parsed=None, text='{"kind":"a"')),
    ("invalid", lambda: gemini_bad_text("not json at all")),
    ("invalid", lambda: gemini_bad_text('{"kind":"zzz","n":1}')),
    ("invalid", lambda: gemini_bad_text('{"kind":"a","n":"seven"}')),
    ("invalid", lambda: gemini_bad_text('{"kind":"a"}')),
    ("invalid", lambda: gemini_bad_text("")),
    ("invalid", lambda: gemini_bad_text(None)),
    ("invalid", lambda: SimpleNamespace(prompt_feedback=None, candidates=[], parsed={"kind": "a", "n": "x"}, text=None)),
]


def gemini_bad_text(text):
    return SimpleNamespace(prompt_feedback=None, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))], parsed=None, text=text)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,build", GEMINI_FAILURES)
async def test_llm_gemini_failure_falls_back_to_anthropic(monkeypatch, kind, build):
    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    g=make_gemini(monkeypatch, build())
    a=make_anthropic(monkeypatch, anthropic_ok())

    result, provider=await LLM_Client.llm_parse_with_provider("sys", "hi", Pick)

    assert provider == "anthropic" and result == Pick(kind="a", n=1)
    assert len(g.calls) == 1 and len(a.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,build", GEMINI_FAILURES)
async def test_llm_gemini_failure_kind_mapping(monkeypatch, kind, build):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    make_gemini(monkeypatch, build())

    with pytest.raises(LLM_Unavailable) as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert info.value.kind == kind
    assert info.value.provider == "gemini"


# ---- Gemini 성공 경로 ----

@pytest.mark.asyncio
async def test_llm_gemini_success_variants(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    variants=[
        # SDK 가 만든 pydantic 인스턴스(parsed)
        SimpleNamespace(prompt_feedback=None, candidates=None, parsed=Pick(kind="a", n=3), text=None),
        # parsed 가 dict
        SimpleNamespace(prompt_feedback=None, candidates=None, parsed={"kind": "a", "n": 3}, text=None),
        # parsed 없이 JSON 문자열만
        SimpleNamespace(prompt_feedback=None, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))], parsed=None, text='{"kind":"a","n":3}'),
        # 공백·줄바꿈이 낀 JSON
        SimpleNamespace(prompt_feedback=SimpleNamespace(block_reason=None), candidates=None, parsed=None, text='\n  {"kind": "a", "n": 3}\n'),
    ]
    for response in variants:
        make_gemini(monkeypatch, response)
        assert await LLM_Client.llm_parse("sys", "hi", Pick) == Pick(kind="a", n=3)


@pytest.mark.asyncio
async def test_llm_gemini_request_shape(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    g=make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("SYSTEM TEXT", "USER TEXT", Pick)

    call=g.calls[0]
    assert call["model"] == "gemini-3.5-flash-lite"
    assert call["contents"] == "USER TEXT"
    config=call["config"]
    assert config["system_instruction"] == "SYSTEM TEXT"
    assert config["response_mime_type"] == "application/json"
    assert config["response_json_schema"] == Pick.model_json_schema()


@pytest.mark.asyncio
async def test_llm_gemini_uses_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_model_gemini", "gemini-test-model")
    g=make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", "hi", Pick)

    assert g.calls[0]["model"] == "gemini-test-model"
    assert LLM_Client.last_model == "gemini-test-model"


@pytest.mark.asyncio
async def test_llm_anthropic_request_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    a=make_anthropic(monkeypatch, anthropic_ok())

    await LLM_Client.llm_parse("SYSTEM TEXT", "USER TEXT", Pick)

    call=a.calls[0]
    assert call["model"] == "claude-opus-5"
    assert call["max_tokens"] == 16000
    assert call["system"] == "SYSTEM TEXT"
    assert call["messages"] == [{"role": "user", "content": "USER TEXT"}]
    assert call["output_format"] is Pick
    assert call["extra_headers"] == {"anthropic-beta": "server-side-fallback-2026-07-01"}
    assert call["extra_body"] == {"fallbacks": "default"}


@pytest.mark.asyncio
async def test_llm_legacy_llm_model_still_selects_anthropic_model(monkeypatch):
    monkeypatch.setattr(settings, "llm_model", "claude-legacy-model")
    a=make_anthropic(monkeypatch, anthropic_ok())

    await LLM_Client.llm_parse("sys", "hi", Pick)

    assert a.calls[0]["model"] == "claude-legacy-model"


# ---- 전부 실패 ----

@pytest.mark.asyncio
async def test_llm_all_fail_raises_unavailable_with_both_names(monkeypatch):
    make_anthropic(monkeypatch, anthropic.RateLimitError("slow", response=http_response(429), body=None))
    make_gemini(monkeypatch, Fake_Gemini_Error(503, "UNAVAILABLE", "overloaded"))

    with pytest.raises(LLM_Unavailable) as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    message=str(info.value)
    assert "anthropic" in message and "gemini" in message
    assert LLM_Client.last_provider is None
    # 호출한 쪽(파이프라인)이 잡는 예외 종류 그대로
    assert isinstance(info.value, Exception)


# ---- 쿨다운 ----

@pytest.mark.asyncio
async def test_llm_cooldown_after_auth_failure_skips_provider(monkeypatch, llm_env):
    now=llm_env
    a=make_anthropic(monkeypatch, anthropic.AuthenticationError("bad", response=http_response(401), body=None))
    g=make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", "hi", Pick)
    assert len(a.calls) == 1 and len(g.calls) == 1

    # 쿨다운 안 - Anthropic 은 다시 두드리지 않는다
    now[0]+=COOLDOWN_SECONDS - 1
    await LLM_Client.llm_parse("sys", "hi", Pick)
    assert len(a.calls) == 1 and len(g.calls) == 2

    # 쿨다운이 지나면 다시 시도
    now[0]+=2
    await LLM_Client.llm_parse("sys", "hi", Pick)
    assert len(a.calls) == 2 and len(g.calls) == 3


@pytest.mark.asyncio
async def test_llm_cooldown_after_rate_limit(monkeypatch, llm_env):
    now=llm_env
    a=make_anthropic(monkeypatch, anthropic.RateLimitError("slow", response=http_response(429), body=None))
    make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", "hi", Pick)
    await LLM_Client.llm_parse("sys", "hi", Pick)
    assert len(a.calls) == 1

    now[0]+=COOLDOWN_SECONDS + 1
    await LLM_Client.llm_parse("sys", "hi", Pick)
    assert len(a.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("build", [
    lambda: anthropic.InternalServerError("boom", response=http_response(500), body=None),
    lambda: anthropic_stop("refusal"),
    lambda: anthropic_stop("max_tokens"),
])
async def test_llm_no_cooldown_for_per_request_failures(monkeypatch, build):
    # 서버 오류·거절·잘림은 요청마다 다를 수 있어 쿨다운에 넣지 않는다
    a=make_anthropic(monkeypatch, build())
    make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", "hi", Pick)
    await LLM_Client.llm_parse("sys", "hi", Pick)

    assert len(a.calls) == 2


@pytest.mark.asyncio
async def test_llm_cooldown_all_in_cooldown_raises(monkeypatch, llm_env):
    make_anthropic(monkeypatch, anthropic.AuthenticationError("bad", response=http_response(401), body=None))
    make_gemini(monkeypatch, Fake_Gemini_Error(429, "RESOURCE_EXHAUSTED", "quota"))

    with pytest.raises(LLM_Unavailable):
        await LLM_Client.llm_parse("sys", "hi", Pick)

    with pytest.raises(LLM_Unavailable, match="잠시 쉬는 중"):
        await LLM_Client.llm_parse("sys", "hi", Pick)


# ---- 키 없는 제공자 ----

@pytest.mark.asyncio
async def test_llm_keyless_gemini_skipped_quietly(monkeypatch, caplog):
    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    monkeypatch.delenv("GEMINI_API_KEY")
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())
    caplog.set_level(logging.INFO, logger="wizard.llm")

    for _ in range(3):
        assert await LLM_Client.llm_parse("sys", "hi", Pick) == Pick(kind="a", n=1)

    assert g.calls == [] and len(a.calls) == 3
    # 경고는 프로세스당 한 줄
    assert len([r for r in caplog.records if "Gemini 키가 없어" in r.getMessage()]) == 1


@pytest.mark.asyncio
async def test_llm_keyless_gemini_is_fallback_failure_reported(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    make_anthropic(monkeypatch, anthropic.AuthenticationError("bad", response=http_response(401), body=None))
    g=make_gemini(monkeypatch, gemini_text())

    with pytest.raises(LLM_Unavailable, match="Gemini 키가 없습니다"):
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert g.calls == []


@pytest.mark.asyncio
async def test_llm_gemini_only_without_key_is_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY")
    g=make_gemini(monkeypatch, gemini_text())

    with pytest.raises(LLM_Unavailable, match="키가 없습니다") as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert info.value.kind == "auth"
    assert g.calls == []


def test_llm_gemini_client_without_key_raises_unavailable(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")

    with pytest.raises(LLM_Unavailable, match="키가 없습니다"):
        LLM_Client.llm_gemini_get_client()


# ---- LLM_ENABLED=false ----

@pytest.mark.asyncio
@pytest.mark.parametrize("providers", ["anthropic", "gemini", "anthropic,gemini", "gemini,anthropic"])
async def test_llm_disabled_short_circuits_every_provider(monkeypatch, providers):
    monkeypatch.setattr(settings, "llm_enabled", False)
    monkeypatch.setattr(settings, "llm_provider", providers)
    a=make_anthropic(monkeypatch, anthropic_ok())
    g=make_gemini(monkeypatch, gemini_text())

    with pytest.raises(LLM_Unavailable, match="LLM_ENABLED=false") as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert info.value.kind == "disabled"
    assert a.calls == [] and g.calls == []


def test_llm_disabled_clients_refuse(monkeypatch):
    monkeypatch.setattr(settings, "llm_enabled", False)

    with pytest.raises(LLM_Unavailable, match="LLM_ENABLED=false"):
        LLM_Client.llm_get_client()

    with pytest.raises(LLM_Unavailable, match="LLM_ENABLED=false"):
        LLM_Client.llm_gemini_get_client()


# ---- 마스킹·비밀 ----

@pytest.mark.asyncio
async def test_llm_masking_applied_before_either_provider(monkeypatch):
    token="ghp_"+"A"*30
    prompt=f"git clone https://x:{token}@github.com/o/r.git\nGITHUB_TOKEN={token}"
    a=make_anthropic(monkeypatch, RuntimeError("fail so gemini is tried too"))
    g=make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", prompt, Pick)

    sent_a=a.calls[0]["messages"][0]["content"]
    sent_g=g.calls[0]["contents"]
    assert token not in sent_a and token not in sent_g
    # 두 제공자에 같은 글이 간다
    assert sent_a == sent_g
    assert "****" in sent_a


@pytest.mark.asyncio
async def test_llm_gemini_error_redacts_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    make_gemini(monkeypatch, Fake_Gemini_Error(403, "PERMISSION_DENIED", f"key {FAKE_GEMINI_KEY} was reported as leaked"))

    with pytest.raises(LLM_Unavailable) as info:
        await LLM_Client.llm_parse("sys", "hi", Pick)

    assert FAKE_GEMINI_KEY not in str(info.value)


@pytest.mark.asyncio
async def test_llm_logs_never_contain_prompt_or_key(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="wizard.llm")
    make_anthropic(monkeypatch, anthropic.RateLimitError("slow", response=http_response(429), body=None))
    make_gemini(monkeypatch, gemini_text())

    await LLM_Client.llm_parse("sys", "SECRET PROMPT BODY", Pick)

    text="\n".join(r.getMessage() for r in caplog.records)
    assert "SECRET PROMPT BODY" not in text and FAKE_GEMINI_KEY not in text
    assert "provider=anthropic" in text and "provider=gemini" in text


# ---- google-genai 지연 불러오기 ----

def test_llm_gemini_import_is_lazy_and_missing_package_is_unavailable(monkeypatch):
    real_import=builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "google" or name.startswith("google."):
            raise ImportError("No module named 'google.genai'")

        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(LLM_Unavailable, match="google-genai") as info:
        LLM_Client.llm_gemini_get_client()

    assert info.value.kind == "setup"


@pytest.mark.asyncio
async def test_llm_missing_package_falls_back_and_cools_down(monkeypatch, llm_env):
    monkeypatch.setattr(settings, "llm_provider", "gemini,anthropic")
    a=make_anthropic(monkeypatch, anthropic_ok())
    real_import=builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "google" or name.startswith("google."):
            raise ImportError("No module named 'google.genai'")

        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    result, provider=await LLM_Client.llm_parse_with_provider("sys", "hi", Pick)

    assert provider == "anthropic" and len(a.calls) == 1
    assert "gemini" in LLM_Client.cooldown_until


def test_llm_anthropic_module_does_not_import_google_at_load():
    import subprocess
    import sys

    code="import sys; import shared.llm; sys.exit(1 if any(m == 'google.genai' for m in sys.modules) else 0)"
    result=subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


# ---- 실제 SDK 모양과 맞는지 (설치돼 있을 때만, 네트워크 없음) ----

def test_llm_gemini_error_mapping_with_real_sdk_errors():
    errors=pytest.importorskip("google.genai.errors")

    rate=LLM_Client.llm_gemini_error(errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}))
    bad_key=LLM_Client.llm_gemini_error(errors.ClientError(400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}))
    down=LLM_Client.llm_gemini_error(errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}}))

    assert (rate.kind, bad_key.kind, down.kind) == ("rate_limit", "auth", "server")


def test_llm_gemini_real_sdk_client_builds_without_network(monkeypatch):
    pytest.importorskip("google.genai")

    client=LLM_Client.llm_gemini_get_client()

    assert callable(client.aio.models.generate_content)
    # 같은 클라이언트를 다시 쓴다
    assert LLM_Client.llm_gemini_get_client() is client


def test_llm_gemini_extract_with_real_sdk_response_type():
    types=pytest.importorskip("google.genai.types")

    response=types.GenerateContentResponse.model_validate({"candidates": [{"content": {"parts": [{"text": '{"kind":"a","n":5}'}], "role": "model"}, "finish_reason": "STOP"}]})

    assert LLM_Client.llm_gemini_extract(response, Pick) == Pick(kind="a", n=5)

    blocked=types.GenerateContentResponse.model_validate({"prompt_feedback": {"block_reason": "SAFETY"}})
    with pytest.raises(LLM_Unavailable) as info:
        LLM_Client.llm_gemini_extract(blocked, Pick)

    assert info.value.kind == "refusal"

    cut=types.GenerateContentResponse.model_validate({"candidates": [{"content": {"parts": [{"text": '{"kind":'}], "role": "model"}, "finish_reason": "MAX_TOKENS"}]})
    with pytest.raises(LLM_Unavailable) as info:
        LLM_Client.llm_gemini_extract(cut, Pick)

    assert info.value.kind == "truncated"
