import json
import sqlite3

import pytest

from scripts.error_candidates import collect_candidates, read_issues_readonly


# 해설 json - source 만 의미 있다
def explain_json(source:str) -> str:
    return json.dumps({"summary": "요약", "cause": "원인", "actions": [], "source": source})


# 규칙으로 풀린 오류는 후보가 아니다
def test_rule_hits_are_excluded():
    issues=[("building", "docker build 실패", explain_json("rule")),
            ("building", "처음 보는 오류", explain_json("llm"))]

    result=collect_candidates(issues)

    assert len(result) == 1
    assert result[0].sample == "처음 보는 오류"


# 같은 단계·같은 문구는 한 줄로 묶어 센다 (공백·대소문자 차이는 같은 오류), 많이 나온 순
def test_same_signature_is_grouped_and_counted():
    issues=[("building", "Boom  X", explain_json("llm")),
            ("building", "boom x", None),
            ("building", "BOOM X", explain_json("none")),
            ("pushing", "other", explain_json("llm"))]

    result=collect_candidates(issues)

    assert [c.count for c in result] == [3, 1]
    assert result[0].step == "building"
    assert result[0].signature != result[1].signature


# 표본은 마스킹을 거치고 300자로 자른다
def test_sample_is_masked():
    secret="ghp_" + "a" * 36
    result=collect_candidates([("cloning", f"실패 token={secret} " + "x" * 400, None)])

    assert secret not in result[0].sample
    assert len(result[0].sample) <= 300


# 입력이 없으면 빈 목록
def test_empty_input_returns_empty():
    assert collect_candidates([]) == []


# 깨진 해설 json 은 규칙으로 풀린 것이 아니니 후보로 본다
def test_broken_explain_json_counts_as_candidate():
    assert len(collect_candidates([("building", "x", "{not json")])) == 1


# DB 는 읽기 전용으로 열려 아무것도 쓰지 못한다 (시험 DB 파일로만)
def test_read_issues_is_read_only(tmp_path):
    path=tmp_path / "t.db"
    con=sqlite3.connect(path)
    con.execute("CREATE TABLE deploy_issues (step TEXT, error_msg TEXT, explain TEXT)")
    con.execute("INSERT INTO deploy_issues VALUES ('building','e',NULL)")
    con.commit()
    con.close()

    assert read_issues_readonly(str(path)) == [("building", "e", None)]

    with pytest.raises(sqlite3.OperationalError):
        con=sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        con.execute("DELETE FROM deploy_issues")
