import os
import json

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport

from shared.database import Base, async_engine
from shared.settings import settings

from features.advice.services import Advice_Service
from features.pricing.scheme import Price_Table
from features.pricing.services import Pricing_Service
from features.advice import services as advice_module
from features.envvars.scheme import Env_Found
from features.envvars.services import Env_Service
from features.repos.services import Repo_Service
from features.stacks.services import Stack_Service


# 레포 하나를 tmp_path 에 만든다 - 파일 이름과 내용 묶음
def make_repo(tmp_path, files:dict[str, str]):
    for name, content in files.items():
        path=tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return tmp_path


# 분석 한 번 - 판별, 신호, 조립까지
def advise(tmp_path, envs=None, commit_sha="abc1234"):
    detect=Repo_Service.services_repo_detect(tmp_path)
    app_path=tmp_path if detect.app_dir == "." else tmp_path / detect.app_dir
    envs=envs or []
    signals=Advice_Service.services_advice_signals(app_path, detect, envs)
    return Advice_Service.services_advice_build(signals, detect, envs, commit_sha)


def need_kinds(advice):
    return {n.kind: n for n in advice.needs}


def test_tier_large_for_heavy_libs(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask==3.0\ntorch==2.2\n", "app.py": "print(1)\n"})

    advice=advise(tmp_path)

    assert advice.tier == "large"
    assert any("torch" in r for r in advice.reasons)


def test_tier_medium_for_db_lib_and_need_database_unsupported(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\npsycopg2-binary>=2.9\n", "app.py": "print(1)\n"})

    advice=advise(tmp_path)

    assert advice.tier == "medium"
    database=need_kinds(advice)["database"]
    assert database.supported is False
    assert database.message == "마법사가 아직 만들어 주지 못합니다"


def test_tier_small_for_plain_flask_high_confidence(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask==3.0\n", "app.py": "print(1)\n"})

    advice=advise(tmp_path)

    assert advice.tier == "small"
    assert advice.confidence == "high"
    assert advice.language == "python"
    assert advice.support_level == "official"
    assert advice.commit_sha == "abc1234"
    assert advice.needs == []


def test_tier_medium_for_many_dependencies(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "\n".join(f"pkg{i}" for i in range(41)) + "\n"})

    assert advise(tmp_path).tier == "medium"


def test_node_heavy_and_cache_libs(tmp_path):
    make_repo(tmp_path, {"package.json": json.dumps({"scripts": {"start": "node index.js"},
                                                     "dependencies": {"express": "4", "puppeteer": "22"}})})
    assert advise(tmp_path).tier == "large"

    other=tmp_path / "other"
    other.mkdir()
    make_repo(other, {"package.json": json.dumps({"scripts": {"start": "node index.js"},
                                                  "dependencies": {"express": "4", "ioredis": "5", "bullmq": "5"}})})
    advice=advise(other)
    assert advice.tier == "medium"
    kinds=need_kinds(advice)
    assert kinds["cache"].supported is False
    assert kinds["worker"].supported is False


def test_static_site_detected_for_vite_build_only(tmp_path):
    make_repo(tmp_path, {"package.json": json.dumps({"scripts": {"build": "vite build", "dev": "vite"},
                                                     "devDependencies": {"vite": "5"},
                                                     "dependencies": {"react": "18"}})})

    advice=advise(tmp_path)

    assert advice.tier == "small"
    assert "static_site" in need_kinds(advice)


def test_node_with_start_script_is_not_static(tmp_path):
    make_repo(tmp_path, {"package.json": json.dumps({"scripts": {"build": "vite build", "start": "node server.js"},
                                                     "devDependencies": {"vite": "5"}})})

    assert "static_site" not in need_kinds(advise(tmp_path))


def test_confidence_low_without_dependency_file(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n"})
    detect=Repo_Service.services_repo_detect(tmp_path)
    (tmp_path / "requirements.txt").unlink()

    signals=Advice_Service.services_advice_signals(tmp_path, detect, [])
    advice=Advice_Service.services_advice_build(signals, detect, [], "abc1234")

    assert advice.confidence == "low"


def test_confidence_medium_for_experimental_language(tmp_path):
    make_repo(tmp_path, {"go.mod": "module example.com/x\n\ngo 1.22\n"})

    advice=advise(tmp_path)

    assert advice.support_level == "experimental"
    assert advice.confidence == "medium"


def test_unknown_env_listed_in_unknowns(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n"})
    one=[Env_Found(name="MY_THING_URL", required=True, has_default=False, kind="unknown", source="code")]

    advice=advise(tmp_path, envs=one)
    assert advice.unknowns == ["환경변수 MY_THING_URL의 종류를 알 수 없습니다"]
    assert advice.confidence == "medium"

    two=one + [Env_Found(name="OTHER", required=True, has_default=False, kind="unknown", source="code"),
               Env_Found(name="DB_URL", required=True, has_default=False, kind="database", source="code")]
    advice=advise(tmp_path, envs=two)
    assert len(advice.unknowns) == 2
    assert advice.confidence == "low"
    env_need=need_kinds(advice)["env_vars"]
    assert env_need.supported is True
    assert env_need.count == 3


def test_cost_and_resources_are_none(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "torch\n"})

    advice=advise(tmp_path)

    assert advice.cpu is None
    assert advice.memory is None
    assert advice.cost.monthly_min is None
    assert advice.cost.monthly_max is None
    assert advice.cost.basis_date is None
    assert advice.cost.currency == "USD"


def test_disk_write_need(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n",
                         "app.py": 'with open("out.txt", "w") as f:\n    f.write("x")\n'})

    disk=need_kinds(advise(tmp_path))["disk_write"]
    assert disk.supported is False
    assert disk.message == "디스크에 쓴 파일은 서비스가 다시 시작되면 사라집니다"

    other=tmp_path / "n"
    other.mkdir()
    make_repo(other, {"package.json": json.dumps({"scripts": {"start": "node i.js"}}),
                      "i.js": "const fs=require('fs'); fs.writeFile('a.txt', 'x', () => {});\n"})
    assert "disk_write" in need_kinds(advise(other))


def test_read_only_open_is_not_disk_write(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": 'open("in.txt")\nopen("b", "r")\n'})

    assert "disk_write" not in need_kinds(advise(tmp_path))


def test_nested_call_and_window_open_are_not_disk_write(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n",
                         "app.py": 'import os\nopen(os.path.join(BASE, "data.txt"))\n'})
    assert "disk_write" not in need_kinds(advise(tmp_path))

    other=tmp_path / "n"
    other.mkdir()
    make_repo(other, {"package.json": json.dumps({"scripts": {"start": "node i.js"}}),
                      "i.js": 'window.open(u, "_blank");\nconst x=a.open(b, "w");\n'})
    assert "disk_write" not in need_kinds(advise(other))


def test_open_write_modes_are_disk_write(tmp_path):
    for index, line in enumerate(['open(p, "w")', 'open(p, mode="a")', "open(p, 'r+')"]):
        repo=tmp_path / f"r{index}"
        repo.mkdir()
        make_repo(repo, {"requirements.txt": "flask\n", "app.py": line + "\n"})
        assert "disk_write" in need_kinds(advise(repo)), line


def test_write_only_in_test_files_is_not_disk_write(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print(1)\n",
                         "test_x.py": 'open(p, "w")\n', "y_test.py": 'open(p, "w")\n',
                         "z.test.js": "fs.writeFile(a, b, c);\n", "z.spec.js": "fs.writeFileSync(a, b);\n"})

    assert "disk_write" not in need_kinds(advise(tmp_path))


def test_disk_write_scan_ignores_symlinks(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print(1)\n"})
    outside=tmp_path.parent / f"{tmp_path.name}_outside"
    outside.mkdir()
    (outside / "w.py").write_text('open(p, "w")\n', encoding="utf-8")
    try:
        os.symlink(outside, tmp_path / "linked", target_is_directory=True)
        os.symlink(tmp_path / "missing_target.py", tmp_path / "x.py")
        os.symlink(tmp_path, tmp_path / "loop", target_is_directory=True)
    except OSError:
        pytest.skip("심볼릭 링크를 만들 권한이 없다")

    assert "disk_write" not in need_kinds(advise(tmp_path))


def test_disk_write_scan_survives_pathological_python(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print(1)\n",
                         "big.py": "x = " + "+".join(["1"] * 60000) + "\n",
                         "deep.py": "x = " + "-" * 60000 + "1\n"})

    assert "disk_write" not in need_kinds(advise(tmp_path))


def test_disk_write_scan_skips_undecodable_file(tmp_path):
    make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print(1)\n"})
    (tmp_path / "bad.py").write_bytes(b"\xff\xfe" + b"a\x00b\x00c")

    assert "disk_write" not in need_kinds(advise(tmp_path))


# ---- 엔드포인트 ----

@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    Advice_Service.ADVICE_CACHE.clear()

    # AWS 세션을 만들면 테스트가 실패한다 - 이 엔드포인트는 AWS를 부르지 않는다
    def fail_session(*args, **kwargs):
        pytest.fail("advice 가 AWS 세션을 만들었다")

    from shared import aws_session
    monkeypatch.setattr(aws_session, "get_aws_session", fail_session)
    monkeypatch.setattr(aws_session, "get_assumed_session", fail_session)

    calls={"clone": [], "dests": []}

    def fake_sha(repo_url, branch, token=None):
        return "sha_one"

    def fake_clone(repo_url, branch, dest, on_line=None, token=None):
        calls["clone"].append(repo_url)
        calls["dests"].append(dest)
        dest.mkdir(parents=True)
        (dest / "requirements.txt").write_text("flask\n", encoding="utf-8")
        (dest / "app.py").write_text("print(1)\n", encoding="utf-8")
        return "sha_one"

    monkeypatch.setattr(Repo_Service, "services_repo_commit_sha", staticmethod(fake_sha))
    monkeypatch.setattr(Repo_Service, "services_repo_clone", staticmethod(fake_clone))

    # 가격 표는 기본으로 비운다 (네트워크 없음) - 비용을 봐야 하는 시험이 따로 갈아끼운다
    async def no_table(region=None, fetch=None, now=None):
        return None

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(no_table))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.calls=calls
        yield c


