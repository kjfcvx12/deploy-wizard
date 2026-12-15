import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.explains.scheme import Explain_Catalog_Item
from features.explains.services import Explain_Service

# 배포 오류 목록 문서를 규칙표(EXPLAIN_RULES)에서 만든다
#
# python scripts/gen_error_catalog.py          docs/deploy-errors.md 를 다시 쓴다
# python scripts/gen_error_catalog.py --check  쓰지 않고, 문서가 다르면 종료 코드 1

DOC_PATH=Path(__file__).resolve().parent.parent / "docs" / "deploy-errors.md"


# 목록을 마크다운 글로 - 요약은 제목, 원인은 본문, 조치는 번호 목록
def render_catalog_markdown(items:list[Explain_Catalog_Item]) -> str:
    lines=["<!-- 생성 파일 - 규칙은 `features/explains/services.py` 에서 고친다. `python scripts/gen_error_catalog.py` 로 다시 만든다 -->",
           "",
           "# 배포 오류 목록",
           "",
           f"배포 중에 만날 수 있는 오류 {len(items)}가지와 원인·조치입니다.",
           ""]

    for item in items:
        lines.append(f"## {item.summary}")
        lines.append("")
        lines.append(item.cause)
        lines.append("")
        for number, action in enumerate(item.actions, start=1):
            lines.append(f"{number}. {action}")
        if item.actions:
            lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


# 문서 쓰기 또는 확인
def main(argv:list[str]) -> int:
    text=render_catalog_markdown(Explain_Service.services_explain_catalog())

    if "--check" in argv:
        current=DOC_PATH.read_bytes().decode("utf-8").replace("\r\n", "\n") if DOC_PATH.is_file() else ""
        if current != text:
            print("docs/deploy-errors.md 가 규칙표와 다릅니다. python scripts/gen_error_catalog.py 를 실행하세요.")
            return 1
        return 0

    DOC_PATH.write_bytes(text.encode("utf-8"))
    print(f"{DOC_PATH} 를 썼습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
