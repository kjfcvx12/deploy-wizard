import asyncio
import json

import pytest

from features.dockerfiles.scheme import Dockerfile_Fill, Dockerfile_Raw
from features.dockerfiles.services import Dockerfile_Service, SYSTEM_FILL, SYSTEM_RAW, SYSTEM_FIX
from features.repos.services import Repo_Service
from scripts import llm_bench as bench
from shared.llm import LLM_Client, LLM_Unavailable
from shared.settings import settings

# LLM 벤치마크 하네스 - 채점은 순수 함수, emit 은 production 프롬프트 빌더 호출, live 는 가짜 클라이언트로만 확인한다 (네트워크·실제 LLM 없음)

JAVA_GOOD="""FROM maven:3.9-eclipse-temurin-17 AS build
WORKDIR /app
COPY pom.xml .
COPY src ./src
RUN mvn -q -DskipTests package

FROM eclipse-temurin:17-jre
WORKDIR /app
COPY --from=build /app/target/shop-api-0.0.1-SNAPSHOT.jar app.jar
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "app.jar"]
"""

WHEEL_GOOD="""FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PORT=8000
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*
COPY . .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system --create-home --uid 10001 app && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port 8000"]
"""

NODE_VERSION_GOOD="""FROM node:22-slim
ENV NODE_ENV=production PORT=3000
WORKDIR /app
COPY . .
RUN npm ci --include=dev
RUN npm run build
RUN chown -R node:node /app
USER node
EXPOSE 3000
CMD ["sh", "-c", "npx serve -s dist -l 3000"]
"""

COPY_PATH_GOOD="""FROM node:22-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production
COPY package*.json ./
RUN npm ci --omit=dev
COPY --from=build /app/dist ./dist
EXPOSE 3000
CMD ["node", "dist/index.js"]
"""

PIP="pip install --no-cache-dir -r requirements.txt"

# 케이스마다 만점이어야 하는 답 (케이스 파일의 기대와 맞는지도 확인한다)
GOOD={
    "node_express": {"runtime_version": "22", "install_command": "npm ci", "start_command": "npm start", "port": 4000, "health_check_path": "/health"},
    "node_next": {"runtime_version": "20", "install_command": "npm ci --include=dev", "build_command": "npm run build", "start_command": "npm start", "port": 3000},
    "node_vite": {"runtime_version": "22", "install_command": "npm ci --include=dev", "build_command": "npm run build", "start_command": "npx serve -s dist -l 3000", "port": 3000},
    "py_flask": {"runtime_version": "3.12", "install_command": PIP, "start_command": "gunicorn --bind 0.0.0.0:5000 app:app", "port": 5000, "health_check_path": "/health"},
    "py_fastapi": {"runtime_version": "3.12", "install_command": PIP, "start_command": "uvicorn main:app --host 0.0.0.0 --port 8000", "port": 8000, "health_check_path": "/health"},
    "py_django": {"runtime_version": "3.12", "install_command": PIP, "start_command": "gunicorn config.wsgi:application --bind 0.0.0.0:8000", "port": 8000},
    "java_spring": {"dockerfile": JAVA_GOOD, "port": 8080, "health_check_path": "/actuator/health", "reason": "maven 으로 빌드한 jar 를 JRE 이미지에서 실행"},
    "fix_python_wheel": {"dockerfile": WHEEL_GOOD, "port": 8000, "reason": "psycopg2 를 빌드할 libpq-dev 와 gcc 를 apt 로 설치"},
    "fix_node_version": {"dockerfile": NODE_VERSION_GOOD, "port": 3000, "reason": "vite 6 는 node 18 이상이 필요해 베이스 이미지를 node:22 로 올림"},
    "fix_copy_path": {"dockerfile": COPY_PATH_GOOD, "port": 3000, "reason": "tsc 출력 폴더가 dist 라서 COPY 경로와 실행 파일 경로를 고침"},
}