@pytest.mark.asyncio
async def test_advice_endpoint_creates_no_deploy_and_cleans_temp_dir(client):
    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 200
    body=response.json()
    assert body["tier"] == "small"
    assert body["cpu"] is None
    assert body["cost"]["monthly_min"] is None
    assert body["commit_sha"] == "sha_one"

    assert (await client.get("/api/deploys")).json() == []
    assert len(client.calls["dests"]) == 1
    dest=client.calls["dests"][0]
    assert dest.parent == settings.work_path
    assert dest.name.startswith("advice_")
    assert not dest.exists()


@pytest.mark.asyncio
async def test_advice_endpoint_cache_hit_skips_clone(client):
    first=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})
    second=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(client.calls["clone"]) == 1


@pytest.mark.asyncio
async def test_advice_endpoint_bad_url_400(client):
    response=await client.post("/api/deploys/advice", json={"repo_url": "https://evil.com/o/r"})
    assert response.status_code == 400

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r", "branch": "--upload-pack=x"})
    assert response.status_code == 400

    assert client.calls["clone"] == []


@pytest.mark.asyncio
async def test_advice_cleans_temp_dir_when_analysis_raises(client, monkeypatch):
    async def boom(app_path):
        raise RuntimeError("분석 중 터짐")

    monkeypatch.setattr(Env_Service, "services_env_analyze", staticmethod(boom))

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 500
    assert len(client.calls["dests"]) == 1
    assert not client.calls["dests"][0].exists()
    assert Advice_Service.ADVICE_CACHE == {}


