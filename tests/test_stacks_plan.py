import os
import json

import pytest

from features.repos.scheme import Repo_App, Repo_Detect
from features.repos.services import Repo_Service
from features.stacks.scheme import Stack_Plan, Stack_Rewrite
from features.stacks.services import Stack_Service


VITE={"package.json": json.dumps({"scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.0.0"}}),
      "src/api.js": 'const A="http://localhost:8081"'}
PYTHON={"requirements.txt": "fastapi\n", "main.py": "app=None\n"}
EXPRESS={"package.json": json.dumps({"scripts": {"start": "node index.js"}, "dependencies": {"express": "^4.0.0"}})}
NEXT_SERVER={"package.json": json.dumps({"scripts": {"build": "next build", "start": "next start"},
                                         "dependencies": {"next": "14.0.0"}})}
JAVA={"pom.xml": "<project/>"}
DOCKERFILE_WARNING="함께 배포에서는 백엔드의 Dockerfile 을 쓰지 않아요"


# 레포 만들기 - {앱 폴더: {파일: 내용}}
def make_repo(tmp_path, apps:dict):
    for app_dir, files in apps.items():
        for name, content in files.items():
            path=tmp_path / app_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="")

    return tmp_path


# 만들고 판별해서 판정까지
def plan_of(tmp_path, apps:dict):
    repo=make_repo(tmp_path, apps)
    return Stack_Service.services_stack_plan(repo, Repo_Service.services_repo_detect(repo))


# package.json 하나짜리 화면 폴더
def package_dir(tmp_path, package, files:dict|None=None):
    content=package if isinstance(package, str) else json.dumps(package)
    return make_repo(tmp_path, {".": {"package.json": content, **(files or {})}})


def test_stack_plan_python_back_and_vite_front(tmp_path):
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": VITE})

    assert plan.available is True
    assert plan.reason is None
    assert (plan.back.app_dir, plan.front.app_dir) == ("backend", "frontend")
    assert plan.back.language == "python"
    assert plan.read.framework == "vite"
    assert type(plan.back) is Repo_App and type(plan.front) is Repo_App


def test_stack_plan_node_back_is_not_the_main_app(tmp_path):
    plan=plan_of(tmp_path, {"web": VITE, "zz-server": EXPRESS})

    assert plan.available is True
    assert (plan.back.app_dir, plan.front.app_dir) == ("zz-server", "web")


@pytest.mark.parametrize("start", ["react-scripts start", "craco start", "vite", "vite dev", "vite preview --host",
                                   "vite --port 3000", "serve -s build", "npx serve dist", "http-server dist", None])
def test_stack_is_front_start_scripts(tmp_path, start):
    scripts={"build": "react-scripts build"}
    if start:
        scripts["start"]=start

    path=package_dir(tmp_path, {"scripts": scripts, "dependencies": {"react-scripts": "5.0.1", "vite": "5"}})

    assert Stack_Service.services_stack_is_front(path) is True


@pytest.mark.parametrize("start", ["node index.js", "node server.js", "vite-node server.ts", "server", "serve:prod",
                                   "vite build && node server.js", "next start"])
def test_stack_is_front_rejects_server_start(tmp_path, start):
    path=package_dir(tmp_path, {"scripts": {"build": "vite build", "start": start}, "devDependencies": {"vite": "5"}})

    assert Stack_Service.services_stack_is_front(path) is False


@pytest.mark.parametrize("start,expected", [
    ("cross-env PORT=3001 react-scripts start", True),
    ("PORT=3001 react-scripts start", True),
    ("cross-env BROWSER=none PORT=3001 craco start", True),
    ('NODE_OPTIONS="--max-old-space-size=4096 --no-warnings" vite --host', True),
    ("PORT= vite", True),
    ("cross-env NODE_ENV=production node server.js", False),
    ("PORT=3001 node index.js", False),
    ("cross-env-shell-x react-scripts start", False),
])
def test_stack_is_front_env_prefix(tmp_path, start, expected):
    path=package_dir(tmp_path, {"scripts": {"build": "react-scripts build", "start": start},
                                "dependencies": {"react-scripts": "5.0.1"}})

    assert Stack_Service.services_stack_is_front(path) is expected