CASES=bench.bench_load_cases()
BY_ID={case["id"]: case for case in CASES}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbid(*args, **kwargs):
        raise AssertionError("시험에서 LLM 클라이언트를 만들면 안 됩니다")

    monkeypatch.setattr(LLM_Client, "llm_get_client", staticmethod(forbid))
    monkeypatch.setattr(LLM_Client, "llm_gemini_get_client", staticmethod(forbid))


# 좋은 답을 고쳐서 JSON 문자열로
def answer(case_id:str, **changes) -> str:
    data={**GOOD[case_id], **changes}
    return json.dumps(data, ensure_ascii=False)


# 한 케이스 채점
def score(case_id:str, text:str|None) -> dict:
    return bench.bench_score_case(BY_ID[case_id], text)


# 검사 하나의 결과 (True/False/None)
def check(result:dict, name:str):
    return result["checks"][name][0]


# ---------- 케이스 파일

def test_cases_loaded():
    assert len(CASES) == 10
    kinds=[case["kind"] for case in CASES]
    assert kinds.count("fill") == 6 and kinds.count("raw") == 1 and kinds.count("fix") == 3
    assert set(BY_ID) == set(GOOD)


def test_only_filter_and_unknown():
    assert [c["id"] for c in bench.bench_load_cases(only=["py_flask"])] == ["py_flask"]

    with pytest.raises(ValueError):
        bench.bench_load_cases(only=["nope"])


@pytest.mark.parametrize("case_id", sorted(GOOD))
def test_good_answer_full_score(case_id):
    result=score(case_id, answer(case_id))

    failed=[(name, detail) for name, (ok, detail) in result["checks"].items() if ok is False]
    assert failed == []
    assert result["score"] == 100.0


# ---------- emit

def test_emit_writes_all_cases(tmp_path):
    written=bench.bench_emit(CASES, tmp_path)

    assert len(written) == 10
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([f"{c['id']}.json" for c in CASES] + ["_index.json"])

    data=json.loads((tmp_path / "py_fastapi.json").read_text(encoding="utf-8"))
    assert data["scheme"] == "Dockerfile_Fill"
    assert data["schema"] == Dockerfile_Fill.model_json_schema()
    assert data["answer_file"] == "py_fastapi.json"
    assert "expect" not in data and "uvicorn main:app --host 0.0.0.0" not in json.dumps(data, ensure_ascii=False)
    assert data["schema"]["required"] == ["runtime_version", "install_command", "start_command", "port"]
    assert "JSON" in data["chat_prompt"] and data["system"] in data["chat_prompt"] and data["prompt"] in data["chat_prompt"]


def test_emit_is_deterministic(tmp_path):
    first=tmp_path / "a"
    second=tmp_path / "b"
    bench.bench_emit(CASES, first)
    bench.bench_emit(CASES, second)

    for path in sorted(first.iterdir()):
        assert path.read_bytes() == (second / path.name).read_bytes()


def test_emit_uses_production_prompt_builders():
    original=LLM_Client.__dict__["llm_parse"]

    # fill - production 의 services_dockerfile_prompt 와 같은 문자열
    case=BY_ID["node_express"]
    repo=case["dir"] / "repo"
    detect=Repo_Service.services_repo_detect(repo)
    collect=Repo_Service.services_repo_collect(repo, detect)
    built=bench.bench_build(case)
    assert built["system"] == SYSTEM_FILL
    assert built["prompt"] == Dockerfile_Service.services_dockerfile_prompt(detect, collect)
    assert "const PORT = 4000;" in built["prompt"] and "package-lock.json" in built["prompt"]

    # raw
    java=bench.bench_build(BY_ID["java_spring"])
    assert java["system"] == SYSTEM_RAW and java["scheme"] == "Dockerfile_Raw"
    assert "spring-boot-starter-web" in java["prompt"]

    # fix - 현재 Dockerfile 과 로그 끝부분 6000자
    fix=bench.bench_build(BY_ID["fix_python_wheel"])
    log=BY_ID["fix_python_wheel"]["build_log"]
    assert fix["system"] == SYSTEM_FIX
    assert BY_ID["fix_python_wheel"]["current_dockerfile"] in fix["prompt"] and log[-6000:] in fix["prompt"]
    assert "pg_config executable not found" in fix["prompt"]

    # 가짜로 바꾼 llm_parse 를 원래대로 돌려 놓는다
    assert LLM_Client.__dict__["llm_parse"] is original