@pytest.mark.asyncio
async def test_advice_cleanup_failure_does_not_mask_result(client, monkeypatch):
    def broken_remove(path):
        raise PermissionError("지우기 실패")

    monkeypatch.setattr(Repo_Service, "services_repo_remove", staticmethod(broken_remove))

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 200
    assert response.json()["tier"] == "small"


@pytest.mark.asyncio
async def test_advice_cleanup_failure_keeps_original_400(client, monkeypatch):
    def empty_clone(repo_url, branch, dest, on_line=None, token=None):
        dest.mkdir(parents=True)
        return "sha_one"

    def broken_remove(path):
        raise PermissionError("지우기 실패")

    monkeypatch.setattr(Repo_Service, "services_repo_clone", staticmethod(empty_clone))
    monkeypatch.setattr(Repo_Service, "services_repo_remove", staticmethod(broken_remove))

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 400


# ---- 분석 결과의 비용 (가격 표 연결) ----

# 가짜 단가 표 - 값은 시험 안에서만 쓴다. scale 로 가격이 바뀐 상황을 만든다
def make_price_table(scale=1.0):
    return Price_Table(region="ap-northeast-2", basis_date="2026-11-11",
                       fargate_vcpu_hour=0.04656 * scale, fargate_gb_hour=0.00511 * scale,
                       fargate_arm_vcpu_hour=0.03725 * scale, fargate_arm_gb_hour=0.00403 * scale,
                       alb_hour=0.0225 * scale, lcu_hour=0.008)


