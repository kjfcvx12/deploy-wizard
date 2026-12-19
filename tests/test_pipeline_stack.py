import json
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport

from shared.database import Base, async_engine, AsyncSessionLocal

from features.deploys.pipeline import Deploy_Pipeline, LIVE_SNAPSHOT_FIELDS
from features.deploys import pipeline as pipeline_module
from features.deploys.crud import Deploy_Crud
from features.builds.remote import Builder_Unavailable
from features.express.scheme import Express_Status
from features.dockerfiles.scheme import Dockerfile_Result
from features.envvars.scheme import Env_Update
from features.envvars.services import Env_Service
from features.advice.services import Advice_Service
from features.incidents.recovery import Recovery_Service
from features.repos.services import Repo_Service
from features.databases.crud import Database_Crud
from features.databases.scheme import Database_Need

from recovery_helpers import (notified, aws_session, Fakes, make_deploy, make_incident, CUR_IMAGE, PREV_IMAGE)

# 화면 + API 함께 배포 파이프라인 (M8) - git·docker·AWS 는 모두 가짜, 판정·복사본·설정 파일은 진짜로 만든다

SHA="a" * 40
IMAGE="111111111111.dkr.ecr.ap-northeast-2.amazonaws.com/x:aaaaaaa"
CONFIG={"User": "app", "Entrypoint": None, "Cmd": ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port 8000"]}
VITE_PACKAGE=json.dumps({"name": "front", "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^6.0.0"}})

FRONT={
    "frontend/package.json": VITE_PACKAGE,
    "frontend/src/api.js": 'const API="http://localhost:8081"\n',
}
BACK={
    "backend/requirements.txt": "fastapi\nuvicorn\n",
    "backend/main.py": "from fastapi import FastAPI\napp=FastAPI()\n",
}
FULL={**FRONT, **BACK}
# Node 백엔드가 이름순으로 화면 뒤에 온다 - 규칙만으로 고르면 화면(client)이 주 앱이 된다
NODE_LATE={
    "client/package.json": VITE_PACKAGE,
    "client/src/api.js": 'const API="http://localhost:8081"\n',
    "service/package.json": json.dumps({"name": "s", "scripts": {"start": "node server.js"}, "dependencies": {"express": "^4.0.0"}}),
    "service/server.js": "require('express')().listen(process.env.PORT)\n",
}
# 백엔드가 루트 - 예시 파일에만 있는 이름과 화면 빌드 변수가 섞여 있다
ROOT_BACK={
    "requirements.txt": "fastapi\nuvicorn\npsycopg2-binary\n",
    "main.py": "import os\nfrom fastapi import FastAPI\napp=FastAPI()\nTITLE=os.getenv('APP_TITLE', 'a')\n",
    ".env.example": "DATABASE_URL=\nVITE_API_URL=\n",
    "frontend/package.json": VITE_PACKAGE,
    "frontend/src/api.js": "const API=import.meta.env.VITE_API_URL\n",
}


@pytest_asyncio.fixture
async def client(monkeypatch, tmp_path):
    from main import app

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start", staticmethod(lambda d_id, start_step=None: True))
    monkeypatch.setattr(pipeline_module.settings, "work_dir", str(tmp_path))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 파일 묶음을 폴더에 쓴다
def write_files(root:Path, files:dict) -> None:
    for name, text in files.items():
        path=root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def fail(*_a, **_kw):
    raise AssertionError("부르면 안 된다")


async def fake_build_session(db, aws_account_id, cleanup=False):
    return object()


# 바깥(git·docker·ECR·ECS)을 가짜로 바꾸고 무엇을 받았는지 모은다. seen["repo"] 를 바꾸면 다음 클론의 내용이 바뀐다
def stub_world(monkeypatch, repo:dict|None=None) -> dict:
    seen={"repo": repo, "sha": SHA, "builds": [], "contexts": {}, "creates": [], "updates": [], "removed": []}

    def clone(repo_url, branch, dest, on_line=None, token=None):
        if seen["repo"] is None:
            fail()
        Repo_Service.services_repo_remove(dest)
        write_files(dest, seen["repo"])
        return seen["sha"]

    def build(app_path, image_tag, support_level, on_line=None, extra_instruction=None):
        seen["builds"].append((app_path.name, image_tag))
        seen["contexts"][app_path.name]={path.relative_to(app_path).as_posix(): path.read_text(encoding="utf-8")
                                         for path in app_path.rglob("*") if path.is_file()}

    def create(session, service_name, image_uri, port, health_check_path="/", **kwargs):
        seen["creates"].append((port, health_check_path, kwargs.get("environment")))
        return Express_Status(service_arn="arn:svc", service_name="dw-r-1")

    def update(session, service_arn, image_uri, port, health_check_path="/", **kwargs):
        seen["updates"].append((port, health_check_path, kwargs.get("environment")))

    fakes=[(pipeline_module.Repo_Service, "services_repo_clone", clone),
           (pipeline_module.Build_Service, "services_build_image", build),
           (pipeline_module.Build_Service, "services_build_image_config", lambda image_tag: dict(CONFIG)),
           (pipeline_module.Build_Service, "services_build_push",
            lambda session, image_tag, repository_name, version, on_line=None: IMAGE),
           (pipeline_module.Build_Service, "services_build_remove_local", lambda tags: seen["removed"].extend(tags)),
           (pipeline_module.Express_Service, "services_express_create", create),
           (pipeline_module.Express_Service, "services_express_update", update),
           (pipeline_module.Express_Service, "services_express_delete", lambda session, service_arn: None),
           (pipeline_module.Express_Service, "services_express_wait",
            lambda *a, **kw: Express_Status(service_arn="arn:svc", endpoint="https://x.example")),
           (pipeline_module.Aws_Account_Service, "services_aws_account_build_session", fake_build_session)]
    for owner, name, fake in fakes:
        monkeypatch.setattr(owner, name, staticmethod(fake))

    return seen