@pytest.mark.parametrize("package", [
    # Vite SSR 템플릿
    {"scripts": {"dev": "node server", "preview": "cross-env NODE_ENV=production node server",
                 "build": "npm run build:client && npm run build:server"},
     "dependencies": {"express": "4"}, "devDependencies": {"vite": "5"}},
    {"main": "server.js", "scripts": {"build": "vite build"},
     "dependencies": {"express": "4"}, "devDependencies": {"vite": "5"}},
    {"scripts": {"build": "tsc"}, "dependencies": {"express": "4"}, "devDependencies": {"vite": "5"}},
    *({"scripts": {"build": "vite build"}, "dependencies": {name: "1"}, "devDependencies": {"vite": "5"}}
      for name in ("fastify", "koa", "@nestjs/core", "hono", "@hapi/hapi")),
    *({"scripts": {"build": "vite build"}, "devDependencies": {"@sveltejs/kit": "2", adapter: "5", "vite": "5"}}
      for adapter in ("@sveltejs/adapter-node", "@sveltejs/adapter-auto")),
    *({"scripts": {"build": "vite build", "start": start}, "devDependencies": {"vite": "5"}}
      for start in ("vite & node server.js", "serve dist & node api.js", "serve -s dist && node api.js",
                    "vite --host; node api.js", "http-server dist | node log.js", "vite&node server.js")),
])
def test_stack_is_front_rejects_node_servers(tmp_path, package):
    assert Stack_Service.services_stack_is_front(package_dir(tmp_path, package)) is False


def test_stack_is_front_sveltekit_static(tmp_path):
    path=package_dir(tmp_path, {"scripts": {"build": "vite build"},
                                "devDependencies": {"@sveltejs/kit": "2", "@sveltejs/adapter-static": "3", "vite": "5"}})

    assert Stack_Service.services_stack_is_front(path) is True


# create-next-app 기본 scripts
NEXT_DEFAULT={"dev": "next dev", "build": "next build", "start": "next start", "lint": "next lint"}


@pytest.mark.parametrize("scripts,config,expected", [
    (NEXT_DEFAULT, 'export default { output: "export" }', True),
    ({**NEXT_DEFAULT, "build": "next build && next export"}, "export default {}", True),
    (NEXT_DEFAULT, "export default {}", False),
    ({**NEXT_DEFAULT, "start": "node server.js"}, 'export default { output: "export" }', False),
    ({**NEXT_DEFAULT, "start": "next start & node api.js"}, 'export default { output: "export" }', False),
])
def test_stack_is_front_next_default_scripts(tmp_path, scripts, config, expected):
    path=package_dir(tmp_path, {"scripts": scripts, "dependencies": {"next": "14"}}, {"next.config.mjs": config})

    assert Stack_Service.services_stack_is_front(path) is expected


def test_stack_is_front_next_export(tmp_path):
    by_script=package_dir(tmp_path / "a", {"scripts": {"build": "next build && next export"},
                                           "dependencies": {"next": "13"}})
    by_config=package_dir(tmp_path / "b", {"scripts": {"build": "next build"}, "dependencies": {"next": "14"}},
                          {"next.config.mjs": 'export default { output: "export" }'})
    commented=package_dir(tmp_path / "c", {"scripts": {"build": "next build"}, "dependencies": {"next": "14"}},
                          {"next.config.js": '// output: "export"\nmodule.exports={}'})

    assert Stack_Service.services_stack_is_front(by_script) is True
    assert Stack_Service.services_stack_is_front(by_config) is True
    assert Stack_Service.services_stack_is_front(commented) is False