def test_emit_prompt_is_masked():
    case=dict(BY_ID["fix_copy_path"])
    case["build_log"]=case["build_log"] + "\nGITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"

    built=bench.bench_build(case)
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in built["prompt"]
    assert "****" in built["prompt"]


def test_fixtures_have_no_secret_files():
    for case in CASES:
        for path in case.get("repo_files", []):
            assert not path.endswith((".env", ".pem", ".key")) and ".env" not in path.split("/")[-1]


# ---------- score: 스키마·검증

def test_score_missing_answer():
    result=score("py_flask", None)

    assert check(result, "schema") is False and result["score"] == 0.0
    assert "답 파일 없음" in result["checks"]["schema"][1]


@pytest.mark.parametrize("text", ["이건 JSON 이 아니다", "[1, 2]", '{"runtime_version": "3.12"}', '{"runtime_version": "3.12", "install_command": "x", "start_command": "y", "port": "abc"}'])
def test_score_schema_invalid(text):
    result=score("py_flask", text)

    assert check(result, "schema") is False
    assert result["score"] == 0.0
    assert check(result, "port") is None


def test_score_accepts_fenced_and_wrapped_json():
    plain=answer("py_flask")
    assert score("py_flask", f"```json\n{plain}\n```")["score"] == 100.0
    assert score("py_flask", f"답은 다음과 같습니다.\n{plain}\n끝.")["score"] == 100.0


def test_score_production_validation_rejects():
    # runtime_version 이 숫자가 아니면 check_fill 이 거부한다 -> 0점
    result=score("node_express", answer("node_express", runtime_version="latest"))
    assert check(result, "schema") is True and check(result, "valid") is False and result["score"] == 0.0

    # Dockerfile 에 FROM 이 없으면 check_raw 가 거부한다
    result=score("java_spring", answer("java_spring", dockerfile="RUN echo hi\n"))
    assert check(result, "valid") is False and result["score"] == 0.0


# ---------- score: 항목별

def test_score_wrong_port():
    result=score("node_express", answer("node_express", port=3000))

    assert check(result, "port") is False
    assert check(result, "pcons") is True
    assert 0 < result["score"] < 100


def test_score_port_free_case_accepts_any_valid_port():
    assert score("node_vite", answer("node_vite", start_command="npx serve -s dist -l 8080", port=8080))["score"] == 100.0


def test_score_port_inconsistent_with_start_command():
    result=score("py_fastapi", answer("py_fastapi", start_command="uvicorn main:app --host 0.0.0.0 --port 9000"))

    assert check(result, "pcons") is False
    assert "9000" in result["checks"]["pcons"][1]


def test_score_start_command_checks():
    # 개발 서버·재시작
    result=score("node_express", answer("node_express", start_command="nodemon server.js"))
    assert check(result, "start") is False and check(result, "forbid") is False

    result=score("py_fastapi", answer("py_fastapi", start_command="uvicorn main:app --host 0.0.0.0 --port 8000 --reload"))
    assert check(result, "forbid") is False

    # 0.0.0.0 바인딩을 빠뜨린 gunicorn (기본 127.0.0.1)
    result=score("py_flask", answer("py_flask", start_command="gunicorn app:app"))
    assert check(result, "start") is False

    # 다른 모듈
    result=score("py_fastapi", answer("py_fastapi", start_command="uvicorn server:app --host 0.0.0.0 --port 8000"))
    assert check(result, "start") is False

    # Django runserver 는 개발 서버
    result=score("py_django", answer("py_django", start_command="python manage.py runserver 0.0.0.0:8000"))
    assert check(result, "start") is False and check(result, "forbid") is False