def patch_price_table(monkeypatch, table):
    async def fake_table(region=None, fetch=None, now=None):
        return table

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(fake_table))


@pytest.mark.asyncio
async def test_advice_cost_filled_from_prices(client, monkeypatch):
    patch_price_table(monkeypatch, make_price_table())

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 200
    cost=response.json()["cost"]
    assert cost["hourly_usd"] == 0.0367
    assert cost["monthly_min"] == 26.79
    assert cost["monthly_max"] == 26.79
    assert cost["currency"] == "USD"
    assert cost["basis_date"] == "2026-11-11"
    assert len(cost["components"]) == 2
    assert any("Fargate" in c["name"] for c in cost["components"])
    assert any("ALB" in c["name"] for c in cost["components"])
    assert all(set(c) == {"name", "hourly_usd", "note"} for c in cost["components"])
    assert any("LCU" in item for item in cost["not_included"])
    assert cost["arm64_hourly_usd"] == 0.0338
    assert cost["spec_label"] == "0.25 vCPU / 0.5 GB"
    assert cost["spec_is_default"] is True
    # cpu·memory 는 여전히 비어 있다 (사양 추천은 이 작업이 아니다)
    assert response.json()["cpu"] is None


@pytest.mark.asyncio
async def test_advice_cost_empty_without_prices(client, monkeypatch):
    patch_price_table(monkeypatch, None)

    response=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert response.status_code == 200
    cost=response.json()["cost"]
    assert cost["monthly_min"] is None
    assert cost["monthly_max"] is None
    assert cost["hourly_usd"] is None
    assert cost["components"] == []
    assert cost["not_included"] == []
    assert cost["arm64_hourly_usd"] is None
    assert cost["spec_label"] is None
    assert cost["spec_is_default"] is None


@pytest.mark.asyncio
async def test_advice_cost_not_stale_from_advice_cache(client, monkeypatch):
    patch_price_table(monkeypatch, make_price_table(1.0))
    first=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    # 같은 커밋(캐시 적중)이어도 가격이 바뀌면 비용도 바뀐다
    patch_price_table(monkeypatch, make_price_table(2.0))
    second=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})

    assert len(client.calls["clone"]) == 1
    assert first.json()["cost"]["hourly_usd"] == 0.0367
    assert second.json()["cost"]["hourly_usd"] == 0.0734
    assert second.json()["cost"]["hourly_usd"] != first.json()["cost"]["hourly_usd"]

    # 캐시에 들어 있는 원본은 비용이 비어 있다
    cached=next(iter(Advice_Service.ADVICE_CACHE.values()))
    assert cached.cost.hourly_usd is None
    assert cached.cost.monthly_min is None

    # 가격을 못 얻으면 다시 비어 있어야 한다
    patch_price_table(monkeypatch, None)
    third=await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})
    assert third.json()["cost"]["hourly_usd"] is None


