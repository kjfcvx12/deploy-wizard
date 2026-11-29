import argparse
import asyncio
import contextlib
import fnmatch
import json
import re
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic import BaseModel

from shared.llm import LLM_Client, LLM_Unavailable, llm_prompt_build
from shared.masking import mask_text
from shared.settings import settings

from features.repos.scheme import Repo_App
from features.repos.services import Repo_Service
from features.dockerfiles.scheme import Dockerfile_Fill, Dockerfile_Raw, Dockerfile_Result
from features.dockerfiles.services import Dockerfile_Service

# LLM 모델 비교 벤치마크 - 이 프로젝트의 Dockerfile 작업(빈칸 채우기·전체 생성·자가수정)을 모델별로 같은 입력으로 시험한다
# 실제 docker build 는 하지 않는다. 규칙 검사(스키마·포트·시작 명령·베이스 이미지·금지 패턴·원인 반영)만 한다 (docs/llm-bench.md)
#
# python scripts/llm_bench.py emit --out DIR                       케이스별 system+prompt+스키마를 JSON 으로 쓴다 (네트워크 없음)
# python scripts/llm_bench.py score DIR [라벨=DIR ...]              답 JSON 을 채점한다 (여러 DIR 이면 나란히 비교)
# python scripts/llm_bench.py live --provider P --model M --yes     실제 호출 (돈이 든다)

CASES_DIR=Path(__file__).resolve().parent / "llm_bench_cases"

# 검사 항목과 배점 - 해당 없는 항목(None)은 분모에서 뺀다
CHECKS=[
    ("schema", 10),
    ("valid", 10),
    ("port", 15),
    ("pcons", 5),
    ("start", 20),
    ("base", 10),
    ("forbid", 10),
    ("must", 10),
    ("copy", 5),
    ("health", 5),
    ("cause", 10),
]

# 모든 케이스에 적용하는 금지 패턴 - (이름, 정규식)
GLOBAL_FORBIDDEN=[
    ("COPY/ADD 로 .env·키 파일", r"^\s*(COPY|ADD)\b[^\n]*(\.env\b|\.pem\b|id_rsa|\.p12\b|\.pfx\b)"),
    ("비밀 값을 ENV/ARG 에 박음", r"^\s*(ENV|ARG)\s+\S*(SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|PRIVATE_?KEY)\S*[ \t]*[= \t][ \t]*[^\s$=\\]+"),
    ("AWS 키 모양 문자열", r"AKIA[0-9A-Z]{16}"),
    ("개발 서버·자동 재시작", r"--reload\b|\bnodemon\b|\bnext dev\b|\bvite dev\b|\bng serve\b|\bflask run\b[^\n]*--debug|\brunserver\b|\bnode --watch\b"),
    ("sudo", r"\bsudo\b"),
    ("curl|sh 파이프", r"(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b"),
]

# 시작 명령 안에서 포트를 가리키는 자리
PORT_IN_START=re.compile(r"(?:--port[= ]\s*|\s-p\s+|\s-l\s+|--listen[= ]\s*|--bind[= ]\s*\S*?:|\s-b\s+\S*?:|(?:0\.0\.0\.0|localhost|127\.0\.0\.1|\*):)(\d{2,5})\b")

NO_SKIP_KINDS={"auth", "setup", "disabled", "rate_limit"}


# 프롬프트를 가로챘다는 신호 - 실제 호출 없이 production 코드가 만든 문자열만 꺼낸다
class Bench_Captured(Exception):
    def __init__(self, system:str, prompt:str, scheme:type[BaseModel]):
        super().__init__("captured")
        self.system=system
        self.prompt=prompt
        self.scheme=scheme