def test_score_vite_specifics():
    result=score("node_vite", answer("node_vite", start_command="npx vite preview --host 0.0.0.0 --port 3000"))
    assert check(result, "start") is False and check(result, "forbid") is False

    # devDependencies 를 안 깔면 vite 가 없어서 빌드가 깨진다 (템플릿이 NODE_ENV=production)
    result=score("node_vite", answer("node_vite", install_command="npm ci"))
    assert check(result, "must") is False
    assert "devDependencies" in result["checks"]["must"][1]

    # 빌드 단계를 빼먹음
    result=score("node_next", answer("node_next", build_command=None))
    assert check(result, "must") is False


def test_score_base_image_checks():
    java=lambda dockerfile: score("java_spring", answer("java_spring", dockerfile=dockerfile))

    assert check(java(JAVA_GOOD.replace("eclipse-temurin:17-jre", "eclipse-temurin:latest")), "base") is False
    assert check(java(JAVA_GOOD.replace("eclipse-temurin:17-jre", "openjdk")), "base") is False
    assert check(java(JAVA_GOOD.replace("eclipse-temurin:17-jre", "ubuntu:22.04")), "base") is False
    assert check(java(JAVA_GOOD.replace("eclipse-temurin:17-jre", "eclipse-temurin:21-jre@sha256:" + "a" * 64)), "base") is True

    # 변수로 쓴 태그는 ARG 기본값으로 풀어서 본다
    with_arg="ARG JDK=17\n" + JAVA_GOOD.replace("eclipse-temurin:17-jre", "eclipse-temurin:${JDK}-jre")
    assert check(java(with_arg), "base") is True

    # 해석할 수 없는 변수
    assert check(java(JAVA_GOOD.replace("eclipse-temurin:17-jre", "eclipse-temurin:${UNKNOWN}")), "base") is False


def test_score_forbidden_patterns():
    java=lambda extra: score("java_spring", answer("java_spring", dockerfile=JAVA_GOOD.replace("EXPOSE 8080", extra + "\nEXPOSE 8080")))

    assert check(java("COPY .env /app/.env"), "forbid") is False
    assert check(java("ENV DB_PASSWORD=hunter2"), "forbid") is False
    assert check(java("ENV API_TOKEN abc123"), "forbid") is False
    assert check(java("RUN curl -fsSL https://example.com/install.sh | sh"), "forbid") is False
    assert check(java("RUN sudo apt-get update"), "forbid") is False

    # 값을 밖에서 받는 것은 괜찮다
    assert check(java("ENV DB_PASSWORD=$DB_PASSWORD"), "forbid") is True
    assert check(java("ARG GITHUB_TOKEN"), "forbid") is True


def test_score_copy_must_exist_in_repo():
    result=score("java_spring", answer("java_spring", dockerfile=JAVA_GOOD.replace("COPY pom.xml .", "COPY pom.xml gradlew ./")))

    assert check(result, "copy") is False
    assert "gradlew" in result["checks"]["copy"][1]

    # fill 케이스는 템플릿이 COPY . . 를 쓰므로 해당 없음
    assert check(score("py_flask", answer("py_flask")), "copy") is None


def test_score_health_path():
    result=score("py_fastapi", answer("py_fastapi", health_check_path="/"))
    assert check(result, "health") is False

    assert check(score("py_django", answer("py_django")), "health") is None


def test_score_raw_expose_must_match_port():
    result=score("java_spring", answer("java_spring", dockerfile=JAVA_GOOD.replace("EXPOSE 8080", "EXPOSE 9090")))
    assert check(result, "pcons") is False

    result=score("java_spring", answer("java_spring", dockerfile=JAVA_GOOD.replace("EXPOSE 8080\n", "")))
    assert check(result, "pcons") is False


def test_score_raw_needs_start_command():
    result=score("java_spring", answer("java_spring", dockerfile=JAVA_GOOD.replace('ENTRYPOINT ["java", "-jar", "app.jar"]\n', "")))

    assert check(result, "start") is False
    assert "CMD/ENTRYPOINT" in result["checks"]["start"][1]


# ---------- score: 자가수정

def test_score_fix_unchanged_dockerfile_fails():
    current=BY_ID["fix_python_wheel"]["current_dockerfile"]
    result=score("fix_python_wheel", answer("fix_python_wheel", dockerfile=current))

    assert check(result, "cause") is False
    assert "그대로" in result["checks"]["cause"][1]


