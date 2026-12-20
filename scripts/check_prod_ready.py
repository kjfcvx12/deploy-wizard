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


# 막지는 않지만 알아 둘 점 - 통과해도 함께 출력한다 (소유자가 정할 일)
def check_prod_notes(env: dict[str, str]) -> list[str]:
    notes: list[str]=[]
    builder=(env.get("BUILDER") or "local").strip().lower()

    if builder != "remote":
        notes.append("BUILDER=local 입니다. 남의 레포의 Dockerfile 이 서버와 같은 호스트에서 돕니다. 사용자를 늘리기 전에 BUILDER=remote 로 분리할지 정하세요 (docs/deploy-ops.md '원격 빌더 켜기').")
    else:
        missing=[key for key in ("BUILDER_BUCKET", "BUILDER_LAUNCH_TEMPLATE_ID", "BUILDER_JOB_ROLE_ARN") if not (env.get(key) or "").strip()]
        if missing:
            notes.append(f"BUILDER=remote 인데 {', '.join(missing)} 가 비어 있습니다 (스택 출력값으로 채우세요).")

    return notes


# .env 를 파일 그대로 읽어 점검하고 결과를 출력한다
def main() -> int:
    parser=argparse.ArgumentParser(description="운영 .env 점검")
    parser.add_argument("--domain", required=True)
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    args=parser.parse_args()

    env={key: (value or "") for key, value in dotenv_values(args.env_file).items()}
    problems=check_prod_env(env, args.domain)
    notes=check_prod_notes(env)

    if not problems:
        print("통과  운영 .env 점검에서 문제가 없습니다.")
        for note in notes:
            print(f"  참고: {note}")
        return 0

    print("실패  운영 .env 에 고칠 곳이 있습니다.")
    for problem in problems:
        print(f"  - {problem}")
    for note in notes:
        print(f"  참고: {note}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