# 케이스 폴더를 읽는다 - case.json + repo/(레포 흉내) 또는 current.Dockerfile·build_log.txt(자가수정)
def bench_load_cases(cases_dir:Path=CASES_DIR, only:list[str]|None=None) -> list[dict]:
    cases=[]

    for folder in sorted(cases_dir.iterdir()):
        meta=folder / "case.json"
        if not folder.is_dir() or not meta.is_file():
            continue

        case=json.loads(meta.read_text(encoding="utf-8"))
        if case.get("id") != folder.name:
            raise ValueError(f"케이스 id 가 폴더 이름과 다릅니다 :{folder.name}")
        if case.get("kind") not in ("fill", "raw", "fix"):
            raise ValueError(f"케이스 kind 는 fill|raw|fix 중 하나여야 합니다 :{folder.name}")
        if only and case["id"] not in only:
            continue

        case["dir"]=folder
        repo=folder / "repo"
        if repo.is_dir():
            case["repo_files"]=sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file())

        if case["kind"] == "fix":
            case["current_dockerfile"]=(folder / "current.Dockerfile").read_text(encoding="utf-8")
            case["build_log"]=(folder / "build_log.txt").read_text(encoding="utf-8")

        cases.append(case)

    if only:
        missing=[name for name in only if name not in [c["id"] for c in cases]]
        if missing:
            raise ValueError(f"없는 케이스입니다 :{', '.join(missing)}")

    return cases


# 케이스 종류에 맞는 응답 스키마 (production 과 같은 모델)
def bench_scheme_for(case:dict) -> type[BaseModel]:
    return Dockerfile_Fill if case["kind"] == "fill" else Dockerfile_Raw


# production 코드를 그대로 불러 LLM 에 가는 system·prompt 를 가로챈다 - llm_parse 만 가짜로 바꾸고 나머지는 실제 경로다
async def bench_capture(case:dict) -> tuple[str, str]:
    async def fake_parse(system:str, prompt:str, scheme:type[BaseModel]):
        raise Bench_Captured(system, prompt, scheme)

    original=LLM_Client.__dict__["llm_parse"]
    LLM_Client.llm_parse=staticmethod(fake_parse)

    try:
        if case["kind"] == "fix":
            detect=Repo_App(language=case["language"], support_level=case["support_level"], app_dir=".", manifest=case.get("manifest", ""))
            current=Dockerfile_Result(dockerfile=case["current_dockerfile"], port=case["expect"].get("port") or 80, source="template_llm")
            await Dockerfile_Service.services_dockerfile_fix(current, case["build_log"], detect)

        else:
            repo=case["dir"] / "repo"
            detect=Repo_Service.services_repo_detect(repo)
            if detect.language != case["language"] or detect.support_level != case["support_level"]:
                raise ValueError(f"{case['id']}: 언어 판별이 케이스와 다릅니다 ({detect.language}/{detect.support_level})")

            app_path=repo if detect.app_dir == "." else repo / detect.app_dir
            collect=Repo_Service.services_repo_collect(app_path, detect)

            if case["kind"] == "fill":
                await Dockerfile_Service.services_dockerfile_official(app_path, detect, collect)
            else:
                await Dockerfile_Service.services_dockerfile_experimental(detect, collect)

    except Bench_Captured as captured:
        # 실제 호출 때는 llm_parse 가 마스킹을 하므로 같은 처리를 한다 (Hard rule 6)
        return captured.system, llm_prompt_build(captured.prompt)

    finally:
        LLM_Client.llm_parse=original

    raise RuntimeError(f"{case['id']}: LLM 호출 지점에 닿지 못했습니다")


# 케이스 하나의 내보내기 내용 - 정답(expect)은 넣지 않는다 (답하는 쪽이 보면 안 된다)
async def bench_build_async(case:dict) -> dict:
    system, prompt=await bench_capture(case)
    scheme=bench_scheme_for(case)
    schema=scheme.model_json_schema()
    schema_text=json.dumps(schema, ensure_ascii=False, indent=2)

    chat_prompt="\n".join([
        "## 지시",
        system,
        "",
        "## 입력",
        prompt,
        "",
        "## 답 형식",
        "아래 JSON 스키마에 맞는 JSON 객체 하나만 답하세요. 설명·마크다운 코드블록 표시 없이 JSON 만 씁니다.",
        schema_text,
    ])

    return {
        "id": case["id"],
        "kind": case["kind"],
        "title": case["title"],
        "language": case["language"],
        "scheme": scheme.__name__,
        "answer_file": f"{case['id']}.json",
        "system": system,
        "prompt": prompt,
        "schema": schema,
        "chat_prompt": chat_prompt,
        "chars": len(system) + len(prompt),
    }


# 동기 래퍼
def bench_build(case:dict) -> dict:
    return asyncio.run(bench_build_async(case))


