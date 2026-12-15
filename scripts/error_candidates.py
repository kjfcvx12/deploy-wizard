import json
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.explains.services import Explain_Service
from shared.masking import mask_text

# 규칙에 없는 오류 후보를 모은다 - deploy_issues 중 해설이 규칙이 아닌(LLM·없음) 것을 단계·문구로 묶어 센다
# 규칙 추가는 사람이 검토해서 한다 (하드 룰 4). 이 스크립트는 DB 를 읽기만 하고 아무것도 바꾸지 않는다
#
# python scripts/error_candidates.py --db <sqlite 파일>   DB 경로는 꼭 지정한다 (기본값 없음)


@dataclass
class Candidate:
    signature: str
    step: str
    count: int
    sample: str


# 해설 json 이 규칙으로 풀린 것인지 - 깨졌거나 없으면 규칙이 아니다
def is_rule_hit(explain_json:str|None) -> bool:
    if not explain_json:
        return False
    try:
        return json.loads(explain_json).get("source") == "rule"
    except (ValueError, AttributeError):
        return False


# 오류들을 후보로 - (단계, 오류 문구, 해설 json) 목록에서 규칙으로 풀린 것을 빼고 묶는다
def collect_candidates(issues:list[tuple[str, str, str|None]]) -> list[Candidate]:
    groups:dict[str, Candidate]={}

    for step, error_msg, explain_json in issues:
        if is_rule_hit(explain_json):
            continue

        signature=Explain_Service.services_explain_signature(step, error_msg)
        if signature in groups:
            groups[signature].count+=1
        else:
            groups[signature]=Candidate(signature=signature, step=step, count=1, sample=mask_text(error_msg)[:300])

    return sorted(groups.values(), key=lambda c: c.count, reverse=True)


# DB 를 읽기 전용으로 열어 오류 목록을 가져온다
def read_issues_readonly(db_path:str) -> list[tuple[str, str, str|None]]:
    con=sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in con.execute("SELECT step, error_msg, explain FROM deploy_issues")]
    finally:
        con.close()


# 후보를 표로 출력
def main(argv:list[str]) -> int:
    if len(argv) != 2 or argv[0] != "--db":
        print("사용법: python scripts/error_candidates.py --db <sqlite 파일>")
        return 2

    candidates=collect_candidates(read_issues_readonly(argv[1]))
    if not candidates:
        print("규칙에 없는 오류 후보가 없습니다.")
        return 0

    print("횟수  단계          문구(마스킹, 앞 300자)")
    for c in candidates:
        print(f"{c.count:<5} {c.step:<13} {c.sample.replace(chr(10), ' ')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