@pytest.mark.parametrize("package", [
    "{깨짐", "[]", '"글자"', "null", "[" * 100_000,
    {"scripts": "vite build", "devDependencies": {"vite": "5"}},
    {"scripts": {"build": 1}, "devDependencies": {"vite": "5"}},
    {"scripts": {"build": "vite build"}, "devDependencies": ["vite"]},
    {"scripts": {"build": "nuxt build"}, "devDependencies": {"nuxt": "3", "vite": "5"}},
    {"scripts": {"build": "tsc"}, "dependencies": {"express": "4"}},
])
def test_stack_is_front_odd_package(tmp_path, package):
    assert Stack_Service.services_stack_is_front(package_dir(tmp_path, package)) is False


def test_stack_is_front_no_package(tmp_path):
    assert Stack_Service.services_stack_is_front(tmp_path) is False


def test_stack_plan_one_app_is_none(tmp_path):
    plan=plan_of(tmp_path, {"backend": PYTHON})

    assert plan is None
    assert Stack_Service.services_stack_summary(plan) is None


def test_stack_plan_three_apps(tmp_path):
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": VITE, "admin": VITE})

    assert plan.available is False
    assert "3" in plan.reason
    assert plan.back is None and plan.front is None


def test_stack_plan_unavailable_reasons_differ(tmp_path):
    cases={
        "backs": {"backend": PYTHON, "zz-server": EXPRESS},
        "fronts": {"admin": VITE, "web": VITE},
        "next": {"backend": PYTHON, "web": NEXT_SERVER},
        "java": {"backend": JAVA, "frontend": VITE},
    }
    reasons={}
    for name, apps in cases.items():
        plan=plan_of(tmp_path / name, apps)
        assert plan.available is False, name
        assert plan.back is None and plan.front is None, name
        reasons[name]=plan.reason

    assert len(set(reasons.values())) == 4
    assert "백엔드" in reasons["backs"] and "backend/" in reasons["backs"]
    assert "화면" in reasons["fronts"] and "web/" in reasons["fronts"]
    assert "서버에서 화면을 그리는" in reasons["next"] and "web/" in reasons["next"]
    assert "java" in reasons["java"]


def test_stack_plan_dockerfile_warning(tmp_path):
    plan=plan_of(tmp_path, {"backend": {**PYTHON, "Dockerfile": "FROM python:3.12\n"}, "frontend": VITE})
    summary=Stack_Service.services_stack_summary(plan)

    assert plan.available is True
    assert DOCKERFILE_WARNING in summary.warnings


def test_stack_plan_front_problem(tmp_path):
    front={**VITE, "src/api.js": 'a("http://localhost:8081")\nb("http://localhost:9000")'}
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": front})
    summary=Stack_Service.services_stack_summary(plan)

    assert plan.available is False
    assert plan.read.problem and plan.reason == plan.read.problem
    assert (plan.back.app_dir, plan.front.app_dir) == ("backend", "frontend")
    assert summary.available is False and summary.reason == plan.reason
    assert (summary.back_dir, summary.front_dir) == ("backend", "frontend")


@pytest.mark.parametrize("linked", ["frontend", "backend"])
def test_stack_plan_symlinked_app_dir(tmp_path, monkeypatch, linked):
    repo=make_repo(tmp_path, {"backend": PYTHON, "frontend": VITE})
    detect=Repo_Service.services_repo_detect(repo)
    real_islink=os.path.islink
    monkeypatch.setattr(os.path, "islink", lambda path: str(path) == str(repo / linked) or real_islink(path))

    plan=Stack_Service.services_stack_plan(repo, detect)

    assert plan.available is False
    assert f"{linked}/" in plan.reason and "심볼릭 링크" in plan.reason
    assert plan.read is None


def test_stack_plan_symlinked_parent_dir(tmp_path, monkeypatch):
    repo=make_repo(tmp_path, {"apps/api": PYTHON, "apps/web": VITE})
    detect=Repo_Service.services_repo_detect(repo)
    monkeypatch.setattr(os.path, "islink", lambda path: str(path) == str(repo / "apps"))

    plan=Stack_Service.services_stack_plan(repo, detect)

    assert plan.available is False
    assert "심볼릭 링크" in plan.reason