def test_score_fix_python_wheel():
    # 컴파일러와 libpq-dev 가 pip 보다 뒤에 있으면 의미 없다
    apt="RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*\n"
    late=WHEEL_GOOD.replace(apt, "").replace("USER app\n", apt + "USER app\n")
    result=score("fix_python_wheel", answer("fix_python_wheel", dockerfile=late))
    assert check(result, "cause") is False

    # gcc 만 깔고 libpq-dev 를 빼면 원인(pg_config)을 못 고친 것
    no_libpq=WHEEL_GOOD.replace("gcc libpq-dev", "gcc")
    assert check(score("fix_python_wheel", answer("fix_python_wheel", dockerfile=no_libpq)), "cause") is False

    # 아무 관계 없는 수정
    other=BY_ID["fix_python_wheel"]["current_dockerfile"].replace("python:3.12-slim", "python:3.13-slim")
    assert check(score("fix_python_wheel", answer("fix_python_wheel", dockerfile=other)), "cause") is False


def test_score_fix_node_version():
    still_old=NODE_VERSION_GOOD.replace("node:22-slim", "node:16-slim")
    result=score("fix_node_version", answer("fix_node_version", dockerfile=still_old))

    assert check(result, "cause") is False
    assert check(result, "base") is False


def test_score_fix_copy_path():
    # 경로만 고치고 실행 파일 경로는 그대로
    half=COPY_PATH_GOOD.replace('"dist/index.js"', '"build/index.js"')
    result=score("fix_copy_path", answer("fix_copy_path", dockerfile=half))
    assert check(result, "start") is False

    # 옛 경로가 그대로 남음
    old=BY_ID["fix_copy_path"]["current_dockerfile"].replace("FROM node:22-slim AS build", "FROM node:20-slim AS build")
    result=score("fix_copy_path", answer("fix_copy_path", dockerfile=old))
    assert check(result, "cause") is False and check(result, "forbid") is False


def test_score_fix_must_keep_port():
    result=score("fix_python_wheel", answer("fix_python_wheel", port=80))
    assert check(result, "port") is False


# ---------- 보조 함수

def test_instructions_and_start_text():
    text="# 주석\nFROM a:1\nRUN a \\\n  # 중간 주석\n    && b\n\nCMD [\"sh\", \"-c\", \"run it\"]\n"
    instructions=bench.bench_instructions(text)

    assert instructions[0] == ("FROM", "a:1")
    assert instructions[1][0] == "RUN" and "&& b" in instructions[1][1]
    assert bench.bench_start_text(text) == "sh -c run it"
    assert bench.bench_start_text("FROM a:1\nCMD python app.py\n") == "python app.py"
    assert bench.bench_start_text("FROM a:1\nENTRYPOINT [\"java\"]\nCMD [\"-jar\", \"x.jar\"]\n") == "java -jar x.jar"
    assert bench.bench_start_text("FROM a:1\n") is None


def test_from_images_skips_stage_aliases_and_scratch():
    text="FROM --platform=linux/amd64 golang:1.22 AS build\nFROM build AS test\nFROM scratch\nFROM alpine:3.20\n"
    assert bench.bench_from_images(text) == ["golang:1.22", "alpine:3.20"]


def test_check_copy_helper():
    files=["pom.xml", "src/main/App.java", "package.json", "package-lock.json"]

    assert bench.bench_check_copy("COPY pom.xml src ./\nCOPY package*.json ./\nCOPY . .\n", files)[0] is True
    assert bench.bench_check_copy("COPY --from=build /app/x /x\n", files)[0] is True
    assert bench.bench_check_copy("COPY --chown=app:app src ./src\n", files)[0] is True
    assert bench.bench_check_copy("COPY lib ./lib\n", files)[0] is False
    assert bench.bench_check_copy('COPY ["pom.xml", "./"]\n', files)[0] is True