async def create_deploy(client, **options) -> int:
    response=await client.post("/api/deploys", json={"repo_url": "https://github.com/o/r", **options})
    return response.json()["d_id"]


async def stub_progress(d_id, **fields):
    async with AsyncSessionLocal() as db:
        await Deploy_Crud.crud_deploy_update(db, d_id, fields)
        await db.commit()


async def row(d_id):
    async with AsyncSessionLocal() as db:
        return await Deploy_Crud.crud_deploy_get_by_d_id(db, d_id)


async def logs(client, d_id) -> list[dict]:
    return (await client.get(f"/api/deploys/{d_id}/logs")).json()


# 한 번 빌드까지 끝낸 함께 배포의 저장 값
def saved(**fields) -> dict:
    return {"status": "failed", "commit_sha": SHA, "language": "python", "support_level": "official", "app_dir": "backend",
            "front_dir": "frontend", "dockerfile": "FROM python:3.12\n# saved\n", "dockerfile_source": "template_rule",
            "port": 18080, "health_check_path": "/__dw_health", "back_port": 9123, "back_health_path": "/health", **fields}


def tags(d_id) -> list[tuple[str, str]]:
    return [("front", f"deploy-wizard-{d_id}-front:aaaaaaa"), ("back", f"deploy-wizard-{d_id}-back:aaaaaaa"),
            ("final", f"deploy-wizard-{d_id}:aaaaaaa")]


def test_pipeline_dockerfile_fields():
    result=Dockerfile_Result(dockerfile="FROM x\n", port=8000, health_check_path="/health", source="template_rule")

    assert Deploy_Pipeline.pipeline_dockerfile_fields(result, True) == {
        "dockerfile": "FROM x\n", "dockerfile_source": "template_rule", "port": 18080, "health_check_path": "/__dw_health",
        "back_port": 8000, "back_health_path": "/health"}
    assert Deploy_Pipeline.pipeline_dockerfile_fields(result, False) == {
        "dockerfile": "FROM x\n", "dockerfile_source": "template_rule", "port": 8000, "health_check_path": "/health"}


# DB 선택 취소가 되돌릴 값에 함께 배포의 열도 있다
def test_pipeline_live_snapshot_has_stack_fields():
    assert {"front_dir", "back_port", "back_health_path"} <= set(LIVE_SNAPSHOT_FIELDS)


@pytest.mark.asyncio
async def test_pipeline_fullstack_first_deploy(client, monkeypatch):
    seen=stub_world(monkeypatch, {**FULL, "backend/Dockerfile": "FROM scratch\n# repo\n"})
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert seen["builds"] == tags(d_id)
    assert [(port, path) for port, path, _ in seen["creates"]] == [(18080, "/__dw_health")]
    assert (deploy.port, deploy.health_check_path, deploy.back_port, deploy.back_health_path) == (18080, "/__dw_health", 8000, "/")
    assert (deploy.app_dir, deploy.front_dir, deploy.dockerfile_source) == ("backend", "frontend", "template_rule")

    # 주소는 화면 복사본에서만 바꾸고, 원본 클론은 그대로
    assert 'const API="/api"' in seen["contexts"]["front"]["src/api.js"]
    clone=pipeline_module.settings.work_path / f"deploy_{d_id}"
    assert "localhost:8081" in (clone / "frontend/src/api.js").read_text(encoding="utf-8")
    assert not (clone / "backend/.dockerignore").exists()
    assert "# repo" not in seen["contexts"]["back"]["Dockerfile"]
    assert "127.0.0.1:8000" in seen["contexts"]["final"]["nginx.conf"]
    assert f"FROM deploy-wizard-{d_id}-back:aaaaaaa" in seen["contexts"]["final"]["Dockerfile"]

    messages=[log["message"] for log in await logs(client, d_id)]
    assert any("frontend/src/api.js:1  http://localhost:8081 → /api" in message for message in messages)
    assert any("백엔드의 Dockerfile 을 쓰지 않아요" in message for message in messages)
    assert not any("지금은 하나만 배포합니다" in message for message in messages)

    assert {f"deploy-wizard-{d_id}-front:aaaaaaa", f"deploy-wizard-{d_id}-back:aaaaaaa",
            f"deploy-wizard-{d_id}:aaaaaaa"} <= set(seen["removed"])


