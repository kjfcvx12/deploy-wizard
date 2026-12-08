import asyncio
import time
import unicodedata
from typing import Awaitable, Callable

from features.mcp.client import Wizard_Client, Wizard_Error
from features.mcp.guard import (
    UNTRUSTED_NOTICE,
    Confirm_Store,
    guard_connection_summary,
    guard_deploy_summary,
    guard_text_clip,
    guard_wrap_untrusted,
)

# AWS 리소스가 있거나 곧 생길 상태 (deleting 은 지우는 중이라 아직 남아 있어 센다) - 파이프라인 상태와 테스트로 맞춘다
LIVE_STATUSES=frozenset({
    "queued", "cloning", "analyzing", "generating", "building", "pushing", "provisioning_db", "deploying", "deleting",
    "running", "needs_input",
})
# wait_for_deploy 가 기다리다 멈추는 상태
TERMINAL_STATUSES=frozenset({"running", "failed", "needs_input", "stopped", "deleted"})

ADVICE_FIELDS=("tier", "confidence", "cpu", "memory", "cost", "reasons", "needs", "unknowns", "language", "support_level", "app_dir", "database", "fullstack")
# 한 달 금액으로 보는 기간 이름 (가격 응답의 periods 라벨)
MONTH_LABEL="한 달"
NO_PRICE_LINE="가격을 가져오지 못했습니다 — 요금이 계속 나옵니다"
DEFAULT_SPEC_NOTE="기본 사양(AWS 문서 기준, 실제 확인 전)"
SCALING_ERROR="자동 증설은 min_tasks, max_tasks, scale_metric, scale_target 네 값을 모두 주거나 모두 빼 주세요."
WAIT_MAX_SECONDS=120
LOG_TAIL_MAX=200
SERVER_AWS_DENIED="연결 블록 없이 배포할 수 없습니다 (이 서버는 서버 AWS 계정 사용을 허락하지 않았습니다). list_connections 로 AWS 가 연결된 블록을 고른 뒤 connection_id 를 넣어 주세요."
TOKEN_ERROR="확인 토큰이 없거나 만료됐거나 이미 썼습니다. 미리보기부터 다시 하세요"
CONFIRM_INSTRUCTION="사용자에게 이 내용을 보여 주고 명시적으로 승인을 받은 뒤에만 같은 도구를 confirm_token과 함께 다시 부르세요"
APP_MODES=("single", "fullstack")
APP_MODE_REQUIRED=("이 레포는 화면까지 함께 배포할 수 있어 app_mode 를 정해야 합니다. 아래 내용을 사용자에게 보여 주고 물은 뒤 "
                   "app_mode='fullstack'(화면까지 함께 배포 - '바꿀 곳'에 동의) 또는 app_mode='single'(백엔드만 배포)을 넣어 deploy 를 다시 불러 주세요.")
# "화면 + API" 목록 하나에서 보이는 최대 개수 - 넘는 것은 몇 개인지만 알린다
STACK_LIST_MAX=20
STACK_TEXT_FIELDS=("reason", "back_dir", "back_language", "front_dir", "framework")
STACK_LIST_FIELDS=("rewrites", "build_vars", "proxy", "warnings")
# 레포 글에서 빈칸으로 바꾸는 유니코드 분류 - 제어(Cc)·서식(Cf, 방향 뒤집기 포함)·줄·문단 나눔
STACK_HIDDEN_CATEGORIES=("Cc", "Cf", "Zl", "Zp")
FRAMEWORK_LABELS={"vite":"Vite", "cra":"CRA", "next":"Next.js"}
ONE_APP_REASON="앱을 하나만 찾았어요 - 화면 1개와 백엔드 1개가 있어야 해요"
DB_MODES=("create", "none")
DB_POLICIES=("snapshot", "keep", "drop")
# 삭제 방식별 한 줄 안내 - 미리보기가 이 말 그대로 보인다
DB_POLICY_NOTES={
    "snapshot":"삭제하면 DB는 지우고 최종 스냅샷을 남깁니다. 멈출 때 만든 스냅샷이 있으면 같이 남습니다 (스냅샷 보관 요금이 계속 나옵니다. 스냅샷을 지우면 복구할 수 없습니다)",
    "keep":"삭제해도 DB는 그대로 남깁니다 (DB 요금이 계속 나옵니다. 나중에 직접 지워야 합니다)",
    "drop":"삭제하면 DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요",
}
DROP_WARNING="[경고] DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요. 되돌릴 수 없습니다"
DROP_SECOND_WARNING="DB와 데이터가 영구 삭제됩니다 — 스냅샷도 남지 않아요"
# DB 줄이 있어도 지울 것이 없는 상태 - 감지만 됐거나 이미 지웠다
DB_NOTHING_TO_DELETE=(None, "detected", "deleted")
# 도구 이름 -> (HTTP 메서드, 경로 형식, 하는 일, 경고 문구들)
ACTION_SPECS={
    "redeploy":("POST", "/api/deploys/{d_id}/redeploy", "다시 배포", [
        "새 이미지를 빌드·푸시해 갱신합니다. 끝날 때까지 몇 분 걸리고 그동안 요금은 계속 나옵니다.",
    ]),
    "stop_deploy":("POST", "/api/deploys/{d_id}/stop", "멈춤", [
        "ECS 서비스가 지워져 요금은 멈추지만 다시 켜기에 약 10분 걸리고 주소가 바뀝니다. 이미지와 기록은 남습니다.",
    ]),
    "start_deploy":("POST", "/api/deploys/{d_id}/start", "다시 켜기", [
        "다시 켜면 요금이 다시 나옵니다. 약 10분 걸리고 주소가 바뀔 수 있습니다.",
    ]),
    "delete_deploy":("DELETE", "/api/deploys/{d_id}", "삭제", [
        "ECS 서비스와 ECR 이미지가 지워지고 되돌릴 수 없습니다. 다시 쓰려면 처음부터 배포해야 합니다.",
    ]),
}