# 가격 계산이 예외로 실패하면 비용은 비운 채 분석은 돌려주고, 이유는 마스킹해서 경고로 남긴다
@pytest.mark.asyncio
async def test_advice_with_cost_logs_masked_warning_on_failure(tmp_path, monkeypatch, caplog):
    import logging

    async def boom(region=None, fetch=None, now=None):
        raise RuntimeError("가격 조회 실패 token=ghp_abcdefghijklmnopqrstuvwxyz0123456789")

    monkeypatch.setattr(Pricing_Service, "services_pricing_table", staticmethod(boom))
    base=advise(make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print('hi')\n"}))

    with caplog.at_level(logging.WARNING, logger="features.advice.services"):
        result=await Advice_Service.services_advice_with_cost(base)

    assert result.cost.monthly_min is None
    assert any("비용" in record.getMessage() for record in caplog.records)
    assert not any("ghp_abcdefghijklmnopqrstuvwxyz0123456789" in record.getMessage() for record in caplog.records)


# 한 달(730시간) 기간을 못 찾는 경우도 같은 보호 안에서 처리한다 - 예외를 밖으로 내보내지 않는다
@pytest.mark.asyncio
async def test_advice_with_cost_guards_missing_month_period(tmp_path, monkeypatch, caplog):
    import logging

    patch_price_table(monkeypatch, make_price_table())
    real=Pricing_Service.services_pricing_estimate

    def no_month(*args, **kwargs):
        estimate=real(*args, **kwargs)
        estimate.periods=[period for period in estimate.periods if period.hours != 730]
        return estimate

    monkeypatch.setattr(Pricing_Service, "services_pricing_estimate", staticmethod(no_month))
    base=advise(make_repo(tmp_path, {"requirements.txt": "flask\n", "app.py": "print('hi')\n"}))

    with caplog.at_level(logging.WARNING, logger="features.advice.services"):
        result=await Advice_Service.services_advice_with_cost(base)

    assert result.cost.monthly_min is None
    assert any("비용" in record.getMessage() for record in caplog.records)


# ---- 화면 + 백엔드 함께 배포 판정 ----

FRONT_PACKAGE=json.dumps({"scripts": {"build": "vite build", "dev": "vite"}, "devDependencies": {"vite": "5"}})
TWO_APPS={
    "backend/requirements.txt": "fastapi\n",
    "backend/main.py": "print(1)\n",
    "frontend/package.json": FRONT_PACKAGE,
    "frontend/src/api.js": "export const API=import.meta.env.VITE_API_URL;\n",
}


# 클론 대신 이 파일들을 만든다
def clone_files(monkeypatch, client, files):
    def fake_clone(repo_url, branch, dest, on_line=None, token=None):
        client.calls["dests"].append(dest)
        dest.mkdir(parents=True)
        make_repo(dest, files)
        return "sha_one"

    monkeypatch.setattr(Repo_Service, "services_repo_clone", staticmethod(fake_clone))


# 환경변수 분석이 읽은 폴더 기록 - 읽는 순간에 있었는지도 남긴다
def watch_env_paths(monkeypatch):
    seen=[]
    real=Env_Service.services_env_analyze

    async def spy(app_path):
        seen.append((app_path, app_path.is_dir()))
        return await real(app_path)

    monkeypatch.setattr(Env_Service, "services_env_analyze", staticmethod(spy))
    return seen


async def analyze(client):
    return await client.post("/api/deploys/advice", json={"repo_url": "https://github.com/o/r"})


# 분석이 클론 옆에 만드는 임시 복사본 폴더
def stack_dir(client):
    dest=client.calls["dests"][0]
    return dest.parent / f"{dest.name}_stack"


def env_count(body):
    return next((need["count"] for need in body["needs"] if need["kind"] == "env_vars"), 0)


@pytest.mark.asyncio
async def test_advice_fullstack_two_apps(client, monkeypatch):
    clone_files(monkeypatch, client, TWO_APPS)
    seen=watch_env_paths(monkeypatch)

    response=await analyze(client)

    assert response.status_code == 200
    body=response.json()
    assert body["language"] == "python"
    assert body["app_dir"] == "backend"
    stack=body["fullstack"]
    assert stack["available"] is True
    assert (stack["back_dir"], stack["front_dir"], stack["framework"]) == ("backend", "frontend", "vite")
    assert stack["build_vars"] == ["VITE_API_URL"]
    assert seen == [(stack_dir(client) / "back", True)]
    assert not stack_dir(client).exists()
    assert not client.calls["dests"][0].exists()


# 백엔드가 이름순으로 뒤여도 함께 배포의 주 앱은 백엔드다
@pytest.mark.asyncio
async def test_advice_fullstack_reads_the_backend_app(client, monkeypatch):
    clone_files(monkeypatch, client, {
        "a_front/package.json": FRONT_PACKAGE,
        "a_front/src/api.js": 'fetch("http://localhost:3000/items");\n',
        "z_node/package.json": json.dumps({"scripts": {"start": "node i.js"}, "dependencies": {"express": "4"}}),
        "z_node/i.js": "console.log(1);\n",
    })

    body=(await analyze(client)).json()

    assert (body["language"], body["app_dir"]) == ("node", "z_node")
    assert body["fullstack"]["available"] is True
    assert body["fullstack"]["rewrites"] == [{"path": "a_front/src/api.js", "line": 1, "before": "http://localhost:3000"}]


@pytest.mark.asyncio
async def test_advice_single_app_has_no_fullstack(client):
    body=(await analyze(client)).json()

    assert body["fullstack"] is None
    assert not stack_dir(client).exists()


@pytest.mark.asyncio
async def test_advice_fullstack_root_backend_ignores_front_env(client, monkeypatch):
    clone_files(monkeypatch, client, {
        "requirements.txt": "fastapi\n",
        "main.py": 'import os\nos.getenv("PAYMENT_KEY")\n',
        "frontend/package.json": FRONT_PACKAGE,
        "frontend/src/api.js": "export const API=import.meta.env.VITE_API_URL;\n",
    })

    body=(await analyze(client)).json()

    assert body["fullstack"]["available"] is True
    assert body["app_dir"] == "."
    assert env_count(body) == 1
    assert not any("VITE_API_URL" in line for line in body["unknowns"])


# 빌드용 복사본은 .env.example 을 빼지만 분석은 거기 적힌 이름을 잃지 않는다
@pytest.mark.asyncio
async def test_advice_fullstack_keeps_env_example_names(client, monkeypatch):
    clone_files(monkeypatch, client, {
        **TWO_APPS,
        "backend/.env.example": "PAYMENT_KEY=\n",
        "backend/conf/.env.sample": "MAIL_KEY=\n",
        "frontend/.env.example": "VITE_OTHER=\n",
    })

    body=(await analyze(client)).json()

    assert body["fullstack"]["available"] is True
    assert env_count(body) == 2


@pytest.mark.asyncio
async def test_advice_fullstack_unavailable_keeps_single_result(client, monkeypatch):
    clone_files(monkeypatch, client, {
        "backend/requirements.txt": "fastapi\n",
        "worker/requirements.txt": "flask\n",
    })
    seen=watch_env_paths(monkeypatch)

    body=(await analyze(client)).json()

    assert body["fullstack"]["available"] is False
    assert "백엔드 앱이 2개" in body["fullstack"]["reason"]
    assert body["app_dir"] == "backend"
    assert seen == [(client.calls["dests"][0] / "backend", True)]


# 복사본을 못 만들어도 분석은 성공한다 - 함께 배포만 못 한다고 알린다. 409 가 아니면 내부 사유(서버 경로)를 내보내지 않는다
@pytest.mark.asyncio
@pytest.mark.parametrize("code, detail, reason", [
    (409, "frontend/src/api.js:1 에서 바꿀 주소를 찾지 못했어요", "frontend/src/api.js:1 에서 바꿀 주소를 찾지 못했어요"),
    (500, "빌드용 복사본 만들기 실패 :C:/secret/path", "빌드용 복사본을 만들지 못해 함께 배포할 수 없어요"),
])
async def test_advice_fullstack_copy_failure_keeps_analysis(client, monkeypatch, code, detail, reason):
    clone_files(monkeypatch, client, TWO_APPS)
    seen=watch_env_paths(monkeypatch)

    def broken_prepare(repo_path, plan, workspace):
        (workspace / "front").mkdir(parents=True)
        raise HTTPException(status_code=code, detail=detail)

    monkeypatch.setattr(Stack_Service, "services_stack_prepare", staticmethod(broken_prepare))

    response=await analyze(client)

    assert response.status_code == 200
    body=response.json()
    assert body["fullstack"]["available"] is False
    assert body["fullstack"]["reason"] == reason
    assert body["app_dir"] == "backend"
    assert seen == [(client.calls["dests"][0] / "backend", True)]
    assert not stack_dir(client).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["services_stack_plan", "services_stack_summary"])