@pytest.mark.asyncio
async def test_pipeline_fullstack_front_build_failure(client, monkeypatch):
    seen=stub_world(monkeypatch, FULL)

    def build(app_path, image_tag, support_level, on_line=None, extra_instruction=None):
        seen["builds"].append((app_path.name, image_tag))
        raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build --platform", "npm ERR! Missing script")

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_fix", staticmethod(fail))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step) == ("failed", "building")
    assert "화면 빌드에 실패했어요" in deploy.error_msg and "frontend" in deploy.error_msg
    assert json.loads(deploy.explain)["summary"] == "화면(프론트) 빌드가 실패했습니다."
    assert [folder for folder, _ in seen["builds"]] == ["front"]


# 빌더 인프라 오류(Builder_Unavailable)도 화면 코드 탓이 아니다 - 감싸지 않고 그대로 올려 빌드 단계에서 이어하게 한다
@pytest.mark.asyncio
async def test_pipeline_fullstack_front_build_builder_unavailable(client, monkeypatch):
    stub_world(monkeypatch, FULL)

    def build(*_a, **_kw):
        raise Builder_Unavailable("빌드 인스턴스가 중간에 멈췄어요 (상태 terminated) - 다시 시도해 주세요", "tail")

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step) == ("failed", "building")
    assert deploy.error_msg.startswith("빌드 인스턴스가 중간에 멈췄어요")
    assert "화면 빌드에 실패" not in deploy.error_msg


# Docker 에 못 닿는 오류는 화면 코드 탓이 아니다 - 그대로 올린다
@pytest.mark.asyncio
async def test_pipeline_fullstack_front_build_docker_unreachable(client, monkeypatch):
    stub_world(monkeypatch, FULL)

    def build(*_a, **_kw):
        raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build", "error during connect: open //./pipe/docker_engine")

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.error_step == "building" and "화면 빌드에 실패" not in deploy.error_msg
    assert json.loads(deploy.explain)["summary"] == "Docker가 실행 중이 아닙니다."


@pytest.mark.asyncio
async def test_pipeline_fullstack_backend_self_fix_keeps_public_port(client, monkeypatch):
    seen=stub_world(monkeypatch, FULL)
    real_build=pipeline_module.Build_Service.services_build_image
    failed=[]

    def build(app_path, *args, **kwargs):
        real_build(app_path, *args, **kwargs)
        if app_path.name == "back" and not failed:
            failed.append(True)
            raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build", "ERROR: failed to solve")

    async def fix(result, output, detect):
        return result.model_copy(update={"port": 9000, "source": "llm_fix", "reason": "포트"})

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_fix", staticmethod(fix))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert (deploy.port, deploy.health_check_path, deploy.back_port, deploy.fix_count) == (18080, "/__dw_health", 9000, 1)
    assert [folder for folder, _ in seen["builds"]] == ["front", "back", "back", "final"]
    assert "127.0.0.1:9000" in seen["contexts"]["final"]["nginx.conf"]


@pytest.mark.asyncio
async def test_pipeline_fullstack_resume_from_deploying(client, monkeypatch):
    seen=stub_world(monkeypatch)
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(fail))
    d_id=await create_deploy(client, app_mode="fullstack")
    await stub_progress(d_id, **saved(error_step="deploying", image_uri=IMAGE, repository_name="deploy-wizard/r-1"))

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert [(port, path) for port, path, _ in seen["creates"]] == [(18080, "/__dw_health")]
    assert seen["builds"] == []


@pytest.mark.asyncio
async def test_pipeline_fullstack_resume_from_building(client, monkeypatch):
    seen=stub_world(monkeypatch)
    d_id=await create_deploy(client, app_mode="fullstack")
    await stub_progress(d_id, **saved(error_step="building"))
    write_files(pipeline_module.settings.work_path / f"deploy_{d_id}", FULL)

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert seen["builds"] == tags(d_id)
    assert seen["contexts"]["back"]["Dockerfile"] == "FROM python:3.12\n# saved\n"
    assert "127.0.0.1:9123/health" in seen["contexts"]["final"]["nginx.conf"]
    assert [(port, path) for port, path, _ in seen["creates"]] == [(18080, "/__dw_health")]


@pytest.mark.asyncio
async def test_pipeline_fullstack_resume_from_generating(client, monkeypatch):
    seen=stub_world(monkeypatch)
    d_id=await create_deploy(client, app_mode="fullstack")
    await stub_progress(d_id, **saved(error_step="generating", dockerfile=None, back_port=None, back_health_path=None))
    write_files(pipeline_module.settings.work_path / f"deploy_{d_id}", FULL)

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert seen["builds"] == tags(d_id)
    assert (deploy.port, deploy.back_port) == (18080, 8000)


@pytest.mark.asyncio
async def test_pipeline_fullstack_front_gone_stops_at_analyzing(client, monkeypatch):
    seen=stub_world(monkeypatch, BACK)
    d_id=await create_deploy(client, app_mode="fullstack")
    await stub_progress(d_id, **saved(status="queued", error_step=None, image_uri=IMAGE, repository_name="deploy-wizard/r-1",
                                      service_arn="arn:svc"))

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step) == ("failed", "analyzing")
    assert "함께 배포" in deploy.error_msg
    assert seen["builds"] == [] and seen["updates"] == []


