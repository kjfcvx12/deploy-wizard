# 입력 검증 오류(422)의 영어 문구를 한국어로 바꾼다 - 화면이 detail 의 msg 를 그대로 사용자에게 보이기 때문
# 검증기가 직접 던진 한국어 문장(ValueError)은 "Value error, " 머리말만 떼고 그대로 쓴다


# 오류 한 건의 한국어 문장 - 모르는 종류는 일반 문장
def validation_message_ko(error: dict) -> str:
    kind = str(error.get("type", ""))
    ctx = error.get("ctx") or {}

    if kind == "value_error":
        text = str(error.get("msg", ""))
        return text.removeprefix("Value error, ") or "입력값이 올바르지 않습니다"
    if kind == "missing":
        return "필수 값이 빠졌습니다"
    if kind == "string_too_long":
        return f"{ctx.get('max_length', '')}자 이하로 입력해 주세요".strip()
    if kind == "string_too_short":
        return "값을 입력해 주세요" if ctx.get("min_length", 1) <= 1 else f"{ctx['min_length']}자 이상 입력해 주세요"
    if kind == "string_pattern_mismatch":
        return "형식이 올바르지 않습니다"
    if kind in ("int_parsing", "int_type", "int_from_float", "float_parsing", "float_type"):
        return "숫자로 입력해 주세요"
    if kind == "greater_than_equal":
        return f"{ctx.get('ge')} 이상이어야 합니다"
    if kind == "greater_than":
        return f"{ctx.get('gt')} 보다 커야 합니다"
    if kind == "less_than_equal":
        return f"{ctx.get('le')} 이하여야 합니다"
    if kind == "less_than":
        return f"{ctx.get('lt')} 보다 작아야 합니다"
    if kind in ("literal_error", "enum"):
        return "허용되지 않는 값입니다"
    if kind in ("json_invalid", "model_attributes_type", "dict_type"):
        return "요청 내용이 올바른 형식이 아닙니다"
    if kind in ("bool_parsing", "bool_type"):
        return "예/아니오 값이 올바르지 않습니다"

    return "입력값이 올바르지 않습니다"


# 오류 목록의 msg 만 한국어로 바꾼 사본 - 나머지 항목은 그대로
def validation_errors_ko(errors: list[dict]) -> list[dict]:
    return [{**error, "msg": validation_message_ko(error)} for error in errors]
