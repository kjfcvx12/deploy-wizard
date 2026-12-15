import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from check_prod_ready import check_prod_env

DOMAIN="deploy-wizard.duckdns.org"


# 모든 값이 맞는 운영 .env
def good_env() -> dict:
    return {
        "AUTH_ENABLED": "true",
        "AUTH_COOKIE_SECURE": "true",
        "AUTH_ALLOWED_EMAILS": "a@example.com",
        "AWS_PROFILE": "",
        "TRUSTED_PROXY_HEADER": "X-Forwarded-For",
        "GITHUB_APP_OAUTH_REDIRECT_URI": f"https://{DOMAIN}/api/accounts/github/callback",
        "CORS_ORIGINS": "",
    }


# 문제 문장 중 키 이름이 든 것이 있는지
def flagged(env: dict, key: str) -> bool:
    return any(key in problem for problem in check_prod_env(env, DOMAIN))


def test_ok_env_returns_empty():
    assert check_prod_env(good_env(), DOMAIN) == []


def test_cookie_secure_false_flagged():
    env=good_env()
    env["AUTH_COOKIE_SECURE"]="false"
    assert flagged(env, "AUTH_COOKIE_SECURE")


def test_auth_disabled_flagged():
    env=good_env()
    env["AUTH_ENABLED"]="false"
    assert flagged(env, "AUTH_ENABLED")


def test_aws_profile_set_flagged():
    env=good_env()
    env["AWS_PROFILE"]="deploy-wizard"
    assert flagged(env, "AWS_PROFILE")


def test_trusted_proxy_header_empty_flagged():
    env=good_env()
    env["TRUSTED_PROXY_HEADER"]=""
    assert flagged(env, "TRUSTED_PROXY_HEADER")


def test_allowed_emails_empty_flagged():
    env=good_env()
    env["AUTH_ALLOWED_EMAILS"]=""
    assert flagged(env, "AUTH_ALLOWED_EMAILS")


def test_redirect_host_mismatch_flagged():
    env=good_env()
    env["GITHUB_APP_OAUTH_REDIRECT_URI"]="https://other.example/api/accounts/github/callback"
    assert flagged(env, "GITHUB_APP_OAUTH_REDIRECT_URI")


def test_http_redirect_flagged():
    env=good_env()
    env["GITHUB_APP_OAUTH_REDIRECT_URI"]=f"http://{DOMAIN}/cb"
    assert flagged(env, "GITHUB_APP_OAUTH_REDIRECT_URI")


def test_cors_host_mismatch_flagged():
    env=good_env()
    env["CORS_ORIGINS"]="https://other.example"
    assert flagged(env, "CORS_ORIGINS")
