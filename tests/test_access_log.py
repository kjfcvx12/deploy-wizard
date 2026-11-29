import logging

from shared.access_log import Access_Log_Filter, access_log_install


# uvicorn 접근 로그 한 줄 - args 는 (클라이언트, 메서드, 경로, HTTP 버전, 상태)
def record_make(path:str) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1:1", "GET", path, "1.1", 302), None)


# GitHub 설치 시작·콜백 세 주소는 쿼리(t·code·state)를 지우고, 다른 주소는 그대로 둔다 - 줄 자체는 버리지 않는다
def test_access_log_filter_drops_callback_query():
    log_filter=Access_Log_Filter()

    for path in ("/api/accounts/github/start", "/api/accounts/github/callback", "/api/accounts/github/oauth-callback"):
        record=record_make(path + "?t=eyJticket&code=c0de&state=eyJsecret&installation_id=5")
        assert log_filter.filter(record) is True
        line=record.getMessage()
        assert path in line and "c0de" not in line and "eyJsecret" not in line and "eyJticket" not in line and "?" not in line

    other=record_make("/api/deploys?status=running")
    assert log_filter.filter(other) is True
    assert other.getMessage().count("/api/deploys?status=running") == 1

    # 끝에 슬래시가 붙은 주소(콜백 주소를 슬래시와 함께 등록한 경우)도 쿼리를 지운다 - 줄에는 받은 경로가 그대로 남는다 (최종 수정 m3)
    for path in ("/api/accounts/github/start/", "/api/accounts/github/start//", "/api/accounts/github/callback/", "/api/accounts/github/oauth-callback/", "/api/accounts/github/oauth-callback//"):
        record=record_make(path + "?t=eyJticket&code=c0de&state=eyJsecret")
        assert log_filter.filter(record) is True
        line=record.getMessage()
        assert path in line and "c0de" not in line and "eyJsecret" not in line and "eyJticket" not in line and "?" not in line

    near=record_make("/api/accounts/github/callback-x?code=keep")
    log_filter.filter(near)
    assert "code=keep" in near.getMessage()
    near=record_make("/api/accounts/github/start-x?t=keep")
    log_filter.filter(near)
    assert "t=keep" in near.getMessage()

    # 쿼리가 없거나 모양이 다른 기록도 깨지지 않는다
    plain=record_make("/api/accounts/github/callback")
    assert log_filter.filter(plain) is True and plain.getMessage().count("callback") == 1
    odd=logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "plain message", None, None)
    assert log_filter.filter(odd) is True and odd.getMessage() == "plain message"


# 설치 함수는 uvicorn.access 로거에 한 번만 붙고, 실제로 로거를 거친 기록의 쿼리가 지워진다
def test_access_log_install_once_and_effective():
    logger=logging.getLogger("uvicorn.access")
    before=[f for f in logger.filters if isinstance(f, Access_Log_Filter)]
    try:
        access_log_install()
        access_log_install()
        installed=[f for f in logger.filters if isinstance(f, Access_Log_Filter)]
        assert len(installed) == max(len(before), 1)

        seen=[]

        class Catch(logging.Handler):
            def emit(self, record):
                seen.append(record.getMessage())

        handler=Catch()
        logger.addHandler(handler)
        old_level=logger.level
        logger.setLevel(logging.INFO)
        try:
            logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/accounts/github/oauth-callback?code=c0de&state=s", "1.1", 302)
            logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/accounts/github/start?t=eyJticket", "1.1", 302)
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)

        assert len(seen) == 2 and "c0de" not in seen[0] and "oauth-callback" in seen[0]
        assert "eyJticket" not in seen[1] and "/api/accounts/github/start" in seen[1]

    finally:
        for f in logger.filters[:]:
            if isinstance(f, Access_Log_Filter) and f not in before:
                logger.removeFilter(f)
