from pathlib import Path

from scripts.gen_error_catalog import render_catalog_markdown, DOC_PATH
from features.explains.services import Explain_Service

# 배포 오류 목록 문서 - 규칙표에서 만든 생성 파일이라, 규칙을 고치고 문서를 안 만들면 여기서 알려 준다


# 문서에 모든 요약이 들어간다
def test_render_contains_every_summary():
    items=Explain_Service.services_explain_catalog()
    text=render_catalog_markdown(items)

    assert all(item.summary in text for item in items)
    assert text.endswith("\n")


# 규칙이 없어도 깨지지 않는다
def test_render_empty_is_safe():
    assert render_catalog_markdown([]).endswith("\n")


# 문서가 규칙표와 같다 (다르면 python scripts/gen_error_catalog.py 를 다시 돌린다)
def test_doc_is_up_to_date():
    expected=render_catalog_markdown(Explain_Service.services_explain_catalog())

    assert Path(DOC_PATH).read_bytes().decode("utf-8").replace("\r\n", "\n") == expected
