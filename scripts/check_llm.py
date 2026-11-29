import argparse
import asyncio
import importlib.metadata
import importlib.util
import sys
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import BaseModel

from shared.llm import LLM_Client, LLM_Unavailable, llm_gemini_key_source, llm_anthropic_key_source
from shared.settings import settings
from shared.masking import mask_text

# 지금 설정으로 LLM 제공자(Claude·Gemini)를 쓸 수 있는지 확인한다. 기본은 호출 없이 설정만 보여준다
# 키 값은 어디에도 찍지 않는다 - '환경변수에서 읽음' / '.env 에서 읽음' / '없음' 만 보인다
#
# python scripts/check_llm.py                 설정만 보기 (호출 없음)
# python scripts/check_llm.py --call          주 제공자에게 아주 작은 구조화 호출 1번
# python scripts/check_llm.py --call --all    설정된 제공자마다 1번씩

SOURCE_LABELS={"environment": "환경변수에서 읽음", "dotenv": ".env 에서 읽음", None: "없음"}
PROVIDER_LABELS={"anthropic": "Anthropic (Claude)", "gemini": "Google Gemini"}


class Ping(BaseModel):
    answer:Literal["ok"]


# 제공자의 키 상태를 한 줄로 (값은 절대 아님)
def key_label(provider:str) -> str:
    if provider == "gemini":
        return SOURCE_LABELS[llm_gemini_key_source()]

    source=llm_anthropic_key_source()
    if source is None:
        return "없음 (ant auth login 같은 프로파일 로그인이면 여기서는 확인할 수 없습니다 - 호출해 보면 알 수 있습니다)"

    return SOURCE_LABELS[source]


# 패키지 설치 여부와 버전
def package_label(module:str, distribution:str) -> str:
    try:
        if importlib.util.find_spec(module) is None:
            return f"설치 안 됨 (pip install -r requirements.txt)"

    except (ImportError, ValueError):
        return "설치 안 됨 (pip install -r requirements.txt)"

    try:
        return f"설치됨 {importlib.metadata.version(distribution)}"

    except importlib.metadata.PackageNotFoundError:
        return "설치됨 (버전 확인 못 함)"


# 한 제공자에게 아주 작은 구조화 호출을 한 번 한다 (대체 없이 그 제공자만)
async def call_provider(provider:str) -> bool:
    system="Reply with JSON only."
    prompt='Return {"answer": "ok"}.'

    try:
        if provider == "gemini":
            result=await LLM_Client.llm_gemini_parse(system, prompt, Ping)
        else:
            result=await LLM_Client.llm_anthropic_parse(system, prompt, Ping)

    except LLM_Unavailable as e:
        print(f"  호출 실패 [{e.kind}]  {mask_text(str(e))}")
        return False

    print(f"  호출 성공  answer={result.answer}")
    return True


def main():
    parser=argparse.ArgumentParser(description="LLM 제공자 설정 확인")
    parser.add_argument("--call", action="store_true", help="실제로 아주 작은 호출을 한다 (주 제공자만)")
    parser.add_argument("--all", action="store_true", help="--call 과 함께: 설정된 제공자마다 한 번씩")
    args=parser.parse_args()

    providers=settings.llm_provider_list
    print(f"LLM_ENABLED   {settings.llm_enabled}")
    print(f"LLM_PROVIDER  {settings.llm_provider!r}  ->  순서 {' > '.join(providers)}")
    print(f"패키지        anthropic: {package_label('anthropic', 'anthropic')} / google-genai: {package_label('google.genai', 'google-genai')}")

    for index, provider in enumerate(providers):
        role="주" if index == 0 else f"대체 {index}"
        print(f"\n[{role}] {PROVIDER_LABELS[provider]}")
        print(f"  모델  {settings.llm_model_for(provider)}")
        print(f"  키    {key_label(provider)}")

    if not settings.llm_enabled:
        print("\nLLM_ENABLED=false 라 호출하지 않습니다.")
        return

    if "gemini" in providers and llm_gemini_key_source() is None:
        print("\n주의  Gemini 키가 없어 Gemini 는 건너뜁니다. 키 만드는 법: docs/llm-notes.md")

    if not args.call:
        print("\n설정만 확인했습니다. 실제 호출은 --call (제공자마다는 --call --all).")
        return

    targets=providers if args.all else providers[:1]
    failed=0
    for provider in targets:
        print(f"\n호출 {PROVIDER_LABELS[provider]} ({settings.llm_model_for(provider)})")
        if provider == "gemini" and llm_gemini_key_source() is None:
            print("  키가 없어 건너뜁니다.")
            failed+=1
            continue

        if not asyncio.run(call_provider(provider)):
            failed+=1

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
