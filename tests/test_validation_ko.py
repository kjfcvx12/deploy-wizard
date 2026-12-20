from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from features.notifications.router import router_notification_validation_error
from shared.validation import validation_message_ko


class Body(BaseModel):
    label: str = Field(min_length=1, max_length=5)
    count: int = Field(ge=1)


def make_client() -> TestClient:
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, router_notification_validation_error)

    @app.post("/api/anything")
    def anything(body: Body):
        return {"ok": True}

    return TestClient(app)


# 영어 기본 문구 대신 한국어가 나온다 (화면이 msg 를 그대로 보인다)
def test_default_path_messages_are_korean():
    response = make_client().post("/api/anything", json={"label": "123456", "count": 0})
    assert response.status_code == 422
    messages = [item["msg"] for item in response.json()["detail"]]
    assert "5자 이하로 입력해 주세요" in messages
    assert "1 이상이어야 합니다" in messages


def test_missing_and_type_errors_are_korean():
    response = make_client().post("/api/anything", json={"count": "abc"})
    messages = [item["msg"] for item in response.json()["detail"]]
    assert "필수 값이 빠졌습니다" in messages
    assert "숫자로 입력해 주세요" in messages


# 검증기가 직접 던진 한국어 문장은 머리말만 뗀다
def test_value_error_keeps_the_custom_sentence():
    assert validation_message_ko({"type": "value_error", "msg": "Value error, 제목을(를) 입력해 주세요"}) == "제목을(를) 입력해 주세요"


def test_unknown_type_gets_a_generic_korean_sentence():
    assert validation_message_ko({"type": "something_new", "msg": "English"}) == "입력값이 올바르지 않습니다"