# MCP 읽기 도구 로직 (기획서 5.2) - 첫 인자는 Wizard_Client, 결과는 JSON 으로 내보낼 수 있는 값
class Mcp_Service:

    # 배포 응답을 허용 목록 요약으로 줄이고 오류·해설이 있으면 데이터 안내문을 붙인다
    @staticmethod
    def services_mcp_summary(raw:dict) -> dict:
        summary=guard_deploy_summary(raw)
        if summary.get("error_msg") or raw.get("explain"):
            summary["notice"]=UNTRUSTED_NOTICE
        return summary

    # 저장소를 분석해 추천 사양을 돌려준다 (AWS 리소스는 만들지 않는다)
    @staticmethod
    async def services_mcp_analyze(client:Wizard_Client, repo_url:str, branch:str|None=None, github_installation_id:int|None=None) -> dict:
        body={"repo_url":repo_url}
        if branch:
            body["branch"]=branch
        if github_installation_id is not None:
            body["github_installation_id"]=github_installation_id
        raw=await client.client_request("POST", "/api/deploys/advice", json=body)
        result={name:raw[name] for name in ADVICE_FIELDS if name in raw}
        has_text=False
        for name in ("reasons", "unknowns"):
            if result.get(name):
                result[name]=[guard_text_clip(item) for item in result[name]]
                has_text=True
        if result.get("needs"):
            needs=[]
            for item in result["needs"]:
                if isinstance(item, dict):
                    item={**item, "message":guard_text_clip(item["message"])} if item.get("message") else item
                else:
                    item=guard_text_clip(item)
                needs.append(item)
            result["needs"]=needs
            has_text=True
        if result.get("app_dir"):
            result["app_dir"]=guard_text_clip(result["app_dir"])
            has_text=True
        if result.get("fullstack"):
            result["fullstack"]=Mcp_Service.services_mcp_stack_summary(result["fullstack"])
            has_text=True
        if has_text:
            result["notice"]=UNTRUSTED_NOTICE
        return result

    # 배포 목록 요약
    @staticmethod
    async def services_mcp_list_deploys(client:Wizard_Client) -> list[dict]:
        rows=await client.client_request("GET", "/api/deploys")
        return [Mcp_Service.services_mcp_summary(row) for row in rows]

    # 배포 하나의 요약과 (있으면) 데이터 표시로 감싼 원인 해설
    @staticmethod
    async def services_mcp_get_deploy(client:Wizard_Client, d_id:int) -> dict:
        raw=await client.client_request("GET", f"/api/deploys/{d_id}")
        result=Mcp_Service.services_mcp_summary(raw)
        explain=raw.get("explain")
        if explain:
            lines=[f"요약: {explain.get('summary') or ''}", f"원인: {explain.get('cause') or ''}"]
            lines.extend(f"조치: {action}" for action in explain.get("actions") or [])
            result["explain"]=guard_wrap_untrusted(lines)
        return result

    # 끝 상태가 될 때까지 (최대 120초) 일정 간격으로 다시 보고 마지막 상태를 돌려준다
    @staticmethod
    async def services_mcp_wait(
        client:Wizard_Client,
        d_id:int,
        max_seconds:int=60,
        poll_seconds:float=5,
        sleep:Callable[[float], Awaitable[None]]=asyncio.sleep,
        now:Callable[[], float]=time.monotonic,
    ) -> dict:
        limit=min(max(max_seconds, 1), WAIT_MAX_SECONDS)
        poll=max(poll_seconds, 0.5)
        started=now()
        while True:
            raw=await client.client_request("GET", f"/api/deploys/{d_id}")
            result=Mcp_Service.services_mcp_summary(raw)
            if result["status"] in TERMINAL_STATUSES:
                result["waited_out"]=False
                return result
            remaining=limit - (now() - started)
            if remaining <= 0:
                result["waited_out"]=True
                return result
            await sleep(min(poll, remaining))

    # 마지막 tail 줄(1~200)을 "[단계] 수준 내용" 문자열로 만들어 데이터 표시로 감싼다
    @staticmethod
    async def services_mcp_logs(client:Wizard_Client, d_id:int, tail:int=50) -> dict:
        count=min(max(tail, 1), LOG_TAIL_MAX)
        rows=await client.client_logs_tail(d_id, count)
        return guard_wrap_untrusted([f"[{row.get('step')}] {row.get('level')} {row.get('message')}" for row in rows])

    # 지난 실패 이력 - 단계·시각과 데이터 표시로 감싼 오류 문구
    @staticmethod
    async def services_mcp_issues(client:Wizard_Client, d_id:int) -> list[dict]:
        rows=await client.client_request("GET", f"/api/deploys/{d_id}/issues")
        return [
            {
                "step":row.get("step"),
                "created_at":row.get("created_at"),
                "error_msg":guard_wrap_untrusted([row["error_msg"]] if row.get("error_msg") else []),
            }
            for row in rows
        ]

    # 공개 주소 응답 상태
    @staticmethod
    async def services_mcp_health(client:Wizard_Client, d_id:int) -> dict:
        raw=await client.client_request("GET", f"/api/deploys/{d_id}/health")
        return {
            "health":raw.get("health"),
            "status_code":raw.get("status_code"),
            "detail":guard_text_clip(raw["detail"]) if raw.get("detail") else raw.get("detail"),
        }

    # 블록·연결 요약 목록 (비밀값·역할 ARN·전체 계정 ID 없음)
    @staticmethod
    async def services_mcp_connections(client:Wizard_Client) -> list[dict]:
        rows=await client.client_request("GET", "/api/accounts/connections")
        return [guard_connection_summary(row) for row in rows]

    # 요금이 나오는 배포인가 - 진행·실행 상태, 또는 서비스가 남아 있는 실패 (멈춤은 ARN 을 지우고 생성 전 실패는 ARN 이 없다)
    @staticmethod
    def services_mcp_is_live(row:dict) -> bool:
        status=row.get("status")
        return status in LIVE_STATUSES or (status == "failed" and bool(row.get("service_arn")))

    # 살아 있는 배포 수가 한도 이상이면 Wizard_Error
    @staticmethod
    async def services_mcp_live_check(client:Wizard_Client, max_live:int) -> None:
        rows=await client.client_request("GET", "/api/deploys")
        live=sum(1 for row in rows if Mcp_Service.services_mcp_is_live(row))
        if live >= max_live:
            raise Wizard_Error(
                f"살아 있는 배포가 {live}개로 한도({max_live}개)에 이르렀습니다. 요금이 계속 나오므로 "
                "새 배포 전에 다른 배포를 먼저 멈추거나 삭제해 주세요."
            )

    # 블록 번호로 (AWS 계정 행 id, GitHub 설치 행 id, 이름)을 찾는다 - 없거나 AWS 가 확인되지 않았으면 Wizard_Error
    @staticmethod
    async def services_mcp_resolve_connection(client:Wizard_Client, connection_id:int) -> tuple[int, int|None, str]:
        rows=await Mcp_Service.services_mcp_connections(client)
        row=next((item for item in rows if item["c_id"] == connection_id), None)
        if row is None:
            raise Wizard_Error(f"연결 {connection_id}번을 찾을 수 없습니다. list_connections 로 번호를 확인해 주세요.")
        aws=row.get("aws")
        if aws is None or aws.get("status") != "verified":
            raise Wizard_Error("AWS 연결이 아직 확인되지 않았습니다. 웹 화면에서 AWS 연결을 마친 뒤 다시 시도해 주세요.")
        github=row.get("github")
        return aws["a_id"], (github["g_id"] if github else None), row["label"]

    # 연결 블록 없이 서버 AWS 계정으로 배포해도 되는지 서버에 묻고, 안 되면 Wizard_Error (그 경로가 없는 옛 서버 404 는 허락으로 본다 - 401 등 나머지 오류는 그대로 알린다)
    @staticmethod
    async def services_mcp_server_aws_check(client:Wizard_Client) -> None:
        try:
            raw=await client.client_request("GET", "/api/accounts/server-aws")
        except Wizard_Error as e:
            if e.status_code == 404:
                return
            raise
        if not (raw or {}).get("allowed"):
            raise Wizard_Error(SERVER_AWS_DENIED)

    # 확인 토큰을 소비한다 - 맞지 않으면 Wizard_Error
    @staticmethod
    def services_mcp_consume(store:Confirm_Store, token:str, tool:str, args:dict) -> None:
        if not store.store_consume(token, tool, args):
            raise Wizard_Error(TOKEN_ERROR)

    # 미리보기 결과를 만들고 토큰을 발급한다 (실행하지 않는다)
    @staticmethod
    def services_mcp_preview(store:Confirm_Store, tool:str, args:dict, summary:str, warnings:list[str]) -> dict:
        return {
            "status":"confirmation_required",
            "action":tool,
            "summary":summary,
            "warnings":warnings,
            "confirm_token":store.store_issue(tool, args),
            "expires_in_seconds":store.ttl_seconds,
            "instruction":CONFIRM_INSTRUCTION,
        }

    # 새 배포의 사양·계획·증설 인자 중 값이 있는 것만 (미리보기·토큰·실행 본문이 같은 값을 쓴다)
    @staticmethod
    def services_mcp_deploy_options(
        cpu:str|None, memory:str|None, planned_hours:float|None,
        min_tasks:int|None, max_tasks:int|None, scale_metric:str|None, scale_target:int|None,
    ) -> dict:
        options={
            "cpu":cpu, "memory":memory, "planned_hours":planned_hours, "min_tasks":min_tasks,
            "max_tasks":max_tasks, "scale_metric":scale_metric, "scale_target":scale_target,
        }
        return {name:value for name, value in options.items() if value is not None}

    # DB 인자 중 값이 있는 것만 - 값이 올바르지 않으면 Wizard_Error (미리보기·토큰·실행 본문이 같은 값을 쓴다)
    @staticmethod
    def services_mcp_db_options(db_mode:str|None, db_delete_policy:str|None) -> dict:
        if db_mode is not None and db_mode not in DB_MODES:
            raise Wizard_Error("db_mode 는 create(DB 만들기) 또는 none(DB 없이 배포) 만 쓸 수 있습니다.")
        if db_delete_policy is not None and db_delete_policy not in DB_POLICIES:
            raise Wizard_Error("db_delete_policy 는 snapshot(스냅샷 남기고 삭제)·keep(DB 남김)·drop(스냅샷 없이 삭제) 중 하나여야 합니다.")
        options={"db_mode":db_mode, "db_delete_policy":db_delete_policy}
        return {name:value for name, value in options.items() if value is not None}

    # 새 배포 미리보기의 DB 줄들 - 분석이 찾은 DB 와 고른 값에 따라 무엇이 만들어지고 삭제하면 어떻게 되는지 보인다
    @staticmethod
    def services_mcp_db_lines(advice:dict, db_options:dict) -> list[str]:
        found=advice.get("database")
        mode=db_options.get("db_mode")
        policy=db_options.get("db_delete_policy") or "snapshot"
        if mode == "none":
            return ["DB: 만들지 않고 배포합니다 (앱이 DB를 쓰면 연결되지 않을 수 있습니다)"]
        lines=[]
        if found:
            lines.append(f"DB: {guard_text_clip(found)}")
        if mode == "create":
            lines.append("DB: 배포 중 RDS PostgreSQL(db.t4g.micro)을 새로 만들어 연결합니다. 떠 있는 동안 DB 요금이 따로 나옵니다")
        elif found or Mcp_Service.services_mcp_wants_database(advice, db_options):
            lines.append("DB: DB를 만들지는 배포 중에 사용자에게 한 번 더 묻습니다 (db_mode 로 미리 고를 수 있습니다)")
            # 이 도구에는 그 질문에 답하는 길이 없다 - 고르지 않으면 배포가 DB 질문(needs_input)에서 멈춰 버린다
            lines.append("DB: 이 도구로는 배포 중의 DB 질문에 답할 수 없어요. 사용자에게 DB를 만들지 물어 db_mode='create'(DB 만들기) 또는 db_mode='none'(DB 없이 배포)을 함께 넘기세요. 안 넘기면 배포가 DB 질문(needs_input)에서 멈춥니다")
        if lines:
            lines.append(f"DB 삭제 시: {DB_POLICY_NOTES[policy]}")
        return lines

    # app_mode 가 있으면 담는다 - 값이 올바르지 않으면 Wizard_Error (미리보기·토큰·실행 본문이 같은 값을 쓴다)
    @staticmethod
    def services_mcp_app_options(app_mode:str|None) -> dict:
        if app_mode is None:
            return {}
        if app_mode not in APP_MODES:
            raise Wizard_Error("app_mode 는 fullstack(화면까지 함께 배포) 또는 single(앱 하나만 배포) 만 쓸 수 있습니다.")
        return {"app_mode":app_mode}

    # 레포에서 온 글 하나 - 제어·방향·줄바꿈 문자를 빈칸으로(확인 문구를 속이지 못하게) 바꾼 뒤 마스킹·자른다
    @staticmethod
    def services_mcp_stack_text(value:str|None) -> str|None:
        if value is None:
            return None
        return guard_text_clip("".join(" " if unicodedata.category(c) in STACK_HIDDEN_CATEGORIES else c for c in str(value)))

    # 분석 응답의 fullstack 을 정해진 항목만 남겨 줄인다 - 긴 목록은 잘라 <이름>_omitted 에 남은 개수를 둔다 (다시 통과해도 같다)
    @staticmethod
    def services_mcp_stack_summary(raw:dict) -> dict:
        text=Mcp_Service.services_mcp_stack_text
        result={"available":raw.get("available") is True}
        for name in STACK_TEXT_FIELDS:
            result[name]=text(raw.get(name))
        for name in STACK_LIST_FIELDS:
            items=raw.get(name) or []
            if name == "rewrites":
                result[name]=[{"path":text(item.get("path")), "line":item.get("line"), "before":text(item.get("before"))}
                              for item in items[:STACK_LIST_MAX]]
            else:
                result[name]=[text(item) for item in items[:STACK_LIST_MAX]]
            omitted=(raw.get(f"{name}_omitted") or 0) + max(len(items) - STACK_LIST_MAX, 0)
            if omitted:
                result[f"{name}_omitted"]=omitted
        return result

    # 새 배포 미리보기의 "화면 + API" 줄들 - 함께 배포하면 무엇을 바꾸는지(사용자가 동의하는 목록) 보인다
    @staticmethod
    def services_mcp_stack_lines(advice:dict, app_mode:str|None) -> list[str]:
        if not advice.get("fullstack"):
            return []
        stack=Mcp_Service.services_mcp_stack_summary(advice["fullstack"])
        if not stack["available"]:
            return [f"화면 + API: 함께 배포할 수 없어 앱 하나만 배포합니다 - {stack['reason'] or '이유를 알 수 없어요'}"]
        if app_mode == "single":
            return ["화면 + API: 백엔드만 배포합니다 (화면은 올라가지 않습니다)"]

        back, front=("루트" if folder == "." else f"{folder}/" for folder in (stack["back_dir"], stack["front_dir"]))
        framework=FRAMEWORK_LABELS.get(stack["framework"], stack["framework"])
        lines=[f"화면 + API: 백엔드 {back} ({stack['back_language']}) · 화면 {front} ({framework})"]

        omitted=stack.get("rewrites_omitted", 0)
        total=len(stack["rewrites"]) + omitted
        if total:
            lines.append(f"바꿀 곳 {total}곳 (빌드용 복사본에서만 바꾸고 GitHub 레포는 그대로입니다)")
            lines.extend(f"  {rule['path']}:{rule['line']}  {rule['before']} → /api" for rule in stack["rewrites"])
            if omitted:
                lines.append(f"  … 외 {omitted}곳은 여기에 보이지 않습니다. 함께 배포하면 그곳도 바뀝니다 (전체 목록은 웹 화면에서 확인하세요)")
        for name, title in (("build_vars", "/api 를 넣는 빌드 변수"), ("proxy", "그대로 전달하는 개발 서버 중계 경로")):
            if stack[name]:
                rest=stack.get(f"{name}_omitted")
                lines.append(f"{title}: {', '.join(stack[name])}" + (f" 외 {rest}개" if rest else ""))
        lines.extend(f"화면 + API 주의: {warning}" for warning in stack["warnings"])
        if stack.get("warnings_omitted"):
            lines.append(f"화면 + API 주의: 외 {stack['warnings_omitted']}개는 생략했습니다")

        if app_mode == "fullstack":
            lines.append("화면까지 함께 배포합니다 (화면과 API 가 같은 주소)")
        return lines

    # 함께 배포할 수 있는데 app_mode 가 없거나(안 고르면 화면이 올라갈 수도 있다), fullstack 을 골랐는데 할 수 없으면 Wizard_Error
    @staticmethod
    def services_mcp_stack_check(advice:dict, app_mode:str|None) -> None:
        stack=advice.get("fullstack") or {}
        if app_mode is None and stack.get("available") is True:
            lines=Mcp_Service.services_mcp_stack_lines(advice, app_mode)
            raise Wizard_Error("\n".join([APP_MODE_REQUIRED, UNTRUSTED_NOTICE, *lines]))
        if app_mode != "fullstack" or stack.get("available") is True:
            return
        reason=Mcp_Service.services_mcp_stack_text(stack.get("reason")) or ONE_APP_REASON
        raise Wizard_Error(
            "이 레포는 화면까지 함께 배포할 수 없습니다. app_mode 를 빼거나 'single' 로 다시 불러 주세요. "
            f"이유 {UNTRUSTED_NOTICE}: {reason}"
        )

    # 증설 값은 네 개를 모두 주거나 모두 빼야 한다 - 아니면 Wizard_Error
    @staticmethod
    def services_mcp_scaling_check(options:dict) -> None:
        given=[name for name in ("min_tasks", "max_tasks", "scale_metric", "scale_target") if name in options]
        if given and len(given) != 4:
            raise Wizard_Error(SCALING_ERROR)

    # DB 를 만들게 되는 배포인지 - db_mode 를 create 로 골랐거나, 고르지 않았는데 분석이 PostgreSQL 을 만들 수 있다고 본 경우 (none 이면 아니다)
    @staticmethod
    def services_mcp_wants_database(advice:dict, db_options:dict) -> bool:
        mode=db_options.get("db_mode")
        if mode is not None:
            return mode == "create"
        return any(isinstance(need, dict) and need.get("kind") == "database" and need.get("supported") is True for need in advice.get("needs") or [])

    # 비용 추정을 부른다 - 값이 잘못된 요청(400·422)은 그대로 던지고, 가격을 못 얻은 경우(503·연결 실패 등)는 None. database 가 참일 때만 DB 줄을 요청한다
    @staticmethod
    async def services_mcp_estimate(client:Wizard_Client, options:dict, database:bool=False) -> dict|None:
        body={name:options[name] for name in ("cpu", "memory", "planned_hours", "max_tasks") if name in options}
        if database:
            body["database"]=True
        try:
            return await client.client_request("POST", "/api/pricing/estimate", json=body)
        except Wizard_Error as e:
            if e.status_code in (400, 422):
                raise
            return None

    # 달러 금액을 소수 넷째 자리까지 보인다
    @staticmethod
    def services_mcp_usd(value:float|None) -> str:
        return f"${float(value or 0):.4f}"

    # 비용 추정 응답을 한국어 줄들로 만든다 - 모든 숫자는 응답 값 그대로, 응답 속 글은 마스킹·자르기
    @staticmethod
    def services_mcp_cost_lines(estimate:dict|None) -> list[str]:
        if not estimate:
            return [NO_PRICE_LINE]
        usd=Mcp_Service.services_mcp_usd
        lines=[]
        spec=f"사양 {guard_text_clip(estimate.get('spec_label') or '')}"
        if estimate.get("spec_is_default"):
            spec+=f" - {DEFAULT_SPEC_NOTE}"
        lines.append(spec)
        for item in estimate.get("components") or []:
            name=guard_text_clip(item.get("name"))
            monthly=item.get("monthly_usd")
            if item.get("hourly_usd") is None:
                lines.append(f"- {name}: 가격 미확인")
            elif item.get("stopped_only"):
                lines.append(f"- {name}: 멈춰 있는 동안만 한 달 약 ${float(monthly or 0):.2f} (아래 합계에는 넣지 않음)")
            elif monthly is not None:
                lines.append(f"- {name}: 시간당 {usd(item.get('hourly_usd'))} (한 달 약 ${float(monthly):.2f})")
            else:
                lines.append(f"- {name}: 시간당 {usd(item.get('hourly_usd'))}")
        partial=" (DB 일부 가격 미확인 - 부분 합계)" if estimate.get("total_is_partial") else ""
        lines.append(f"합계: 시간당 {usd(estimate.get('hourly_usd'))}{partial}")
        periods=estimate.get("periods") or []
        month=next((p for p in periods if p.get("label") == MONTH_LABEL), None)
        if month is not None:
            lines.append(f"한 달 계속 켜 두면 약 ${float(month['usd']):.2f}{partial}")
        if any(item.get("stopped_only") for item in estimate.get("components") or []):
            stopped=estimate.get("stopped_monthly_usd")
            if stopped is None:
                lines.append("멈춰 있는 동안(DB를 지우고 스냅샷만 남김): 스냅샷 가격 미확인이라 금액을 모릅니다")
            else:
                lines.append(f"멈춰 있는 동안(DB를 지우고 스냅샷만 남김): 한 달 약 ${float(stopped):.2f} (스냅샷 상한 + 비밀)")
        if estimate.get("planned_hours") is not None and estimate.get("planned_usd") is not None:
            hours=float(estimate["planned_hours"])
            hours_text=str(int(hours)) if hours == int(hours) else str(hours)
            lines.append(f"{hours_text}시간 동안 약 ${float(estimate['planned_usd']):.2f}")
        if estimate.get("max_tasks") is not None and estimate.get("max_hourly_usd") is not None:
            lines.append(
                f"자동 증설로 최대 {estimate['max_tasks']}개까지 늘면 시간당 최대 {usd(estimate['max_hourly_usd'])}, "
                f"한 달 최대 ${float(estimate.get('max_monthly_usd') or 0):.2f}"
            )
        if estimate.get("arm64_saving_percent") is not None:
            saving=float(estimate["arm64_saving_percent"])
            saving_text=str(int(saving)) if saving == int(saving) else f"{saving:g}"
            lines.append(f"ARM64면 약 {saving_text}% 저렴하지만 이 마법사는 x86으로만 빌드합니다")
        not_included=[guard_text_clip(item) for item in estimate.get("not_included") or []]
        if not_included:
            lines.append("포함되지 않는 것: " + ", ".join(not_included))
        if estimate.get("basis_date"):
            lines.append(f"가격 기준일 {guard_text_clip(estimate['basis_date'])} (USD, 온디맨드 추정)")
        return lines

    # 끝난 동작의 결과 - 배포 요약에 status=done 과 배포의 실제 상태(deploy_status)를 붙인다
    @staticmethod
    def services_mcp_done(raw:dict) -> dict:
        return {**Mcp_Service.services_mcp_summary(raw), "status":"done", "deploy_status":raw.get("status")}

    # 새 배포 - 토큰 없이 부르면 분석·미리보기만, 토큰이 맞으면 배포를 만든다
    @staticmethod
    async def services_mcp_deploy(
        client:Wizard_Client,
        store:Confirm_Store,
        repo_url:str,
        branch:str|None=None,
        connection_id:int|None=None,
        confirm_token:str|None=None,
        max_live:int=3,
        cpu:str|None=None,
        memory:str|None=None,
        planned_hours:float|None=None,
        min_tasks:int|None=None,
        max_tasks:int|None=None,
        scale_metric:str|None=None,
        scale_target:int|None=None,
        db_mode:str|None=None,
        db_delete_policy:str|None=None,
        app_mode:str|None=None,
    ) -> dict:
        options=Mcp_Service.services_mcp_deploy_options(cpu, memory, planned_hours, min_tasks, max_tasks, scale_metric, scale_target)
        Mcp_Service.services_mcp_scaling_check(options)
        db_options=Mcp_Service.services_mcp_db_options(db_mode, db_delete_policy)
        app_options=Mcp_Service.services_mcp_app_options(app_mode)
        args={"repo_url":repo_url, "branch":branch, "connection_id":connection_id, **options, **db_options, **app_options}
        if confirm_token:
            Mcp_Service.services_mcp_consume(store, confirm_token, "deploy", args)
        await Mcp_Service.services_mcp_live_check(client, max_live)
        aws_id=None
        github_id=None
        label=None
        if connection_id is not None:
            aws_id, github_id, label=await Mcp_Service.services_mcp_resolve_connection(client, connection_id)
        # resolve 를 거치면 aws_id 는 connection_id 가 없을 때만 None 이다 (AWS 없는 블록은 resolve 가 이미 거절) - 서버 계정으로 가는 길은 이 한 가지
        if aws_id is None:
            await Mcp_Service.services_mcp_server_aws_check(client)

        if confirm_token:
            body={"repo_url":repo_url}
            if branch:
                body["branch"]=branch
            if aws_id is not None:
                body["aws_account_id"]=aws_id
            if github_id is not None:
                body["github_installation_id"]=github_id
            body.update(options)
            body.update(db_options)
            body.update(app_options)
            raw=await client.client_request("POST", "/api/deploys", json=body)
            return Mcp_Service.services_mcp_done(raw)

        advice=await Mcp_Service.services_mcp_analyze(client, repo_url, branch, github_id)
        Mcp_Service.services_mcp_stack_check(advice, app_mode)
        estimate=await Mcp_Service.services_mcp_estimate(client, options, Mcp_Service.services_mcp_wants_database(advice, db_options))
        spec=f"추천 사양 {advice.get('tier') or '알 수 없음'}"
        if advice.get("cpu") and advice.get("memory"):
            spec+=f" (CPU {advice['cpu']}, 메모리 {advice['memory']})"
        note=(advice.get("cost") or {}).get("note") or "트래픽에 따라 늘어납니다"
        summary=(
            f"레포 {repo_url} (브랜치 {branch or '기본'}) 를 AWS에 새로 배포합니다. "
            f"언어 {advice.get('language') or '알 수 없음'}, {spec}, 예상 비용: {note}."
        )
        if label:
            summary+=f" 연결: {label}."
        summary+="\n" + "\n".join(Mcp_Service.services_mcp_cost_lines(estimate))
        db_lines=Mcp_Service.services_mcp_db_lines(advice, db_options)
        if db_lines:
            summary+="\n" + "\n".join(db_lines)
        stack_lines=Mcp_Service.services_mcp_stack_lines(advice, app_mode)
        if stack_lines:
            summary+="\n" + "\n".join(stack_lines)
        warnings=[
            "ECR·ECS 서비스·ALB가 만들어지고 떠 있는 동안 요금이 계속 나옵니다.",
            "멈추거나 삭제하기 전까지 요금이 계속됩니다. 끝나면 stop_deploy 또는 delete_deploy 를 쓰세요.",
        ]
        if db_options.get("db_delete_policy") == "drop" and db_options.get("db_mode") != "none":
            warnings.append(DROP_WARNING + " (이 배포를 삭제할 때 delete_deploy 가 한 번 더 확인합니다)")
        warnings.extend(f"확인 필요: {guard_text_clip(item)}" for item in advice.get("unknowns") or [])
        preview=Mcp_Service.services_mcp_preview(store, "deploy", args, summary, warnings)
        if stack_lines:
            preview["notice"]=UNTRUSTED_NOTICE
        return preview

    # 기존 배포에 하는 동작 하나 - 토큰 없이 부르면 미리보기, 토큰이 맞으면 실행 (새 서비스가 생기는 동작은 한도를 두 번 확인한다)
    @staticmethod
    async def services_mcp_action(
        client:Wizard_Client, store:Confirm_Store, tool:str, d_id:int, confirm_token:str|None, max_live:int=3
    ) -> dict:
        method, path, title, warnings=ACTION_SPECS[tool]
        args={"d_id":d_id}
        if confirm_token:
            Mcp_Service.services_mcp_consume(store, confirm_token, tool, args)
            if tool == "start_deploy":
                await Mcp_Service.services_mcp_live_check(client, max_live)
            elif tool == "redeploy":
                target=await client.client_request("GET", f"/api/deploys/{d_id}")
                if not Mcp_Service.services_mcp_is_live(target):
                    await Mcp_Service.services_mcp_live_check(client, max_live)
            raw=await client.client_request(method, path.format(d_id=d_id))
            if tool == "delete_deploy":
                raw=raw or {}
                return {
                    "status":"done",
                    "message":guard_text_clip(raw.get("message") or "삭제했습니다."),
                    "deleted_count":len(raw.get("deleted") or []),
                }
            return Mcp_Service.services_mcp_done(raw)

        target=await client.client_request("GET", f"/api/deploys/{d_id}")
        if tool == "start_deploy" or (tool == "redeploy" and not Mcp_Service.services_mcp_is_live(target)):
            await Mcp_Service.services_mcp_live_check(client, max_live)
        current=Mcp_Service.services_mcp_summary(target)
        summary=f"배포 {d_id}번 ({current['repo_url']}, 지금 상태 {current['status']}) 을 {title}합니다."
        return Mcp_Service.services_mcp_preview(store, tool, args, summary, list(warnings))

    # 다시 배포 (미리보기 → 확인 → 실행)
    @staticmethod
    async def services_mcp_redeploy(
        client:Wizard_Client, store:Confirm_Store, d_id:int, confirm_token:str|None=None, max_live:int=3
    ) -> dict:
        return await Mcp_Service.services_mcp_action(client, store, "redeploy", d_id, confirm_token, max_live)

    # 멈춤 (미리보기 → 확인 → 실행)
    @staticmethod
    async def services_mcp_stop(client:Wizard_Client, store:Confirm_Store, d_id:int, confirm_token:str|None=None) -> dict:
        return await Mcp_Service.services_mcp_action(client, store, "stop_deploy", d_id, confirm_token)

    # 다시 켜기 (미리보기 → 확인 → 실행)
    @staticmethod
    async def services_mcp_start(
        client:Wizard_Client, store:Confirm_Store, d_id:int, confirm_token:str|None=None, max_live:int=3
    ) -> dict:
        return await Mcp_Service.services_mcp_action(client, store, "start_deploy", d_id, confirm_token, max_live)

    # 삭제 결과의 DB 부분 - 응답의 database 에서 정책·남은 스냅샷만 (식별자 목록은 개수로)
    @staticmethod
    def services_mcp_delete_database(raw:dict) -> dict|None:
        database=raw.get("database")
        if not database:
            return None
        result={
            "policy":database.get("policy"),
            "snapshot_id":guard_text_clip(database["snapshot_id"]) if database.get("snapshot_id") else None,
            "deleted_count":len(database.get("deleted") or []),
            "kept_count":len(database.get("kept") or []),
        }
        # 서버가 DB 처리를 백그라운드로 시작만 했으면 state(deleting) 가 온다 - 끝난 것이 아니니 그대로 알려 준다
        if database.get("state"):
            result["state"]=database["state"]
        return result

    # 삭제 (미리보기 → 확인 → 실행) - 지울 DB 가 있으면 정책(db_policy, 안 주면 기록된 값)이 미리보기와 토큰에 묶인다. drop 은 확인 토큰을 두 번 거친다
    @staticmethod
    async def services_mcp_delete(client:Wizard_Client, store:Confirm_Store, d_id:int, confirm_token:str|None=None, db_policy:str|None=None) -> dict:
        db_options=Mcp_Service.services_mcp_db_options(None, db_policy)
        target=await client.client_request("GET", f"/api/deploys/{d_id}")
        database=target.get("database") or {}
        if database.get("state") in DB_NOTHING_TO_DELETE:
            return await Mcp_Service.services_mcp_action(client, store, "delete_deploy", d_id, confirm_token)

        policy=db_options.get("db_delete_policy") or database.get("delete_policy") or "snapshot"
        if policy not in DB_POLICIES:
            raise Wizard_Error("DB 삭제 방식을 알 수 없습니다. db_policy 를 snapshot·keep·drop 중 하나로 주세요.")
        args={"d_id":d_id, "db_policy":policy}
        # drop 만 두 단계 - 첫 토큰은 두 번째 미리보기를 열고, 두 번째 토큰만 삭제를 실행한다 (토큰은 단계가 다른 인자에 묶여 있어 서로 바꿔 쓸 수 없다)
        first_args={**args, "confirm_step":1}
        last_args={**args, "confirm_step":2} if policy == "drop" else args

        if confirm_token:
            if store.store_consume(confirm_token, "delete_deploy", last_args):
                query="?db_policy=drop&confirm_drop=true" if policy == "drop" else f"?db_policy={policy}"
                raw=await client.client_request("DELETE", f"/api/deploys/{d_id}{query}") or {}
                result={
                    "status":"done",
                    "message":guard_text_clip(raw.get("message") or "삭제했습니다."),
                    "deleted_count":len(raw.get("deleted") or []),
                }
                database_result=Mcp_Service.services_mcp_delete_database(raw)
                if database_result:
                    result["database"]=database_result
                return result
            if policy == "drop" and store.store_consume(confirm_token, "delete_deploy", first_args):
                summary=f"배포 {d_id}번 ({target.get('repo_url')}) 의 DB를 스냅샷 없이 지웁니다. {DROP_SECOND_WARNING}."
                preview=Mcp_Service.services_mcp_preview(store, "delete_deploy", last_args, summary,
                                                         [DROP_WARNING, "한 번 더 승인하면 DB가 바로 지워집니다. 사용자가 다시 한 번 명시적으로 승인한 뒤에만 진행하세요"])
                preview["confirm_step"]="2/2"
                return preview
            raise Wizard_Error(TOKEN_ERROR)

        current=Mcp_Service.services_mcp_summary(target)
        summary=f"배포 {d_id}번 ({current['repo_url']}, 지금 상태 {current['status']}) 을 삭제합니다. {DB_POLICY_NOTES[policy]}."
        warnings=list(ACTION_SPECS["delete_deploy"][3])
        if policy == "drop":
            warnings.append(DROP_WARNING + " 이 승인 뒤에 한 번 더 확인합니다")
        preview=Mcp_Service.services_mcp_preview(store, "delete_deploy", first_args if policy == "drop" else args, summary, warnings)
        if policy == "drop":
            preview["confirm_step"]="1/2"
        return preview