# 복사본을 못 만들면 그 이유(detail)를 그대로 남긴다
@pytest.mark.asyncio
async def test_pipeline_fullstack_prepare_conflict_logs_detail(client, monkeypatch):
    stub_world(monkeypatch, FULL)

    def prepare(*_a, **_kw):
        raise HTTPException(status_code=409, detail="바꿀 주소를 찾지 못했어요")

    monkeypatch.setattr(pipeline_module.Stack_Service, "services_stack_prepare", staticmethod(prepare))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step, deploy.error_msg) == ("failed", "analyzing", "바꿀 주소를 찾지 못했어요")


# 환경변수·DB 감지는 분석 화면과 같은 이름 - 예시 파일의 이름은 넣고 화면 빌드 변수는 뺀다. 이미지를 만드는 폴더에는 .env* 가 없다
@pytest.mark.asyncio
async def test_pipeline_fullstack_env_names_match_analysis(client, monkeypatch, tmp_path):
    seen=stub_world(monkeypatch, ROOT_BACK)
    d_id=await create_deploy(client, app_mode="fullstack", db_mode="none")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_msg) == ("needs_input", None)
    names={env["name"] for env in (await client.get(f"/api/deploys/{d_id}/env")).json()}
    assert names == {"APP_TITLE", "DATABASE_URL"}
    assert any("PostgreSQL" in log["message"] for log in await logs(client, d_id))

    write_files(tmp_path / "advice", ROOT_BACK)
    advice=await Advice_Service.services_advice_inspect(tmp_path / "advice", SHA)
    assert next(need.count for need in advice.needs if need.kind == "env_vars") == len(names)

    assert [folder for folder, _ in seen["builds"]] == ["front", "back", "final"]
    assert not [name for files in seen["contexts"].values() for name in files if Path(name).name.startswith(".env")]
    workspace=pipeline_module.settings.work_path / f"stack_{d_id}"
    assert not list(workspace.rglob(".env*"))
    assert not (pipeline_module.settings.work_path / f"stack_{d_id}_scan").exists()


# 함께 배포에서는 사용자의 PORT 를 컨테이너에 넣지 않는다. 앱 하나 배포는 지금처럼 넣는다
@pytest.mark.asyncio
@pytest.mark.parametrize("app_mode, expected", [("fullstack", {"GREETING": "hi"}), (None, {"GREETING": "hi", "PORT": "5000"})])
async def test_pipeline_port_env(client, monkeypatch, app_mode, expected):
    seen=stub_world(monkeypatch)
    monkeypatch.setattr(pipeline_module.Dockerfile_Service, "services_dockerfile_write", staticmethod(lambda *a, **kw: None))
    d_id=await create_deploy(client, app_mode=app_mode)
    await stub_progress(d_id, **saved(error_step="deploying", image_uri=IMAGE, repository_name="deploy-wizard/r-1"))
    async with AsyncSessionLocal() as db:
        await Env_Service.services_env_update(db, d_id, "PORT", Env_Update(value="5000", kind="config"))
        await Env_Service.services_env_update(db, d_id, "GREETING", Env_Update(value="hi", kind="config"))

    await Deploy_Pipeline.pipeline_run(d_id)

    assert seen["creates"][0][2] == expected
    warned=[log for log in await logs(client, d_id) if log["level"] == "warn" and "PORT" in log["message"]]
    assert len(warned) == (1 if app_mode == "fullstack" else 0)


# 자동 복구(재시작·되돌리기)도 공개 포트·상태 확인 경로를 쓰고 PORT 를 넣지 않는다
@pytest.mark.asyncio
async def test_recovery_of_fullstack_deploy(client, monkeypatch, notified, aws_session):
    async with AsyncSessionLocal() as db:
        d_id=await make_deploy(db)
        await Deploy_Crud.crud_deploy_update(db, d_id, {"app_mode": "fullstack", "port": 18080,
                                                        "health_check_path": "/__dw_health", "back_port": 8000})
        await db.commit()
        await Env_Service.services_env_update(db, d_id, "PORT", Env_Update(value="5000", kind="config"))
        await Env_Service.services_env_update(db, d_id, "GREETING", Env_Update(value="hi", kind="config"))
        i_id=await make_incident(db, d_id)
        fakes=Fakes(healthy_images=(PREV_IMAGE,))

        await Recovery_Service.services_recovery_start(db, i_id, **fakes.kwargs())

    assert [update[2:] for update in fakes.updates] == [(image, 18080, "/__dw_health", {"GREETING": "hi"})
                                                        for image in (CUR_IMAGE, PREV_IMAGE)]
    assert fakes.checked[0] == "https://abc.example.com/__dw_health"


