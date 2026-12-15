import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parent.parent

# 운영 서버 .env 점검 - 문제가 있으면 한국어 문장 목록, 없으면 빈 목록 (비밀값은 출력하지 않는다)
#
# python scripts/check_prod_ready.py --domain deploy-wizard.duckdns.org


# 값이 켜짐(true)인지
def is_true(value: str | None) -> bool:
    return (value or "").strip().lower() in ("true", "1", "yes", "on")


# 주소의 (스킴, 호스트) 를 돌려준다
def url_parts(url: str) -> tuple[str, str]:
    parsed=urlparse(url.strip())
    return parsed.scheme.lower(), (parsed.hostname or "").lower()


# 운영 .env 사전을 점검해 문제 문장 목록을 돌려준다
def check_prod_env(env: dict[str, str], domain: str) -> list[str]:
    problems: list[str]=[]
    domain=domain.strip().lower()

    if not is_true(env.get("AUTH_ENABLED")):
        problems.append("AUTH_ENABLED 가 true 가 아닙니다. 운영에서는 로그인을 켜야 합니다.")

    if not is_true(env.get("AUTH_COOKIE_SECURE")):
        problems.append("AUTH_COOKIE_SECURE 가 true 가 아닙니다. HTTPS 에서만 쿠키가 가도록 true 로 두세요.")

    if not (env.get("AUTH_ALLOWED_EMAILS") or "").strip():
        problems.append("AUTH_ALLOWED_EMAILS 가 비어 있습니다. 허용할 이메일을 넣으세요.")

    if (env.get("AWS_PROFILE") or "").strip():
        problems.append("AWS_PROFILE 이 설정돼 있습니다. 서버에서는 비우고 인스턴스 역할을 쓰세요.")

    if not (env.get("TRUSTED_PROXY_HEADER") or "").strip():
        problems.append("TRUSTED_PROXY_HEADER 가 비어 있습니다. 프록시 뒤에서는 X-Forwarded-For 로 두세요.")

    redirect=(env.get("GITHUB_APP_OAUTH_REDIRECT_URI") or "").strip()
    if redirect:
        scheme, host=url_parts(redirect)
        if scheme != "https":
            problems.append("GITHUB_APP_OAUTH_REDIRECT_URI 가 https:// 로 시작하지 않습니다.")
        if host != domain:
            problems.append(f"GITHUB_APP_OAUTH_REDIRECT_URI 의 호스트가 {domain} 와 다릅니다.")

    for origin in (env.get("CORS_ORIGINS") or "").split(","):
        if origin.strip():
            scheme, host=url_parts(origin)
            if scheme != "https" or host != domain:
                problems.append(f"CORS_ORIGINS 의 {origin.strip()} 가 https://{domain} 와 다릅니다.")

    return problems


# .env 를 파일 그대로 읽어 점검하고 결과를 출력한다
def main() -> int:
    parser=argparse.ArgumentParser(description="운영 .env 점검")
    parser.add_argument("--domain", required=True)
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    args=parser.parse_args()

    env={key: (value or "") for key, value in dotenv_values(args.env_file).items()}
    problems=check_prod_env(env, args.domain)

    if not problems:
        print("통과  운영 .env 점검에서 문제가 없습니다.")
        return 0

    print("실패  운영 .env 에 고칠 곳이 있습니다.")
    for problem in problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