async def test_advice_fullstack_plan_failure_keeps_analysis(client, monkeypatch, name):
    clone_files(monkeypatch, client, TWO_APPS)

    def boom(*args):
        raise RuntimeError("판정 중 터짐")

    monkeypatch.setattr(Stack_Service, name, staticmethod(boom))

    response=await analyze(client)

    assert response.status_code == 200
    assert response.json()["fullstack"] is None
    assert response.json()["app_dir"] == "backend"
    assert not stack_dir(client).exists()


@pytest.mark.asyncio
async def test_advice_fullstack_cleans_copy_when_analysis_raises(client, monkeypatch):
    clone_files(monkeypatch, client, TWO_APPS)
    made=[]

    async def boom(app_path):
        made.append(app_path.is_dir())
        raise RuntimeError("분석 중 터짐")

    monkeypatch.setattr(Env_Service, "services_env_analyze", staticmethod(boom))

    response=await analyze(client)

    assert response.status_code == 500
    assert made == [True]
    assert not stack_dir(client).exists()


# 루트 백엔드의 예시·컴포즈 파일이 적은 화면 빌드 변수는 백엔드 환경변수가 아니다. 백엔드 코드가 실제로 읽는 이름은 남는다
@pytest.mark.asyncio
@pytest.mark.parametrize("main, count", [
    ("print(1)\n", 2),
    ('import os\nos.getenv("VITE_API_URL")\n', 3),
])
async def test_advice_fullstack_drops_front_build_vars_from_envs(client, monkeypatch, main, count):
    clone_files(monkeypatch, client, {
        "requirements.txt": "fastapi\n",
        "main.py": main,
        ".env.example": "VITE_API_URL=\nPAYMENT_KEY=\n",
        "docker-compose.yml": "services:\n  web:\n    environment:\n      - VITE_BACKEND_URL\n      - MAIL_KEY\n",
        "frontend/package.json": FRONT_PACKAGE,
        "frontend/src/api.js": "export const A=import.meta.env.VITE_API_URL;\nexport const B=import.meta.env.VITE_BACKEND_URL;\n",
    })

    body=(await analyze(client)).json()

    assert body["fullstack"]["available"] is True
    assert sorted(body["fullstack"]["build_vars"]) == ["VITE_API_URL", "VITE_BACKEND_URL"]
    assert env_count(body) == count
    assert not any("VITE_BACKEND_URL" in line for line in body["unknowns"])