# 처음 배포 -> 멈춤 -> 다시 켜기 -> 다시 배포 -> 이미지를 지운 뒤 다시 켜기 - 매번 18080 과 /__dw_health
@pytest.mark.asyncio
async def test_pipeline_fullstack_lifecycle_keeps_public_port(client, monkeypatch):
    seen=stub_world(monkeypatch, FULL)
    d_id=await create_deploy(client, app_mode="fullstack")
    started=[]
    monkeypatch.setattr(Deploy_Pipeline, "pipeline_start",
                        staticmethod(lambda d_id, start_step=None: started.append(start_step) or True))

    # 버튼을 누른 뒤 파이프라인을 직접 돌린다
    async def press(action:str) -> None:
        response=await client.post(f"/api/deploys/{d_id}/{action}")
        assert response.status_code < 300, response.text
        await Deploy_Pipeline.pipeline_run(d_id, started[-1])
        deploy=await row(d_id)
        assert deploy.status == "running", deploy.error_msg

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code < 300
    seen["builds"].clear()
    await press("start")
    assert started[-1] == "deploying" and seen["builds"] == []

    await press("redeploy")
    assert seen["builds"] == tags(d_id)

    assert (await client.post(f"/api/deploys/{d_id}/stop")).status_code < 300
    await stub_progress(d_id, image_uri=None, repository_name=None)
    seen["builds"].clear()
    await press("start")
    assert started[-1] is None and seen["builds"] == tags(d_id)

    sent=[(port, path) for port, path, _ in seen["creates"] + seen["updates"]]
    assert sent == [(18080, "/__dw_health")] * 4


@pytest.mark.asyncio
async def test_pipeline_without_app_mode_deploys_one_app(client, monkeypatch):
    seen=stub_world(monkeypatch, FULL)
    d_id=await create_deploy(client)

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert seen["builds"] == [("backend", f"deploy-wizard-{d_id}:aaaaaaa")]
    assert [(port, path) for port, path, _ in seen["creates"]] == [(8000, "/")]
    assert (deploy.front_dir, deploy.back_port) == (None, None)

    messages=[log["message"] for log in await logs(client, d_id)]
    assert any("지금은 하나만 배포합니다" in message for message in messages)
    assert len([message for message in messages if "함께 배포" in message]) == 1


# 이유 한 줄을 위한 판정이 죽어도 배포는 지금처럼 끝난다
@pytest.mark.asyncio
async def test_pipeline_without_app_mode_ignores_plan_error(client, monkeypatch):
    stub_world(monkeypatch, FULL)

    def broken(*_a, **_kw):
        raise RuntimeError("scan")

    monkeypatch.setattr(pipeline_module.Stack_Service, "services_stack_plan", staticmethod(broken))
    d_id=await create_deploy(client)

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await row(d_id)).status == "running"


@pytest.mark.asyncio
async def test_pipeline_single_mode_deploys_backend(client, monkeypatch):
    seen=stub_world(monkeypatch, NODE_LATE)
    d_id=await create_deploy(client, app_mode="single")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert (deploy.app_dir, deploy.port, deploy.front_dir) == ("service", 3000, None)
    assert [folder for folder, _ in seen["builds"]] == ["service"]
    assert any("client" in log["message"] and "하나만" in log["message"] for log in await logs(client, d_id))


# 생성 단계부터 이어 해도 처음 고른 백엔드를 배포한다
@pytest.mark.asyncio
async def test_pipeline_single_mode_resume_from_generating(client, monkeypatch):
    seen=stub_world(monkeypatch)
    d_id=await create_deploy(client, app_mode="single")
    await stub_progress(d_id, status="failed", error_step="generating", commit_sha=SHA, language="node",
                        support_level="official", app_dir="service", dockerfile=None)
    write_files(pipeline_module.settings.work_path / f"deploy_{d_id}", NODE_LATE)

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await row(d_id)).status == "running"
    assert [folder for folder, _ in seen["builds"]] == ["service"]


NEW_SHA="b" * 40


# 화면 폴더의 빌드만 실패하게 한다. 돌려받은 목록을 비우면 다시 성공한다
def break_front(monkeypatch, output:str="npm ERR! Missing script") -> list:
    real_build=pipeline_module.Build_Service.services_build_image
    broken=[True]

    def build(app_path, *args, **kwargs):
        real_build(app_path, *args, **kwargs)
        if broken and app_path.name == "front":
            raise pipeline_module.Proc_Error("명령 실패 (exit 1) :docker build", output)

    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image", staticmethod(build))
    return broken


# 함께 배포만 판별·화면 빌드 실패 뒤에 클론부터 다시 한다 - 앱 하나 배포의 이어하기는 그대로
@pytest.mark.asyncio
@pytest.mark.parametrize("app_mode, error_step, error_msg, expected", [
    ("fullstack", "analyzing", "함께 배포를 할 수 없어요 - x", "cloning"),
    ("fullstack", "building", "화면 빌드에 실패했어요. frontend/ 의 코드를 확인해 주세요", "cloning"),
    ("fullstack", "building", "명령 실패 (exit 1) :docker build", "building"),
    ("single", "analyzing", "x", "analyzing"),
    ("single", "analyzing", "'백엔드만 배포'를 할 수 없어요 - x", "cloning"),
    (None, "analyzing", "x", "analyzing"),
    (None, "analyzing", "'백엔드만 배포'를 할 수 없어요 - x", "analyzing"),
    ("single", "building", "화면 빌드에 실패했어요", "building"),
])
async def test_pipeline_resume_from_fullstack(client, app_mode, error_step, error_msg, expected):
    d_id=await create_deploy(client, app_mode=app_mode)
    await stub_progress(d_id, **saved(error_step=error_step, error_msg=error_msg))

    assert await Deploy_Pipeline.pipeline_resume_from(d_id, await row(d_id)) == expected