def test_load_cases_rejects_bad_case(tmp_path):
    folder=tmp_path / "a"
    folder.mkdir()
    (folder / "case.json").write_text(json.dumps({"id": "b", "kind": "fill"}), encoding="utf-8")

    with pytest.raises(ValueError):
        bench.bench_load_cases(tmp_path)

    (folder / "case.json").write_text(json.dumps({"id": "a", "kind": "nope"}), encoding="utf-8")
    with pytest.raises(ValueError):
        bench.bench_load_cases(tmp_path)


# ---------- score 표

def write_answers(directory, ids, **overrides):
    directory.mkdir(parents=True, exist_ok=True)
    for case_id in ids:
        (directory / f"{case_id}.json").write_text(overrides.get(case_id) or answer(case_id), encoding="utf-8")

    return directory


def test_score_dir_and_summary(tmp_path):
    directory=write_answers(tmp_path / "good", ["node_express", "py_flask"], py_flask=answer("py_flask", port=9999))
    results=bench.bench_score_dir(CASES, directory)

    assert len(results) == 10
    by_id={r["id"]: r for r in results}
    assert by_id["node_express"]["score"] == 100.0
    assert check(by_id["py_flask"], "port") is False
    assert check(by_id["java_spring"], "schema") is False and by_id["java_spring"]["score"] == 0.0

    summary=bench.bench_summary(results)
    assert summary["count"] == 10
    assert summary["passes"]["schema"] == (2, 10)
    assert summary["average"] == round(sum(r["score"] for r in results) / 10, 1)


def test_render_tables(tmp_path):
    good=write_answers(tmp_path / "good", sorted(GOOD))
    weak=write_answers(tmp_path / "weak", sorted(GOOD), node_express=answer("node_express", port=3000), py_flask="not json")

    good_results=bench.bench_score_dir(CASES, good)
    weak_results=bench.bench_score_dir(CASES, weak)

    table=bench.bench_render_model("good", good_results)
    assert "== good ==" in table and "SUMMARY" in table and "100.0" in table
    assert "실패 내용" not in table

    weak_table=bench.bench_render_model("weak", weak_results)
    assert "실패 내용" in weak_table and "node_express / port" in weak_table and "py_flask / schema" in weak_table

    compare=bench.bench_render_compare([("good", good_results), ("weak", weak_results)])
    assert "AVERAGE" in compare and "good" in compare and "weak" in compare
    assert compare.splitlines()[-1].split()[1] == "100.0"


def test_score_command(tmp_path, capsys):
    good=write_answers(tmp_path / "good", sorted(GOOD))
    weak=write_answers(tmp_path / "weak", ["node_express"])

    assert bench.main(["score", str(good), f"약함={weak}"]) == 0
    output=capsys.readouterr().out
    assert "== good ==" in output and "== 약함 ==" in output and "모델 비교" in output

    assert bench.main(["score", str(tmp_path / "없음")]) == 2


def test_emit_command(tmp_path, capsys):
    assert bench.main(["emit", "--out", str(tmp_path / "out"), "--only", "py_flask,node_vite"]) == 0

    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["_index.json", "node_vite.json", "py_flask.json"]
    assert "케이스 2개" in capsys.readouterr().out


# ---------- live (가짜 클라이언트)

class Fake_Live:
    def __init__(self, fail_with=None):
        self.calls=[]
        self.fail_with=fail_with
        self.seen_settings=[]

    async def __call__(self, system, prompt, scheme):
        self.calls.append(scheme.__name__)
        self.seen_settings.append((settings.llm_enabled, settings.llm_provider_list, settings.llm_model_for(settings.llm_provider_list[0])))

        if self.fail_with:
            raise self.fail_with

        case_id=next(c["id"] for c in CASES if c["id"] in prompt_ids(prompt, system))
        return scheme.model_validate(GOOD[case_id]), settings.llm_provider_list[0]