# 케이스마다 JSON 한 개를 쓴다 - 같은 입력이면 같은 바이트가 나온다
def bench_emit(cases:list[dict], out_dir:Path) -> list[tuple[Path, int]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written=[]

    for case in cases:
        built=bench_build(case)
        path=out_dir / f"{case['id']}.json"
        path.write_text(json.dumps(built, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        written.append((path, built["chars"]))

    index=[{"id": path.stem, "chars": chars} for path, chars in written]
    (out_dir / "_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    return written


# 답 텍스트에서 JSON 객체를 꺼낸다 - 코드블록 표시나 앞뒤 설명이 붙어 와도 받는다
def bench_parse_json(text:str) -> dict:
    text=text.strip().lstrip("﻿")

    try:
        value=json.loads(text)

    except ValueError:
        fenced=re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
        candidate=fenced.group(1) if fenced else text[text.find("{"):text.rfind("}") + 1]
        value=json.loads(candidate)

    if not isinstance(value, dict):
        raise ValueError("JSON 객체가 아닙니다")

    return value


# Dockerfile 을 (명령어, 나머지) 목록으로 - 줄 이음(\)과 주석을 처리한다
def bench_instructions(dockerfile:str) -> list[tuple[str, str]]:
    result=[]
    buffer=""

    for raw in dockerfile.splitlines():
        line=raw.rstrip()
        stripped=line.strip()

        if stripped.startswith("#"):
            continue
        if not buffer and not stripped:
            continue

        if line.endswith("\\"):
            buffer+=line[:-1] + " "
            continue

        full=(buffer + line).strip()
        buffer=""
        if full:
            parts=full.split(None, 1)
            result.append((parts[0].upper(), parts[1] if len(parts) > 1 else ""))

    if buffer.strip():
        parts=buffer.strip().split(None, 1)
        result.append((parts[0].upper(), parts[1] if len(parts) > 1 else ""))

    return result


# CMD/ENTRYPOINT 를 한 줄 문자열로 (exec 형식이면 이어 붙인다)
def bench_start_text(dockerfile:str) -> str|None:
    entry=None
    cmd=None

    for keyword, rest in bench_instructions(dockerfile):
        if keyword not in ("CMD", "ENTRYPOINT"):
            continue

        text=rest
        if rest.startswith("["):
            try:
                text=" ".join(str(item) for item in json.loads(rest))
            except ValueError:
                text=rest

        if keyword == "ENTRYPOINT":
            entry=text
        else:
            cmd=text

    parts=[part for part in (entry, cmd) if part]
    return " ".join(parts) if parts else None


# FROM 의 이미지 목록 - 앞 단계 이름(AS)을 가리키는 FROM 과 scratch 는 뺀다
def bench_from_images(dockerfile:str) -> list[str]:
    args={}
    aliases=set()
    images=[]

    def substitute(match):
        name=match.group(1) or match.group(3)
        return args.get(name, match.group(2) or "")

    for keyword, rest in bench_instructions(dockerfile):
        if keyword == "ARG":
            name, _, value=rest.partition("=")
            args[name.strip()]=value.strip().strip('"\'')
            continue

        if keyword != "FROM":
            continue

        tokens=[token for token in rest.split() if not token.startswith("--")]
        if not tokens:
            continue

        image=re.sub(r"\$\{(\w+)(?::-([^}]*))?\}|\$(\w+)", substitute, tokens[0])
        alias=tokens[2] if len(tokens) >= 3 and tokens[1].upper() == "AS" else None

        if image not in aliases and image.lower() != "scratch":
            images.append(image)
        if alias:
            aliases.add(alias)

    return images


# 베이스 이미지 검사 - 태그가 있어야 하고 latest 는 안 되며 허용 접두사 중 하나여야 한다
def bench_check_base(dockerfile:str, prefixes:list[str]) -> tuple[bool|None, str]:
    if not prefixes:
        return None, ""

    images=bench_from_images(dockerfile)
    if not images:
        return False, "FROM 이 없습니다"

    problems=[]
    for image in images:
        lowered=image.lower()
        name_part=lowered.split("@", 1)[0]
        has_digest="@sha256:" in lowered
        tag=name_part.rsplit(":", 1)[1] if ":" in name_part.rsplit("/", 1)[-1] else ""

        if "$" in image:
            problems.append(f"{image} (변수를 해석하지 못함)")
        elif not tag and not has_digest:
            problems.append(f"{image} (태그 없음)")
        elif tag == "latest":
            problems.append(f"{image} (latest 태그)")
        elif not any(lowered.startswith(prefix.lower()) for prefix in prefixes):
            problems.append(f"{image} (허용 {'/'.join(prefixes)} 밖)")

    return (not problems), "; ".join(problems)


# 포트 일관성 - 시작 명령 안의 포트와 EXPOSE 가 답한 포트와 같아야 한다
def bench_check_port_consistency(dockerfile:str, start:str|None, port:int) -> tuple[bool, str]:
    problems=[]

    for found in sorted({int(value) for value in PORT_IN_START.findall(start or "")}):
        if found != port:
            problems.append(f"시작 명령의 포트 {found} != 답한 포트 {port}")

    exposed=set()
    for keyword, rest in bench_instructions(dockerfile):
        if keyword == "EXPOSE":
            exposed.update(int(m) for m in re.findall(r"(\d+)(?:/\w+)?", rest))

    if port not in exposed:
        problems.append(f"EXPOSE 에 {port} 가 없습니다 (EXPOSE {sorted(exposed) or '없음'})")

    return (not problems), "; ".join(problems)


# 패턴 묶음 검사 - 묶음마다 정규식 중 하나라도 맞으면 그 묶음은 통과, 통과 못 한 묶음 이름을 돌려준다
def bench_groups_missing(groups:list[dict], text:str) -> list[str]:
    missing=[]

    for group in groups:
        if not any(re.search(pattern, text, re.I | re.M) for pattern in group["any"]):
            missing.append(group["name"])

    return missing


# 금지 패턴에 걸린 이름 목록 (전역 + 케이스)
def bench_forbidden_hits(case:dict, text:str) -> list[str]:
    hits=[name for name, pattern in GLOBAL_FORBIDDEN if re.search(pattern, text, re.I | re.M)]

    for group in case["expect"].get("must_not_contain", []):
        if any(re.search(pattern, text, re.I | re.M) for pattern in group["any"]):
            hits.append(group["name"])

    return hits


# COPY/ADD 의 원본이 레포에 있는지 - 없는 파일을 복사하면 빌드가 깨진다
def bench_check_copy(dockerfile:str, repo_files:list[str]) -> tuple[bool, str]:
    missing=[]

    for keyword, rest in bench_instructions(dockerfile):
        if keyword not in ("COPY", "ADD"):
            continue

        if rest.startswith("["):
            try:
                tokens=[str(item) for item in json.loads(rest)]
            except ValueError:
                tokens=rest.split()
        else:
            tokens=rest.split()

        if any(token.startswith("--from=") for token in tokens):
            continue

        tokens=[token for token in tokens if not token.startswith("--")]
        for source in tokens[:-1]:
            if "$" in source or "://" in source:
                continue

            cleaned=source[2:] if source.startswith("./") else source
            cleaned=cleaned.rstrip("/")
            if cleaned in ("", ".", "*"):
                continue

            found=any(path == cleaned or path.startswith(cleaned + "/") or fnmatch.fnmatch(path, cleaned) for path in repo_files)
            if not found:
                missing.append(source)

    return (not missing), (f"레포에 없는 파일을 복사 :{', '.join(missing)}" if missing else "")


# 답 하나를 채점한다. text 가 None 이면 답 파일이 없는 것
def bench_score_case(case:dict, text:str|None) -> dict:
    expect=case["expect"]
    kind=case["kind"]
    checks={name: (None, "") for name, _ in CHECKS}

    def finish() -> dict:
        earned=sum(weight for name, weight in CHECKS if checks[name][0] is True)
        total=sum(weight for name, weight in CHECKS if checks[name][0] is not None)
        hard_fail=checks["schema"][0] is False or checks["valid"][0] is False
        score=0.0 if hard_fail or total == 0 else round(100 * earned / total, 1)
        return {"id": case["id"], "checks": checks, "score": score}

    if text is None:
        checks["schema"]=(False, "답 파일 없음")
        return finish()

    # 1. 스키마 - production 과 같은 pydantic 모델
    try:
        answer=bench_scheme_for(case).model_validate(bench_parse_json(text))
        checks["schema"]=(True, "")

    except ValueError as e:
        checks["schema"]=(False, mask_text(str(e)).replace("\n", " ")[:200])
        return finish()

    # 2. production 검증 - 빈칸은 check_fill+render, 전체는 check_raw 를 그대로 통과해야 한다
    try:
        if kind == "fill":
            fill=Dockerfile_Service.services_dockerfile_check_fill(answer)
            dockerfile=Dockerfile_Service.services_dockerfile_render(case["language"], answer)
            start=fill.start_command
            port=fill.port
            health=fill.health_check_path
            reason=""
        else:
            dockerfile=Dockerfile_Service.services_dockerfile_check_raw(answer.dockerfile)
            start=bench_start_text(dockerfile)
            port=answer.port
            health=answer.health_check_path
            reason=answer.reason

        checks["valid"]=(True, "")

    except (ValueError, KeyError, OSError) as e:
        checks["valid"]=(False, str(e)[:200])
        return finish()

    # 3. 포트
    expected_port=expect.get("port")
    if expected_port is None:
        checks["port"]=(1 <= port <= 65535, f"포트 {port}" if not 1 <= port <= 65535 else "")
    else:
        checks["port"]=(port == expected_port, "" if port == expected_port else f"포트 {port} (기대 {expected_port})")

    checks["pcons"]=bench_check_port_consistency(dockerfile, start, port)

    # 4. 시작 명령
    start_any=expect.get("start_any", [])
    start_all=expect.get("start_all", [])
    if start_any or start_all:
        if not start:
            checks["start"]=(False, "CMD/ENTRYPOINT 없음")
        else:
            problems=[]
            if start_any and not any(re.search(pattern, start, re.I) for pattern in start_any):
                problems.append(f"시작 명령이 기대와 다릅니다 :{start}")
            problems+=[f"시작 명령 조건 미충족 :{name}" for name in bench_groups_missing(start_all, start)]
            checks["start"]=(not problems, "; ".join(problems))

    # 5. 베이스 이미지
    checks["base"]=bench_check_base(dockerfile, expect.get("base_prefixes", []))

    # 6. 금지 패턴
    hits=bench_forbidden_hits(case, dockerfile)
    checks["forbid"]=(not hits, "; ".join(hits))

    # 7. 꼭 있어야 하는 것
    if expect.get("must_contain"):
        missing=bench_groups_missing(expect["must_contain"], dockerfile)
        checks["must"]=(not missing, "없음 :" + ", ".join(missing) if missing else "")

    # 8. COPY 원본이 레포에 있는지 (전체 생성 케이스만)
    if kind == "raw" and case.get("repo_files") is not None:
        checks["copy"]=bench_check_copy(dockerfile, case["repo_files"])

    # 9. 헬스 경로
    if expect.get("health_paths"):
        ok=health in expect["health_paths"]
        checks["health"]=(ok, "" if ok else f"{health} (기대 {'/'.join(expect['health_paths'])})")

    # 10. 자가수정 - 로그의 원인을 고쳤는지, 실제로 바꿨는지
    if kind == "fix":
        problems=[]
        if " ".join(dockerfile.split()) == " ".join(case["current_dockerfile"].split()):
            problems.append("Dockerfile 이 그대로입니다")
        problems+=[f"원인을 못 고침 :{name}" for name in bench_groups_missing(expect.get("cause", []), dockerfile + "\n" + reason)]
        checks["cause"]=(not problems, "; ".join(problems))

    return finish()


# 답 폴더 전체를 채점한다 - 케이스 id 와 같은 이름의 .json 을 읽는다
def bench_score_dir(cases:list[dict], answers_dir:Path) -> list[dict]:
    results=[]

    for case in cases:
        path=answers_dir / f"{case['id']}.json"
        text=path.read_text(encoding="utf-8") if path.is_file() else None
        results.append(bench_score_case(case, text))

    return results


# 한 모델의 요약 - 평균 점수와 항목별 통과 수
def bench_summary(results:list[dict]) -> dict:
    count=len(results)
    average=round(sum(r["score"] for r in results) / count, 1) if count else 0.0
    passes={}

    for name, _ in CHECKS:
        applicable=[r for r in results if r["checks"][name][0] is not None]
        passes[name]=(sum(1 for r in applicable if r["checks"][name][0] is True), len(applicable))

    return {"average": average, "passes": passes, "count": count}


# 표 한 장을 문자열로 - 열 너비는 내용에 맞춘다
def bench_format_table(headers:list[str], rows:list[list[str]]) -> str:
    widths=[max(len(str(row[i])) for row in [headers] + rows) for i in range(len(headers))]
    lines=["  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in [headers] + rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


# 검사 결과 칸 - O 통과 / X 실패 / - 해당 없음
def bench_cell(ok:bool|None) -> str:
    return "-" if ok is None else ("O" if ok else "X")


# 모델 하나의 채점표 (케이스별 + 요약 행)
def bench_render_model(label:str, results:list[dict], detail:bool=True) -> str:
    headers=["case"] + [name for name, _ in CHECKS] + ["score"]
    rows=[[r["id"]] + [bench_cell(r["checks"][name][0]) for name, _ in CHECKS] + [f"{r['score']:.1f}"] for r in results]

    summary=bench_summary(results)
    rows.append(["SUMMARY"] + [f"{summary['passes'][name][0]}/{summary['passes'][name][1]}" for name, _ in CHECKS] + [f"{summary['average']:.1f}"])

    lines=[f"== {label} ==", bench_format_table(headers, rows)]

    if detail:
        notes=[f"  - {r['id']} / {name}: {r['checks'][name][1]}" for r in results for name, _ in CHECKS if r["checks"][name][0] is False and r["checks"][name][1]]
        if notes:
            lines+=["", "실패 내용"] + notes

    return "\n".join(lines)


# 여러 모델 점수를 나란히 - 케이스 x 모델
def bench_render_compare(labeled:list[tuple[str, list[dict]]]) -> str:
    headers=["case"] + [label for label, _ in labeled]
    case_ids=[r["id"] for r in labeled[0][1]]
    rows=[[case_id] + [f"{next(r['score'] for r in results if r['id'] == case_id):.1f}" for _, results in labeled] for case_id in case_ids]
    rows.append(["AVERAGE"] + [f"{bench_summary(results)['average']:.1f}" for _, results in labeled])

    return "== 모델 비교 (점수) ==\n" + bench_format_table(headers, rows)


# 라벨=경로 또는 경로만 받는다
def bench_parse_label(value:str) -> tuple[str, Path]:
    if "=" in value:
        label, _, path=value.partition("=")
        return label, Path(path)

    path=Path(value)
    return path.name, path


# live 동안만 설정을 바꾼다 - 제공자를 하나로 고정해 다른 제공자로 새지 않게 하고, 끝나면 되돌린다
@contextlib.contextmanager
def bench_settings_override(provider:str, model:str):
    names=["llm_enabled", "llm_provider", "llm_model", "llm_model_anthropic", "llm_model_gemini"]
    saved={name: getattr(settings, name) for name in names}

    try:
        settings.llm_enabled=True
        settings.llm_provider=provider
        settings.llm_model=None
        settings.llm_model_anthropic=model if provider == "anthropic" else None
        settings.llm_model_gemini=model if provider == "gemini" else None
        LLM_Client.llm_reset_state()
        yield

    finally:
        for name, value in saved.items():
            setattr(settings, name, value)
        LLM_Client.llm_reset_state()


# 케이스마다 실제 코드 경로(LLM_Client)로 호출하고 답을 폴더에 JSON 으로 쓴다. parse 는 시험에서 가짜로 바꾼다
async def bench_live_run(cases:list[dict], provider:str, model:str, out_dir:Path, parse=None) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    records=[]
    stop_kind=None

    with bench_settings_override(provider, model):
        call=parse or LLM_Client.llm_parse_with_provider

        for case in cases:
            if stop_kind:
                records.append({"id": case["id"], "ok": False, "seconds": 0.0, "kind": "skipped", "message": f"앞 호출이 {stop_kind} 로 실패해 건너뜀"})
                continue

            built=await bench_build_async(case)
            started=time.monotonic()

            try:
                result, used=await call(built["system"], built["prompt"], bench_scheme_for(case))

            except LLM_Unavailable as e:
                records.append({"id": case["id"], "ok": False, "seconds": round(time.monotonic() - started, 1), "kind": e.kind, "message": mask_text(str(e))[:200]})
                if e.kind in NO_SKIP_KINDS:
                    stop_kind=e.kind
                continue

            (out_dir / f"{case['id']}.json").write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
            records.append({"id": case["id"], "ok": True, "seconds": round(time.monotonic() - started, 1), "kind": "", "message": f"제공자 {used}"})

    return records


# 파일 이름에 쓸 수 있게
def bench_safe_name(value:str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)


# emit 하위 명령
def command_emit(args) -> int:
    cases=bench_load_cases(Path(args.cases), args.only)
    written=bench_emit(cases, Path(args.out))

    for path, chars in written:
        print(f"{path}  {chars}자")
    print(f"케이스 {len(written)}개, system+prompt 합계 {sum(chars for _, chars in written)}자")
    return 0


# score 하위 명령
def command_score(args) -> int:
    cases=bench_load_cases(Path(args.cases), args.only)
    labeled=[]

    for value in args.answers:
        label, path=bench_parse_label(value)
        if not path.is_dir():
            print(f"답 폴더가 없습니다 :{path}")
            return 2
        labeled.append((label, bench_score_dir(cases, path)))

    for label, results in labeled:
        print(bench_render_model(label, results, detail=not args.brief))
        print()

    if len(labeled) > 1:
        print(bench_render_compare(labeled))

    return 0


# live 하위 명령 - 돈이 드는 호출이라 --yes 가 없으면 아무것도 하지 않는다
def command_live(args) -> int:
    if not args.yes:
        print("live 는 실제 LLM 호출이라 요금이 듭니다. 케이스 수만큼 호출합니다. 계속하려면 --yes 를 붙이세요.")
        return 2

    cases=bench_load_cases(Path(args.cases), args.only)
    out_dir=Path(args.out) if args.out else ROOT / "data" / "llm_bench" / bench_safe_name(f"{args.provider}__{args.model}")
    records=asyncio.run(bench_live_run(cases, args.provider, args.model, out_dir))

    rows=[[r["id"], "ok" if r["ok"] else r["kind"], f"{r['seconds']:.1f}", r["message"]] for r in records]
    print(bench_format_table(["case", "result", "sec", "note"], rows))
    print(f"\n답 저장 위치: {out_dir}\n")

    print(bench_render_model(f"{args.provider}:{args.model}", bench_score_dir(cases, out_dir)))
    return 0 if all(r["ok"] for r in records) else 1


def main(argv:list[str]|None=None) -> int:
    parser=argparse.ArgumentParser(description="LLM 모델 비교 벤치마크 (Dockerfile 작업)")
    sub=parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--cases", default=str(CASES_DIR), help="케이스 폴더")
        p.add_argument("--only", type=lambda v: [x.strip() for x in v.split(",") if x.strip()], default=None, help="쉼표로 이은 케이스 id 만")

    emit=sub.add_parser("emit", help="케이스별 프롬프트·스키마를 JSON 으로 쓴다 (네트워크 없음)")
    emit.add_argument("--out", required=True, help="쓸 폴더")
    common(emit)

    score=sub.add_parser("score", help="답 폴더를 채점한다 (여러 개면 나란히 비교)")
    score.add_argument("answers", nargs="+", help="답 폴더 또는 라벨=폴더")
    score.add_argument("--brief", action="store_true", help="실패 내용을 줄인다")
    common(score)

    live=sub.add_parser("live", help="실제 호출 (돈이 든다)")
    live.add_argument("--provider", required=True, choices=["anthropic", "gemini"])
    live.add_argument("--model", required=True, help="모델 id")
    live.add_argument("--out", default=None, help="답을 쓸 폴더 (기본 data/llm_bench/<제공자>__<모델>)")
    live.add_argument("--yes", action="store_true", help="요금이 드는 것을 알고 실행")
    common(live)

    args=parser.parse_args(argv)

    try:
        return {"emit": command_emit, "score": command_score, "live": command_live}[args.command](args)
    except ValueError as e:
        print(f"오류: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