@pytest.mark.asyncio
async def test_pipeline_fullstack_redeploy_after_analyzing_failure_takes_new_commit(client, monkeypatch):
    seen=stub_world(monkeypatch, BACK)
    d_id=await create_deploy(client, app_mode="fullstack")
    await Deploy_Pipeline.pipeline_run(d_id)
    assert (await row(d_id)).error_step == "analyzing"

    seen.update(repo=FULL, sha=NEW_SHA)
    assert (await client.post(f"/api/deploys/{d_id}/redeploy")).status_code < 300
    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert deploy.commit_sha == NEW_SHA
    assert [folder for folder, _ in seen["builds"]] == ["front", "back", "final"]


# 떠 있는 함께 배포의 화면 빌드가 두 번 실패해도 DB·입력한 값·서비스가 쓰는 값은 그대로이고, 고친 커밋은 새로 받는다
@pytest.mark.asyncio
async def test_pipeline_fullstack_front_failure_keeps_database_and_values(client, monkeypatch):
    seen=stub_world(monkeypatch, ROOT_BACK)
    broken=break_front(monkeypatch)
    monkeypatch.setattr(pipeline_module.Database_Service, "services_database_provision", staticmethod(fail))
    monkeypatch.setattr(pipeline_module.Database_Service, "services_database_allow_task_sg",
                        staticmethod(lambda *a, **kw: _done()))
    secrets=[]
    monkeypatch.setattr(pipeline_module.Express_Service, "services_express_update",
                        staticmethod(lambda *a, **kw: secrets.append((kw["secrets"], kw["environment"]))))

    d_id=await create_deploy(client, app_mode="fullstack", db_mode="create")
    await stub_progress(d_id, **saved(status="queued", app_dir=".", error_step=None, image_uri=IMAGE,
                                      repository_name="deploy-wizard/r-1", service_arn="arn:svc"))
    need=Database_Need(engine="postgres", env_style="url", env_names=["DATABASE_URL"])
    async with AsyncSessionLocal() as db:
        await Database_Crud.crud_database_create(db, {
            "d_id": d_id, "engine": "postgres", "env_style": "url", "env_names": json.dumps(need.env_names),
            "need_json": need.model_dump_json(), "identifier": f"dw-db-{d_id}", "state": "available",
            "endpoint": "db.example", "port": 5432, "secret_arn": "arn:secret", "security_group_id": "sg-1"})
        await db.commit()
        await Env_Service.services_env_update(db, d_id, "APP_TITLE", Env_Update(value="hi", kind="config"))

    for sha in (NEW_SHA, "c" * 40):
        seen["sha"]=sha
        await Deploy_Pipeline.pipeline_run(d_id)
        deploy=await row(d_id)
        assert (deploy.status, deploy.error_step, deploy.commit_sha) == ("failed", "building", sha), deploy.error_msg
        snapshot=json.loads(deploy.live_snapshot)
        assert (snapshot["commit_sha"], snapshot["status_before"], snapshot["back_port"]) == (SHA, "running", 9123)

    broken.clear()
    seen["sha"]="d" * 40
    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.commit_sha) == ("running", "d" * 40), deploy.error_msg
    async with AsyncSessionLocal() as db:
        database=await Database_Crud.crud_database_get_by_d_id(db, d_id)
    assert (database.state, database.identifier, database.secret_arn) == ("available", f"dw-db-{d_id}", "arn:secret")
    assert len(secrets) == 1 and "DATABASE_URL" in secrets[0][0] and secrets[0][1]["APP_TITLE"] == "hi"


async def _done():
    return 0


# 화면 빌드 로그의 이름은 백엔드 환경변수가 아니다
@pytest.mark.asyncio
async def test_pipeline_fullstack_front_failure_saves_no_env_names(client, monkeypatch):
    stub_world(monkeypatch, FULL)
    break_front(monkeypatch, "ReferenceError: GOOGLE_ID is not defined")
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    assert (await row(d_id)).error_step == "building"
    assert (await client.get(f"/api/deploys/{d_id}/env")).json() == []


