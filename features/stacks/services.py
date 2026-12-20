import os
import re
import shutil
import fnmatch
from pathlib import Path, PurePosixPath

from fastapi import HTTPException, status

from shared.masking import mask_text

from features.repos.scheme import Repo_App, Repo_Detect
from features.repos.services import Repo_Service, EXCLUDE_FILES
from features.stacks.scan import Stack_Scan_Service
from features.stacks.scheme import Stack_Plan, Stack_Rewrite, Stack_Summary


# 화면 앱의 start 명령 - 개발 서버나 파일 서버만. vite 는 뒤에 옵션만 온다 (vite build 는 서버를 띄우지 않는다)
FRONT_START_RE=re.compile(r"\s*(?:(?:react-scripts start|craco start|(?:npx )?serve|http-server)(?!\S)"
                          r"|vite(?: dev| preview)?(?=\s*$|\s+-))")
# 정적 export 인 next 의 기본 start
NEXT_START_RE=re.compile(r"\s*next start(?!\S)")
# 다른 명령을 이어 붙인 start 는 서버를 함께 띄울 수 있다
CHAIN_RE=re.compile(r"[&;|]")
# start 가 없어도 이 의존성이 있으면 서버다
SERVER_DEPS={"express", "fastify", "koa", "@nestjs/core", "hono", "@hapi/hapi"}
# start 앞의 cross-env 와 NAME=값 - 떼고 나서 위의 모양을 본다
ENV_PREFIX_RE=re.compile(r"""\s*(?:(?:cross-env|[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s"'&;|]*))\s+)*""")
NEXT_CONFIGS=("next.config.js", "next.config.mjs", "next.config.ts", "next.config.cjs")
NEXT_EXPORT_RE=re.compile(r"""output\s*:\s*["']export["']""")
BACK_LANGUAGES={"python", "node"}
DOCKERFILE_WARNING="함께 배포에서는 백엔드의 Dockerfile 을 쓰지 않아요"

# 빌드용 복사본에서 빼는 것 - 이미지에 비밀값이 들어가지 않게. 레포의 .dockerignore 와 Dockerfile 은 쓰지 않는다
COPY_SKIP_DIRS={".git", "node_modules", ".venv", "venv", "__pycache__"}
COPY_SKIP_FILES=(*EXCLUDE_FILES, ".netrc", ".pypirc", ".envrc", "*.env", ".git-credentials", "id_ecdsa*", "id_dsa*",
                 "*.ppk", "*.dockerignore", "Dockerfile", "Dockerfile.dw")
# 패키지 설치 설정 - 설치에 필요할 수 있어 인증값이 없을 때만 복사한다. _auth 는 _authToken 도 잡는다
PACKAGE_RC_FILES={".npmrc", ".yarnrc", ".yarnrc.yml"}
CREDENTIAL_MARKS=(b"_auth", b"_password", b"npmauthtoken", b"npmauthident")
# 주소 안의 인증값 (https://이름:비밀@host)
URL_USERINFO_RE=re.compile(rb"://[^/\s]+@")
# 환경변수 예시 파일 - 빌드용 복사본에서는 빠지지만 분석은 여기서 이름을 찾는다
ENV_EXAMPLE_FILES=(".env.example", ".env.sample", ".env.template")
# 이 이름 규칙은 데이터 파일에만 적용한다 - CredentialsForm.module.css 같은 소스는 남긴다
NAME_ONLY_PATTERNS=("credentials*", "secrets.*")
DATA_EXTS={"", ".json", ".yml", ".yaml", ".toml", ".ini", ".txt", ".csv", ".xml", ".properties"}


