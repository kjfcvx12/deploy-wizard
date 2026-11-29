import logging

# GitHub 설치 시작·콜백 세 주소 - 시작 요청의 쿼리에는 티켓(t), 돌아온 요청의 쿼리에는 code·state(서명 토큰)가 실려 있어 접근 로그에는 남기지 않는다 (보안 관문 계획 Task 3 리뷰 m1, D7)
# shared 는 features 를 불러오지 않으므로 주소를 여기에 적는다 (features/accounts/router.py 와 같은 값)
QUIET_QUERY_PATHS=("/api/accounts/github/start", "/api/accounts/github/callback", "/api/accounts/github/oauth-callback")


# uvicorn 접근 로그 필터 - 위 주소의 쿼리만 지우고 줄은 그대로 남긴다 (args = 클라이언트, 메서드, 경로, HTTP 버전, 상태)
class Access_Log_Filter(logging.Filter):
    def filter(self, record:logging.LogRecord) -> bool:
        args=record.args

        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, separator, _=args[2].partition("?")

            # 끝 슬래시는 무시하고 비교한다 - Starlette 가 슬래시 리다이렉트를 하기 전에도 쿼리가 줄에 남지 않게
            if separator and path.rstrip("/") in QUIET_QUERY_PATHS:
                record.args=(*args[:2], path, *args[3:])

        return True


# 접근 로그 필터를 uvicorn.access 로거에 한 번만 붙인다
def access_log_install() -> None:
    logger=logging.getLogger("uvicorn.access")

    if not any(isinstance(existing, Access_Log_Filter) for existing in logger.filters):
        logger.addFilter(Access_Log_Filter())