# 함께 배포의 값 없는 PORT 는 채울 값이 아니다 - 개수·목록·[이어서 배포] 모두. 앱 하나 배포는 지금처럼 막는다
@pytest.mark.asyncio
@pytest.mark.parametrize("app_mode, pending", [("fullstack", 0), (None, 1)])
async def test_deploy_port_row_without_value(client, app_mode, pending):
    d_id=await create_deploy(client, app_mode=app_mode)
    await stub_progress(d_id, status="needs_input")
    async with AsyncSessionLocal() as db:
        read=await Env_Service.services_env_update(db, d_id, "PORT", Env_Update(kind="config"))

    assert read.required is (pending == 1)
    assert [env["required"] for env in (await client.get(f"/api/deploys/{d_id}/env")).json()] == [pending == 1]
    assert (await client.get(f"/api/deploys/{d_id}")).json()["env_pending"] == pending
    assert (await client.get("/api/deploys")).json()[0]["env_pending"] == pending

    response=await client.post(f"/api/deploys/{d_id}/env/continue")
    assert response.status_code == (409 if pending else 200), response.text


# 복사본을 만들다 난 그 밖의 오류는 서버 경로를 남기지 않는다 - 자세한 내용은 서버 로그에만
@pytest.mark.asyncio
@pytest.mark.parametrize("name, fail_at", [("services_stack_prepare", 1), ("services_stack_prepare", 2),
                                           ("services_stack_copy_examples", 1)])
async def test_pipeline_fullstack_copy_error_hides_server_path(client, monkeypatch, caplog, name, fail_at):
    stub_world(monkeypatch, FULL)
    real=getattr(pipeline_module.Stack_Service, name)
    calls=[]

    def broken(*args):
        calls.append(True)
        if len(calls) != fail_at:
            return real(*args)
        if name == "services_stack_prepare":
            raise HTTPException(status_code=500, detail="빌드용 복사본 만들기 실패 :/srv/secret-dir/x")
        raise OSError("/srv/secret-dir/x")

    monkeypatch.setattr(pipeline_module.Stack_Service, name, staticmethod(broken))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step, deploy.error_msg) == ("failed", "analyzing", "빌드용 복사본을 만들지 못했어요")
    assert not any("secret-dir" in log["message"] for log in await logs(client, d_id))
    assert "secret-dir" in caplog.text


# 화면 + API 로 가를 수 없는 레포들 - 판별 규칙의 첫 앱이 백엔드인 모양
GO_BACK={
    **FRONT,
    "server/go.mod": "module x\n\ngo 1.22\n",
    "server/main.go": "package main\nfunc main() {}\n",
    "server/Dockerfile": "FROM golang:1.22\n",
}
NEXT_SSR={
    **BACK,
    "web/package.json": json.dumps({"name": "w", "scripts": {"build": "next build", "start": "next start"},
                                    "dependencies": {"next": "^15.0.0"}}),
}
TWO_BACKS={
    "api/requirements.txt": "fastapi\nuvicorn\n",
    "api/main.py": "from fastapi import FastAPI\napp=FastAPI()\n",
    "worker/requirements.txt": "fastapi\nuvicorn\n",
    "worker/main.py": "from fastapi import FastAPI\napp=FastAPI()\n",
}
# 첫 앱이 화면인데 백엔드를 골라 올릴 수 없는 모양 - 루트 화면 + Go 백엔드, 화면만 둘
FRONT_FIRST_GO={
    "package.json": VITE_PACKAGE,
    "server/go.mod": "module x\n\ngo 1.22\n",
    "server/main.go": "package main\nfunc main() {}\n",
}
TWO_FRONTS={"admin/package.json": VITE_PACKAGE, "client/package.json": VITE_PACKAGE}


# '백엔드만'을 골랐는데 올라갈 앱이 화면이면 판별에서 멈춘다
@pytest.mark.asyncio
@pytest.mark.parametrize("repo, shown", [(FRONT_FIRST_GO, "루트"), (TWO_FRONTS, "admin/")])
async def test_pipeline_single_mode_stops_when_front_would_be_built(client, monkeypatch, repo, shown):
    seen=stub_world(monkeypatch, repo)
    d_id=await create_deploy(client, app_mode="single")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step) == ("failed", "analyzing")
    assert deploy.error_msg.startswith(f"'백엔드만 배포'를 할 수 없어요 - 배포될 {shown} 앱이 화면(정적 파일) 앱이고")
    assert seen["builds"] == [] and seen["creates"] == []

    # 레포를 고치고 다시 배포하면 새 커밋을 받는다
    seen.update(repo=FULL, sha=NEW_SHA)
    assert (await client.post(f"/api/deploys/{d_id}/redeploy")).status_code < 300
    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.commit_sha, deploy.app_dir) == ("running", NEW_SHA, "backend"), deploy.error_msg


# 올라갈 첫 앱이 화면이 아니면 가를 수 없는 레포여도 지금까지처럼 그 앱을 배포한다
@pytest.mark.asyncio
@pytest.mark.parametrize("repo, app_dir", [(GO_BACK, "server"), (NEXT_SSR, "backend"), (TWO_BACKS, "api")])
async def test_pipeline_single_mode_deploys_first_app_when_it_is_not_a_front(client, monkeypatch, repo, app_dir):
    seen=stub_world(monkeypatch, repo)
    d_id=await create_deploy(client, app_mode="single")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.app_dir) == ("running", app_dir), deploy.error_msg
    assert [folder for folder, _ in seen["builds"]] == [app_dir]