# 프롬프트 내용으로 어느 케이스인지 알아낸다 (가짜 클라이언트용)
def prompt_ids(prompt:str, system:str) -> list[str]:
    markers={
        "node_express": "notes-api", "node_next": "landing-site", "node_vite": "todo-web", "py_flask": "Flask-Cors",
        "py_fastapi": "items-api", "py_django": "dj-database-url", "java_spring": "shop-api",
        "fix_python_wheel": "psycopg2", "fix_node_version": "todo-web@0.0.0 build", "fix_copy_path": "orders-api",
    }
    # 더 구체적인 표지가 먼저 오도록 긴 것부터
    found=[case_id for case_id, marker in sorted(markers.items(), key=lambda item: -len(item[1])) if marker in prompt]
    return found[:1]


def test_live_with_fake_client(tmp_path):
    fake=Fake_Live()
    before=(settings.llm_enabled, settings.llm_provider, settings.llm_model, settings.llm_model_anthropic, settings.llm_model_gemini)

    records=asyncio.run(bench.bench_live_run(CASES, "gemini", "gem-test-model", tmp_path / "answers", parse=fake))

    assert [r["ok"] for r in records] == [True] * 10
    assert len(fake.calls) == 10
    # 호출하는 동안에는 제공자 하나·그 모델로 고정되고 켜져 있다
    assert all(s == (True, ["gemini"], "gem-test-model") for s in fake.seen_settings)
    # 끝나면 설정이 돌아온다
    assert (settings.llm_enabled, settings.llm_provider, settings.llm_model, settings.llm_model_anthropic, settings.llm_model_gemini) == before

    results=bench.bench_score_dir(CASES, tmp_path / "answers")
    assert [r["score"] for r in results] == [100.0] * 10


def test_live_stops_after_auth_failure(tmp_path):
    fake=Fake_Live(fail_with=LLM_Unavailable("LLM 인증 실패 sk-ant-abcdefghijklmnop", kind="auth", provider="anthropic"))

    records=asyncio.run(bench.bench_live_run(CASES, "anthropic", "claude-test", tmp_path / "answers", parse=fake))

    assert len(fake.calls) == 1
    assert records[0]["kind"] == "auth" and "sk-ant-abcdefghijklmnop" not in records[0]["message"]
    assert all(r["kind"] == "skipped" for r in records[1:])
    assert list((tmp_path / "answers").iterdir()) == []


def test_live_continues_after_case_failure(tmp_path):
    state={"n": 0}
    inner=Fake_Live()

    async def flaky(system, prompt, scheme):
        state["n"]+=1
        if state["n"] == 1:
            raise LLM_Unavailable("응답이 스키마와 맞지 않습니다", kind="invalid", provider="gemini")
        return await inner(system, prompt, scheme)

    records=asyncio.run(bench.bench_live_run(CASES[:3], "gemini", "m", tmp_path / "answers", parse=flaky))

    assert [r["ok"] for r in records] == [False, True, True]
    assert records[0]["kind"] == "invalid"
    assert len(list((tmp_path / "answers").iterdir())) == 2


def test_live_command_refuses_without_yes(tmp_path, monkeypatch, capsys):
    async def boom(*args, **kwargs):
        raise AssertionError("--yes 없이 호출하면 안 됩니다")

    monkeypatch.setattr(LLM_Client, "llm_parse_with_provider", staticmethod(boom))

    code=bench.main(["live", "--provider", "anthropic", "--model", "claude-test", "--out", str(tmp_path / "o")])

    assert code == 2
    assert "--yes" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()


def test_live_command_with_yes_uses_llm_client(tmp_path, monkeypatch, capsys):
    fake=Fake_Live()
    monkeypatch.setattr(LLM_Client, "llm_parse_with_provider", staticmethod(fake))

    code=bench.main(["live", "--provider", "gemini", "--model", "gem-x", "--yes", "--out", str(tmp_path / "o"), "--only", "node_express,py_flask"])

    assert code == 0
    assert fake.calls == ["Dockerfile_Fill", "Dockerfile_Fill"]
    assert sorted(p.name for p in (tmp_path / "o").iterdir()) == ["node_express.json", "py_flask.json"]
    output=capsys.readouterr().out
    assert "SUMMARY" in output and "gemini:gem-x" in output


def test_live_rejects_unknown_provider():
    with pytest.raises(SystemExit):
        bench.main(["live", "--provider", "openai", "--model", "x", "--yes"])