def test_stack_summary_fields_and_repo_paths(tmp_path):
    front={**VITE, "src/api.js": 'const A="http://localhost:8081"\nconst B=import.meta.env.VITE_API_URL',
           "vite.config.js": 'export default { server: { proxy: { "/auth": "http://localhost:8081" } } }'}
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": front})
    summary=Stack_Service.services_stack_summary(plan)

    assert summary.available is True
    assert (summary.back_dir, summary.back_language, summary.front_dir, summary.framework) == (
        "backend", "python", "frontend", "vite")
    assert summary.rewrites == [Stack_Rewrite(path="frontend/src/api.js", line=1, before="http://localhost:8081")]
    assert summary.build_vars == ["VITE_API_URL"]
    assert summary.proxy == ["/auth"]
    assert DOCKERFILE_WARNING not in summary.warnings
    # 원본은 화면 폴더 기준 그대로
    assert plan.read.rewrites[0].path == "src/api.js"


def test_stack_summary_root_front_has_no_prefix(tmp_path):
    plan=plan_of(tmp_path, {".": VITE, "server": EXPRESS})
    summary=Stack_Service.services_stack_summary(plan)

    assert summary.front_dir == "."
    assert [r.path for r in summary.rewrites] == ["src/api.js"]


def test_stack_summary_cra_proxy(tmp_path):
    package={"scripts": {"start": "react-scripts start", "build": "react-scripts build"},
             "dependencies": {"react-scripts": "5.0.1"}, "proxy": "http://localhost:8081"}
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": {"package.json": json.dumps(package)}})
    summary=Stack_Service.services_stack_summary(plan)

    assert summary.available is True
    assert summary.proxy == ["package.json 의 proxy"]


def test_stack_summary_is_json_safe(tmp_path):
    back=Repo_App(language="java", support_level="experimental", app_dir="b\udcff", manifest="pom.xml")
    front=Repo_App(language="node", support_level="official", app_dir="f\udcff", manifest="package.json")
    detect=Repo_Detect(**back.model_dump(), other_apps=[front])
    plan=Stack_Service.services_stack_plan(tmp_path, detect)

    Stack_Service.services_stack_summary(plan).model_dump_json()
    Stack_Service.services_stack_summary(Stack_Plan(available=True, back=back, front=front)).model_dump_json()


def test_stack_plan_sveltekit_is_not_yet_combinable(tmp_path):
    package={"scripts": {"build": "vite build"},
             "devDependencies": {"@sveltejs/kit": "2", "@sveltejs/adapter-static": "3", "vite": "5"}}
    plan=plan_of(tmp_path, {"backend": PYTHON, "frontend": {**VITE, "package.json": json.dumps(package)}})

    assert plan.available is False
    assert "SvelteKit 화면은 아직 함께 배포할 수 없어요" in plan.reason
    assert plan.reason == plan.read.problem
    assert (plan.read.framework, plan.read.out_dir) == ("vite", "dist")
    assert (plan.back.app_dir, plan.front.app_dir) == ("backend", "frontend")


def test_stack_plan_root_front_does_not_scan_the_back_folder(tmp_path):
    # 포트가 다른 주소와 빌드 변수가 백엔드에 있어도 화면 판정에 섞이지 않는다
    server={**EXPRESS, "index.js": 'log("http://localhost:5000", process.env.VITE_SERVER_URL)',
            "views/page.html": '<a href="http://localhost:5000">x</a>'}

    plan=plan_of(tmp_path, {".": VITE, "server": server})

    assert (plan.front.app_dir, plan.back.app_dir) == (".", "server")
    assert plan.available is True
    assert [rule.path for rule in plan.read.rewrites] == ["src/api.js"]
    assert plan.read.build_vars == []
    assert not [warning for warning in plan.read.warnings if "server" in warning or "VITE_" in warning]