# 앱이 하나인 레포는 '백엔드만'이어도 그대로 배포한다
@pytest.mark.asyncio
async def test_pipeline_single_mode_one_app_repo(client, monkeypatch):
    seen=stub_world(monkeypatch, BACK)
    d_id=await create_deploy(client, app_mode="single")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.app_dir) == ("running", "backend"), deploy.error_msg
    assert [folder for folder, _ in seen["builds"]] == ["backend"]


# 백엔드가 루트인 '백엔드만'도 환경변수 이름은 분석 화면과 같다 - 화면 폴더의 이름은 넣지 않는다. 빌드는 원래 폴더에서
@pytest.mark.asyncio
async def test_pipeline_single_mode_env_names_match_analysis(client, monkeypatch, tmp_path):
    seen=stub_world(monkeypatch, ROOT_BACK)
    d_id=await create_deploy(client, app_mode="single", db_mode="none")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_msg, deploy.app_dir) == ("needs_input", None, ".")
    names={env["name"] for env in (await client.get(f"/api/deploys/{d_id}/env")).json()}
    assert names == {"APP_TITLE", "DATABASE_URL"}
    write_files(tmp_path / "advice", ROOT_BACK)
    advice=await Advice_Service.services_advice_inspect(tmp_path / "advice", SHA)
    assert next(need.count for need in advice.needs if need.kind == "env_vars") == len(names)

    assert [folder for folder, _ in seen["builds"]] == [f"deploy_{d_id}"]
    assert not (pipeline_module.settings.work_path / f"stack_{d_id}_scan").exists()


# 화면 폴더를 뺀 복사본을 못 만들어도 '백엔드만'은 분석 화면처럼 원래 폴더를 읽고 배포를 이어 간다
@pytest.mark.asyncio
async def test_pipeline_single_mode_env_copy_failure_reads_original(client, monkeypatch):
    stub_world(monkeypatch, FULL)

    def broken(*_a, **_kw):
        raise OSError("/srv/secret-dir/x")

    monkeypatch.setattr(pipeline_module.Stack_Service, "services_stack_prepare", staticmethod(broken))
    d_id=await create_deploy(client, app_mode="single")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert deploy.status == "running", deploy.error_msg
    assert not any("secret-dir" in log["message"] for log in await logs(client, d_id))


# 설정 파일을 쓰다 난 오류는 서버 경로를 남기지 않는다 - 자세한 내용은 서버 로그에만
@pytest.mark.asyncio
@pytest.mark.parametrize("name, error", [
    ("services_stack_write_front", OSError(28, "No space left on device", "/srv/secret-dir/x")),
    ("services_stack_write_front", ValueError("'/srv/secret-dir/x' is not in the subpath")),
    ("services_stack_write_final", PermissionError(13, "Permission denied", "/srv/secret-dir/x")),
    ("services_stack_write_final", ValueError("/srv/secret-dir/x")),
])
async def test_pipeline_fullstack_write_error_hides_server_path(client, monkeypatch, caplog, name, error):
    stub_world(monkeypatch, FULL)

    def broken(*_a, **_kw):
        raise error

    monkeypatch.setattr(pipeline_module.Stack_Render_Service, name, staticmethod(broken))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step, deploy.error_msg) == ("failed", "building", "빌드용 설정 파일을 만들지 못했어요")
    assert not any("secret-dir" in log["message"] for log in await logs(client, d_id))
    assert "secret-dir" in caplog.text


# 렌더러가 직접 만든 이유(경로 없음)는 그대로 보인다
@pytest.mark.asyncio
async def test_pipeline_fullstack_render_reason_reaches_user(client, monkeypatch):
    stub_world(monkeypatch, FULL)
    monkeypatch.setattr(pipeline_module.Build_Service, "services_build_image_config",
                        staticmethod(lambda image_tag: {"User": "", "Entrypoint": None, "Cmd": None}))
    d_id=await create_deploy(client, app_mode="fullstack")

    await Deploy_Pipeline.pipeline_run(d_id)

    deploy=await row(d_id)
    assert (deploy.status, deploy.error_step) == ("failed", "building")
    assert deploy.error_msg == "백엔드 이미지에 시작 명령이 없어서 함께 배포할 수 없어요"


# 함께 배포의 PORT 는 컨테이너에 넣지 않으니 값을 바꿔도 다시 배포할 것이 없다. 앱 하나 배포는 지금처럼 알린다
@pytest.mark.asyncio
@pytest.mark.parametrize("app_mode, expected", [("fullstack", False), ("single", True), (None, True)])
async def test_env_port_needs_redeploy(client, app_mode, expected):
    d_id=await create_deploy(client, app_mode=app_mode)
    await stub_progress(d_id, status="running", service_arn="arn:svc")

    put=await client.put(f"/api/deploys/{d_id}/env/PORT", json={"value": "5000", "kind": "config"})
    cleared=await client.delete(f"/api/deploys/{d_id}/env/PORT/value")
    other=await client.put(f"/api/deploys/{d_id}/env/GREETING", json={"value": "hi", "kind": "config"})

    assert (put.json()["needs_redeploy"], cleared.json()["needs_redeploy"]) == (expected, expected)
    assert other.json()["needs_redeploy"] is True