class Stack_Service:

    # package.json 의 의존성 이름
    @staticmethod
    def services_stack_deps(data:dict) -> set[str]:
        deps:set[str]=set()
        for key in ("dependencies", "devDependencies"):
            if isinstance(data.get(key), dict):
                deps|=set(data[key])
        return deps


    # next 설정에 output: "export" 가 있는지
    @staticmethod
    def services_stack_is_next_export(app_path:Path) -> bool:
        for name in NEXT_CONFIGS:
            text, _=Stack_Scan_Service.services_stack_scan_read(app_path / name)
            if text and NEXT_EXPORT_RE.search(Stack_Scan_Service.services_stack_scan_strip_comments(text)):
                return True
        return False


    # 빌드하면 파일만 나오는 화면 앱인지 - start 가 있는 CRA 도 화면이다
    @staticmethod
    def services_stack_is_front(app_path:Path) -> bool:
        if Stack_Scan_Service.services_stack_scan_is_link(app_path):
            return False

        data, _=Stack_Scan_Service.services_stack_scan_package(app_path)
        scripts=Stack_Scan_Service.services_stack_scan_scripts(data)
        build=scripts.get("build")
        start=scripts.get("start")
        if not build:
            return False

        # 1. 빌드 결과가 파일뿐인 도구인지
        deps=Stack_Service.services_stack_deps(data)
        if "nuxt" in deps or ("@sveltejs/kit" in deps and "@sveltejs/adapter-static" not in deps):
            return False

        is_next=Stack_Scan_Service.services_stack_scan_framework(data) == "next"
        if is_next:
            if "next export" not in build and not Stack_Service.services_stack_is_next_export(app_path):
                return False
        elif "vite" not in deps and "react-scripts" not in deps:
            return False

        # 2. start 가 서버를 띄우지 않는지
        if not start:
            return not deps & SERVER_DEPS

        command=start[ENV_PREFIX_RE.match(start).end():]
        if CHAIN_RE.search(command):
            return False

        return bool(FRONT_START_RE.match(command) or (is_next and NEXT_START_RE.match(command)))


    # 레포 루트에서 앱 폴더까지 심볼릭 링크가 끼어 있는지
    @staticmethod
    def services_stack_is_linked(repo_path:Path, app_dir:str) -> bool:
        path=repo_path
        for part in PurePosixPath(app_dir).parts:
            path=path / part
            if Stack_Scan_Service.services_stack_scan_is_link(path):
                return True
        return False


    # 이유 문장에 넣을 폴더 이름
    @staticmethod
    def services_stack_show(app_dir:str) -> str:
        if app_dir == ".":
            return "루트"
        return Stack_Scan_Service.services_stack_scan_safe(app_dir[:100]) + "/"


    # 함께 배포할 수 있는지 판정 - 앱이 하나면 None. 규칙만 쓴다
    @staticmethod
    def services_stack_plan(repo_path:Path, detect:Repo_Detect) -> Stack_Plan|None:
        apps=[Repo_App(**detect.model_dump(exclude={"other_apps"})), *detect.other_apps]
        if len(apps) < 2:
            return None

        # 1. 앱 수와 심볼릭 링크 - 링크는 읽기 전에 거른다
        if len(apps) > 2:
            return Stack_Plan(available=False,
                              reason=f"앱이 {len(apps)}개라 함께 배포할 수 없어요 - 화면 1개와 백엔드 1개일 때만 돼요")

        show=Stack_Service.services_stack_show
        for app in apps:
            if Stack_Service.services_stack_is_linked(repo_path, app.app_dir):
                return Stack_Plan(available=False,
                                  reason=f"{show(app.app_dir)} 폴더가 심볼릭 링크라 함께 배포할 수 없어요")

        # 2. 화면과 백엔드 가르기
        fronts=[app for app in apps
                if app.language == "node" and Stack_Service.services_stack_is_front(repo_path / app.app_dir)]

        for app in apps:
            if app.language != "node" or app in fronts:
                continue
            data, _=Stack_Scan_Service.services_stack_scan_package(repo_path / app.app_dir)
            if Stack_Service.services_stack_deps(data) & {"next", "nuxt"}:
                return Stack_Plan(available=False,
                                  reason=f"{show(app.app_dir)} 는 서버에서 화면을 그리는 앱(Next.js·Nuxt)이라 "
                                         "함께 배포할 수 없어요")

        names=", ".join(show(app.app_dir) for app in apps)
        if len(fronts) > 1:
            return Stack_Plan(available=False, reason=f"화면 앱이 2개({names})라 함께 배포할 수 없어요 - 백엔드가 없어요")
        if not fronts:
            return Stack_Plan(available=False,
                              reason=f"백엔드 앱이 2개({names})라 함께 배포할 수 없어요 - "
                                     "화면(Vite·CRA·정적 export) 앱을 찾지 못했어요")

        front=fronts[0]
        back=next(app for app in apps if app is not front)
        if back.language not in BACK_LANGUAGES or back.support_level != "official":
            return Stack_Plan(available=False,
                              reason=f"백엔드({show(back.app_dir)})가 {back.language} 라 함께 배포할 수 없어요 - "
                                     "Python·Node.js 백엔드만 돼요")

        # 3. 화면이 API를 부르는 방식 - 화면 폴더 안에 있는 백엔드 폴더는 읽지 않는다
        read=Stack_Scan_Service.services_stack_scan_front(repo_path / front.app_dir, (repo_path / back.app_dir,))

        return Stack_Plan(available=read.problem is None, reason=read.problem, back=back, front=front, read=read)


    # 판정 -> 분석 화면용 요약. 경로는 레포 기준으로 바꾼다
    @staticmethod
    def services_stack_summary(plan:Stack_Plan|None) -> Stack_Summary|None:
        if plan is None:
            return None

        safe=Stack_Scan_Service.services_stack_scan_safe
        summary=Stack_Summary(available=plan.available, reason=plan.reason)

        if plan.back:
            summary.back_dir=safe(plan.back.app_dir)
            summary.back_language=plan.back.language
            if plan.back.has_dockerfile:
                summary.warnings.append(DOCKERFILE_WARNING)

        if plan.front:
            summary.front_dir=safe(plan.front.app_dir)

        if plan.read:
            prefix="" if summary.front_dir in (None, ".") else f"{summary.front_dir}/"
            summary.framework=plan.read.framework
            summary.rewrites=[rule.model_copy(update={"path": prefix + rule.path}) for rule in plan.read.rewrites]
            summary.build_vars=list(plan.read.build_vars)
            summary.proxy=[rule.prefix for rule in plan.read.proxy]
            if plan.read.cra_proxy:
                summary.proxy.append("package.json 의 proxy")
            summary.warnings+=plan.read.warnings

        return summary


    # 합친 컨테이너에 넣을 환경변수 - PORT 는 넘기지 않는다 (파이프라인과 자동 복구가 같이 쓴다)
    @staticmethod
    def services_stack_environment(environment:dict[str, str]) -> dict[str, str]:
        return {name: value for name, value in environment.items() if name != "PORT"}


    # 설치 설정에 인증값이 있는지 - 못 읽으면 있는 것으로 본다
    @staticmethod
    def services_stack_has_credential(path:Path) -> bool:
        try:
            # UTF-16 으로 저장한 파일도 보이게 0 바이트를 뺀다
            content=path.read_bytes().replace(b"\x00", b"").lower()
        except OSError:
            return True

        return any(mark in content for mark in CREDENTIAL_MARKS) or bool(URL_USERINFO_RE.search(content))


    # 빌드용 복사본에서 뺄 것인지 - 심볼릭 링크는 따라가지도 복사하지도 않는다
    @staticmethod
    def services_stack_is_skipped(path:Path) -> bool:
        if Stack_Scan_Service.services_stack_scan_is_link(path):
            return True

        name=path.name.lower()
        if name in COPY_SKIP_DIRS or name == ".env" or name.startswith((".env.", ".env-", ".env_")):
            return True
        if path.is_dir():
            return False
        if name in PACKAGE_RC_FILES:
            return Stack_Service.services_stack_has_credential(path)

        is_data=os.path.splitext(name)[1] in DATA_EXTS
        return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in COPY_SKIP_FILES
                   if is_data or pattern not in NAME_ONLY_PATTERNS)


    # 앱 폴더 하나 복사 - 상대 앱 폴더는 뺀다
    @staticmethod
    def services_stack_copy(source:Path, dest:Path, other:Path) -> None:
        def ignore(base:str, names:list[str]) -> list[str]:
            return [name for name in names
                    if Path(base) / name == other or Stack_Service.services_stack_is_skipped(Path(base) / name)]

        Repo_Service.services_repo_remove(dest)
        shutil.copytree(source, dest, ignore=ignore)


    # 분석용 백엔드 복사본에만 예시 파일을 다시 넣는다 - 복사본에 있는 폴더만 보고 링크는 따라가지 않는다. 이미지를 만들 복사본에는 쓰지 않는다
    @staticmethod
    def services_stack_copy_examples(repo_path:Path, plan:Stack_Plan, workspace:Path) -> None:
        back_copy=workspace / "back"
        for base, _, _ in os.walk(back_copy):
            source=repo_path / plan.back.app_dir / Path(base).relative_to(back_copy)
            for path in source.iterdir():
                if (path.name.lower() in ENV_EXAMPLE_FILES and not Stack_Scan_Service.services_stack_scan_is_link(path)
                        and path.is_file()):
                    shutil.copyfile(path, Path(base) / path.name)


    # 화면 복사본의 한 줄에서 주소를 /api 로 - 나머지 바이트(CRLF·BOM 등)는 그대로 둔다
    @staticmethod
    def services_stack_rewrite(front_copy:Path, rule:Stack_Rewrite, shown:str) -> None:
        path=front_copy / rule.path
        lines:list[bytes]=[]
        count=0

        # 복사본 밖을 가리키는 경로는 읽지도 않는다
        if path.resolve().is_relative_to(front_copy.resolve()) and path.is_file():
            lines=path.read_bytes().split(b"\n")

        # :808 이 :8081 을 건드리지 않게 뒤에 숫자가 없는 곳만
        if 0 < rule.line <= len(lines):
            pattern=re.escape(rule.before.encode("utf-8")) + rb"(?!\d)"
            lines[rule.line - 1], count=re.subn(pattern, b"/api", lines[rule.line - 1])

        if not count:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"{shown}:{rule.line} 에서 바꿀 주소 {rule.before} 를 찾지 못했어요")

        path.write_bytes(b"\n".join(lines))


    # 빌드용 복사본 workspace/front·back 만들기 - 주소는 화면 복사본에서만 바꾸고, 바꾼 줄을 돌려준다
    @staticmethod
    def services_stack_prepare(repo_path:Path, plan:Stack_Plan, workspace:Path) -> list[str]:
        if not (plan.available and plan.back and plan.front and plan.read):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=plan.reason or "함께 배포할 수 없는 레포예요")

        try:
            front_copy=workspace / "front"
            copies=[(front_copy, plan.front.app_dir, plan.back.app_dir),
                    (workspace / "back", plan.back.app_dir, plan.front.app_dir)]

            # 1. 지우기 전에 확인 - 원본 클론과 겹치는 곳은 건드리지 않는다
            clone=repo_path.resolve()
            for dest, app_dir, _ in copies:
                if Stack_Service.services_stack_is_linked(repo_path, app_dir):
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail=f"{Stack_Service.services_stack_show(app_dir)} 폴더가 "
                                               "심볼릭 링크라 복사할 수 없어요")

                target=dest.resolve()
                if target.is_relative_to(clone) or clone.is_relative_to(target):
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail="빌드 폴더가 원본 레포와 겹쳐서 복사할 수 없어요")

            # 2. 복사
            for dest, app_dir, other_dir in copies:
                Stack_Service.services_stack_copy(repo_path / app_dir, dest, repo_path / other_dir)

            # 3. 주소 바꾸기
            front_dir=Stack_Scan_Service.services_stack_scan_safe(plan.front.app_dir)
            prefix="" if front_dir == "." else f"{front_dir}/"
            changed=[]
            for rule in plan.read.rewrites:
                Stack_Service.services_stack_rewrite(front_copy, rule, prefix + rule.path)
                changed.append(f"{prefix}{rule.path}:{rule.line}  {rule.before} → /api")

            return changed

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"빌드용 복사본 만들기 실패 :{mask_text(str(e))[:200]}")
