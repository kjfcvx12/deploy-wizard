import json
import logging
import os
import shlex
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from shared.masking import MASK, mask_text
from shared.proc import Proc_Error
from shared.settings import settings

from features.builds.remote_job import Builder_Job, Builder_Store, JOBS, JOBS_LOCK, LOG_MAX_BYTES, Log_Tail
from features.builds.services import Build_Service

# 원격 빌더 - 빌드마다 새 EC2 인스턴스를 켜고 S3 의 단계 객체로 일을 시킨다 (설계: docs/superpowers/specs/2026-12-17-remote-builder-design.md)
# 서버 쪽 S3 접근은 작업 역할 세션, EC2 는 서버 자신의 세션. 인스턴스가 올리는 로그·결과는 믿지 않는 입력이다

AGENT_SOURCE=Path(__file__).parent/"agent"/"agent.py"
STATE_CHECK_SECONDS=15
STEP_MARGIN_SECONDS=120
MIN_STEP_SECONDS=60
FIRST_STEP_EXTRA_SECONDS=600
INSPECT_TIMEOUT_SECONDS=60
DEAD_STATES=("shutting-down", "terminated", "stopping", "stopped")
RESULT_MAX_BYTES=64*1024
TAIL_CHARS=20000
MB=1024*1024
PUSH_TIMEOUT_SECONDS=1800
SLOT_WAIT_SECONDS=600
SLOT_LOG_EVERY_SECONDS=30
RESULT_MESSAGE_CHARS=200
CONFIG_KEYS=("User", "Entrypoint", "Cmd")
LAUNCH_LOCK=threading.Lock()
SWEEP_STATES=["pending", "running", "stopping", "stopped"]
SWEEP_ERROR_PREFIXES=("빌드 인스턴스 확인 못 함", "빌드 인스턴스 종료 실패")
SWEEP_ERROR_CHARS=160

logger=logging.getLogger(__name__)


# 빌더 자체(인스턴스·자리·시간·결과 읽기)의 문제 - 사용자 코드 탓이 아니라서 Dockerfile 자가수정을 하지 않는다. docker 종료 코드 실패는 그냥 Proc_Error
class Builder_Unavailable(Proc_Error):
    pass


# 지금 시각(초) - 시험에서 가짜 시계로 바꾼다
def _now() -> float:
    return time.time()


# 기다리기 - 시험에서 가짜 시계로 바꾼다
def _sleep(seconds:float) -> None:
    time.sleep(seconds)


class Remote_Builder:

    # 빌더 준비 - 작업을 등록만 한다 (인스턴스는 첫 빌드·이미지 설정·올리기에서 켠다)
    @staticmethod
    def services_builder_open(d_id:int, session:boto3.Session|None=None) -> None:
        if session is None:
            raise ValueError("원격 빌더에는 서버 AWS 세션이 필요해요")

        Remote_Builder.services_builder_close(d_id)
        with JOBS_LOCK:
            JOBS[d_id]=Builder_Job(d_id, uuid.uuid4().hex, session)


    # 빌더 정리 - 여러 번 불러도 안전하다. 켠 인스턴스를 끄고 이 작업의 S3 객체를 지운다 (실패는 경고만 남기고 삼킨다)
    @staticmethod
    def services_builder_close(d_id:int) -> None:
        with JOBS_LOCK:
            job=JOBS.pop(d_id, None)
        if job is None:
            return None

        Remote_Builder.builder_terminate(job)
        if job.job_session is not None:
            try:
                Builder_Store.store_assume(job)
                Builder_Store.store_clear(job)
            except Exception as e:
                logger.warning("빌더 작업 객체 정리 실패 (배포 %s): %s", d_id, mask_text(str(e)))

        return None


    # 켠 인스턴스를 끈다 - 끄기에 성공했거나 이미 없는 인스턴스면 끈 것으로 적고, 실패하면 경고만 남겨 다음에 다시 시도한다
    @staticmethod
    def builder_terminate(job:Builder_Job) -> None:
        if not job.launched or job.stopped:
            return

        try:
            job.session.client("ec2").terminate_instances(InstanceIds=[job.instance_id])
            job.stopped=True
        except ClientError as e:
            if str(e.response.get("Error", {}).get("Code", "")).startswith("InvalidInstanceID.NotFound"):
                job.stopped=True
            logger.warning("빌드 인스턴스 종료 실패 %s: %s", job.instance_id, mask_text(str(e)))
        except Exception as e:
            logger.warning("빌드 인스턴스 종료 실패 %s: %s", job.instance_id, mask_text(str(e)))


    # 작업 찾기 - open 이 안 불렸으면 한국어 오류
    @staticmethod
    def builder_job(d_id:int) -> Builder_Job:
        with JOBS_LOCK:
            job=JOBS.get(d_id)
        if job is None:
            raise ValueError("빌더가 준비되지 않았어요 - 배포를 처음부터 다시 시작해 주세요")

        return job


    # 빌드 폴더를 .git 을 뺀 tar.gz 임시 파일로 만든다 - 심볼릭 링크는 건너뛰고, 상한을 넘으면 만들지 않고 ValueError
    @staticmethod
    def services_builder_context(app_path:Path) -> Path:
        limit=settings.builder_context_max_mb*MB
        handle, name=tempfile.mkstemp(prefix="dw-ctx-", suffix=".tar.gz")
        os.close(handle)
        total=0

        try:
            with tarfile.open(name, mode="w:gz") as tar:
                for folder, dirs, files in os.walk(app_path):
                    dirs[:]=sorted(d for d in dirs if d!=".git" and not os.path.islink(os.path.join(folder, d)))
                    relative=os.path.relpath(folder, app_path)
                    if relative!=".":
                        tar.add(folder, arcname=relative.replace(os.sep, "/"), recursive=False)
                    for file_name in sorted(files):
                        path=os.path.join(folder, file_name)
                        if os.path.islink(path) or not os.path.isfile(path):
                            continue
                        total+=os.path.getsize(path)
                        if total>limit:
                            raise ValueError(f"빌드 폴더가 {total/MB:.0f} MB 를 넘어요 (상한 {settings.builder_context_max_mb} MB) - 큰 파일을 빼거나 .dockerignore 로 줄여 주세요")
                        tar.add(path, arcname=os.path.relpath(path, app_path).replace(os.sep, "/"), recursive=False)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

        return Path(name)


    # 인스턴스 시작 스크립트 - 주소는 shlex.quote 로 감싼다. 로그인 토큰 같은 비밀은 넣지 않는다 (올리기 단계 객체로만 온다)
    @staticmethod
    def services_builder_userdata(agent_url:str, step_url:str, max_minutes:int) -> str:
        minutes=max(1, int(max_minutes))
        return "\n".join([
            "#!/bin/bash",
            "set -u",
            "fail() { shutdown -h now; exit 1; }",
            f"nohup bash -c 'sleep {minutes}m; shutdown -h now' >/dev/null 2>&1 &",
            "dnf install -y docker iptables-nft || fail",
            "systemctl start docker || fail",
            "iptables -I DOCKER-USER -d 169.254.169.254 -j DROP || fail",
            f"curl -fsS --retry 5 --retry-delay 3 -o /opt/dw-agent.py {shlex.quote(agent_url)} || fail",
            f"DW_DEADLINE_MIN={minutes} python3 /opt/dw-agent.py {shlex.quote(step_url)}",
            "shutdown -h now",
            "",
        ])


    # 인스턴스 켜기 - 이미 켰으면 아무 일 없다. 에이전트 소스를 올리고 시작 템플릿으로 한 대만 켠다
    @staticmethod
    def builder_ensure_started(job:Builder_Job, on_line:Callable[[str], None]|None=None) -> None:
        if job.launched:
            return

        prefix=f"jobs/{job.job_id}/"
        source=AGENT_SOURCE.read_bytes().replace(b"\r\n", b"\n")
        Builder_Store.store_put(job, prefix+"agent.py", source)
        userdata=Remote_Builder.services_builder_userdata(
            Builder_Store.store_presign(job, prefix+"agent.py", "GET"),
            Builder_Store.store_presign(job, prefix+"step-1.json", "GET"),
            settings.builder_max_minutes)

        if on_line:
            on_line("빌드 인스턴스를 켜는 중이에요 (1~3분 걸려요)")

        tags=[{"Key":settings.managed_tag_key, "Value":settings.managed_tag_value},
              {"Key":"dw-role", "Value":"builder"}, {"Key":"dw-deploy", "Value":str(job.d_id)}]

        # 켜기 - 자리 확인과 같은 락 안에서 부른다
        def launch():
            try:
                return job.session.client("ec2").run_instances(
                    LaunchTemplate={"LaunchTemplateId":settings.builder_launch_template_id, "Version":"$Latest"},
                    MinCount=1, MaxCount=1, ClientToken=job.job_id, UserData=userdata,
                    TagSpecifications=[{"ResourceType":"instance", "Tags":tags}])
            except (ClientError, BotoCoreError) as e:
                raise Builder_Unavailable(f"빌드 인스턴스를 켜지 못했어요 :{mask_text(str(e))[:300]}")

        result=Remote_Builder.services_builder_wait_slot(job, on_line, launch)
        job.instance_id=result["Instances"][0]["InstanceId"]
        job.launched=True
        job.started_at=_now()


    # 빌더 인스턴스 찾기 조건 - 우리 태그와 dw-role=builder, 주어진 상태만 (서버 자신은 dw-role 이 없어 걸리지 않는다)
    @staticmethod
    def builder_filters(states:list[str]) -> list[dict]:
        return [{"Name":f"tag:{settings.managed_tag_key}", "Values":[settings.managed_tag_value]}, {"Name":"tag:dw-role", "Values":["builder"]},
                {"Name":"instance-state-name", "Values":list(states)}]


    # BUILDER=remote 인지
    @staticmethod
    def builder_is_remote() -> bool:
        return settings.builder.strip().lower()=="remote"


    # 정리 결과 줄이 오류 줄인지
    @staticmethod
    def builder_sweep_is_error(line:str) -> bool:
        return line.startswith(SWEEP_ERROR_PREFIXES)


    # 남은 빌드 인스턴스 정리 - 우리 태그와 dw-role=builder 가 둘 다 맞는 pending·running·stopping·stopped 만 찾아 줄로 돌려주고, terminate 면 끈다. 오류는 줄로 돌려준다
    @staticmethod
    def services_builder_sweep(session, terminate:bool) -> list[str]:
        lines=[]
        ids=[]

        try:
            ec2=session.client("ec2")
            token=None
            while True:
                params={"Filters":Remote_Builder.builder_filters(SWEEP_STATES)}
                if token: params["NextToken"]=token
                page=ec2.describe_instances(**params)
                for reservation in page.get("Reservations", []):
                    for instance in reservation.get("Instances", []):
                        tags={tag.get("Key"):tag.get("Value") for tag in instance.get("Tags", [])}
                        # 서버가 필터를 어겨도 우리 빌더가 아니면 건드리지 않는다
                        if tags.get(settings.managed_tag_key)!=settings.managed_tag_value or tags.get("dw-role")!="builder":
                            continue
                        if instance.get("State", {}).get("Name") not in SWEEP_STATES:
                            continue
                        deploy=str(tags.get("dw-deploy", ""))
                        lines.append(f"빌드 인스턴스 {instance['InstanceId']} (배포 {deploy if deploy.isdigit() else '?'})")
                        ids.append(instance["InstanceId"])
                token=page.get("NextToken")
                if not token:
                    break
        except Exception as e:
            return [f"{SWEEP_ERROR_PREFIXES[0]} :{mask_text(str(e))[:SWEEP_ERROR_CHARS]}"]

        if terminate and ids:
            try:
                ec2.terminate_instances(InstanceIds=ids)
            except Exception as e:
                lines.append(f"{SWEEP_ERROR_PREFIXES[1]} :{mask_text(str(e))[:SWEEP_ERROR_CHARS]}")

        return lines


    # 지금 돌고 있는 빌더 수 - 우리 태그가 붙은 pending·running 인스턴스 (쪽 나뉜 목록도 끝까지 센다)
    @staticmethod
    def builder_running_count(job:Builder_Job) -> int:
        filters=Remote_Builder.builder_filters(["pending", "running"])
        ec2=job.session.client("ec2")
        count=0
        token=None
        while True:
            params={"Filters":filters}
            if token: params["NextToken"]=token
            try:
                page=ec2.describe_instances(**params)
            except (ClientError, BotoCoreError) as e:
                raise Builder_Unavailable(f"빌드 자리를 확인하지 못했어요 :{mask_text(str(e))[:300]}")
            count+=sum(len(reservation.get("Instances", [])) for reservation in page.get("Reservations", []))
            token=page.get("NextToken")
            if not token:
                return count


    # 빌드 자리 기다리기 - 자리가 나면 (확인과 같은 락 안에서) launch 를 불러 그 값을 돌려준다. 10분을 넘기면 켜지 않고 Proc_Error
    @staticmethod
    def services_builder_wait_slot(job:Builder_Job, on_line:Callable[[str], None]|None=None, launch:Callable[[], object]|None=None):
        poll=max(settings.builder_poll_seconds, 1.0)
        begin=_now()
        last_log=None

        while True:
            with LAUNCH_LOCK:
                count=Remote_Builder.builder_running_count(job)
                if count<settings.builder_max_running:
                    return launch() if launch else None

            now=_now()
            if now-begin>=SLOT_WAIT_SECONDS:
                raise Builder_Unavailable(f"빌드가 몰려 있어요 :{SLOT_WAIT_SECONDS//60}분을 기다렸지만 빌드 자리가 나지 않았어요. 잠시 뒤 다시 시도해 주세요")
            if on_line and (last_log is None or now-last_log>=SLOT_LOG_EVERY_SECONDS):
                last_log=now
                on_line(f"빌드 자리를 기다립니다 ({count}/{settings.builder_max_running})")
            _sleep(poll)


    # 인스턴스 상태 이름 - 알 수 없으면(방금 켜서 아직 안 보임·조회 오류) None
    @staticmethod
    def builder_instance_state(job:Builder_Job) -> str|None:
        try:
            result=job.session.client("ec2").describe_instances(InstanceIds=[job.instance_id])
        except (ClientError, BotoCoreError) as e:
            logger.warning("빌드 인스턴스 상태 조회 실패 %s: %s", job.instance_id, mask_text(str(e)))
            return None

        for reservation in result.get("Reservations", []):
            for instance in reservation.get("Instances", []):
                return instance.get("State", {}).get("Name")

        return None


    # 새 로그 바이트를 읽어 줄로 내보낸다 - 2 MB 를 넘어 인스턴스가 앞부분을 잘라 내면 이어 읽을 수 없으니 알리고 멈춘다
    @staticmethod
    def builder_drain_log(job:Builder_Job, key:str, tail:Log_Tail, on_line:Callable[[str], None]|None) -> None:
        if tail.offset>=LOG_MAX_BYTES:
            return

        data=Builder_Store.store_get(job, key, tail.offset)
        if not data:
            return

        for line in tail.tail_feed(data):
            if on_line: on_line(line)
        if tail.offset>=LOG_MAX_BYTES and on_line:
            on_line("(빌드 로그가 2 MB 를 넘어 이후 출력은 끝난 뒤에 한꺼번에 보여 드려요)")


    # 결과 객체 검증 - 64 KB 이하 JSON 객체, ok(bool)·exit_code(int)·config(dict|None) 만 쓰고 모르는 키는 버린다. 어기면 ValueError
    @staticmethod
    def services_builder_parse_result(raw:bytes, secrets=()) -> dict:
        if len(raw)>RESULT_MAX_BYTES:
            raise ValueError("결과가 너무 커요")
        try:
            data=json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValueError("JSON 이 아니에요")

        exit_code=data.get("exit_code") if isinstance(data, dict) else None
        config=data.get("config") if isinstance(data, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
            raise ValueError("ok 가 없거나 참/거짓이 아니에요")
        if not isinstance(exit_code, int) or isinstance(exit_code, bool):
            raise ValueError("exit_code 가 정수가 아니에요")
        if config is not None and not isinstance(config, dict):
            raise ValueError("config 가 객체가 아니에요")

        message=str(data.get("message") or "")
        for secret in secrets:
            if secret: message=message.replace(secret, "***")

        return {"ok":data["ok"], "exit_code":exit_code, "message":mask_text(message)[:RESULT_MESSAGE_CHARS], "config":config}


    # 단계 결과 기다리기 - 로그를 줄로 내보내며 result-N 을 기다린다. 인스턴스가 사라지거나 제한시간이 지나면 Proc_Error
    @staticmethod
    def builder_wait_result(job:Builder_Job, n:int, timeout:int, on_line:Callable[[str], None]|None=None, secrets=()) -> tuple[dict, Log_Tail]:
        prefix=f"jobs/{job.job_id}/"
        limit=timeout+STEP_MARGIN_SECONDS+(FIRST_STEP_EXTRA_SECONDS if n==1 else 0)
        poll=settings.builder_poll_seconds
        check_every=STATE_CHECK_SECONDS if poll>0 else 0
        begin=_now()
        last_check=begin
        tail=Log_Tail(secrets)

        while True:
            # 결과를 먼저 읽는다 - 에이전트는 로그를 마지막으로 올린 뒤에 결과를 올리므로 그 뒤에 읽은 로그는 빠짐없다
            raw=Builder_Store.store_get(job, prefix+f"result-{n}.json")
            Remote_Builder.builder_drain_log(job, prefix+f"log-{n}.txt", tail, on_line)
            if raw is not None:
                break

            now=_now()
            if now-last_check>=check_every:
                last_check=now
                state=Remote_Builder.builder_instance_state(job)
                if state in DEAD_STATES:
                    # 결과를 올린 직후 꺼졌을 수 있다 - 결과와 로그를 한 번 더 읽고, 결과가 있으면 그것을 쓴다
                    raw=Builder_Store.store_get(job, prefix+f"result-{n}.json")
                    Remote_Builder.builder_drain_log(job, prefix+f"log-{n}.txt", tail, on_line)
                    if raw is not None:
                        break
                    if job.started_at and now-job.started_at>=settings.builder_max_minutes*60:
                        raise Builder_Unavailable(f"작업 시간 한도 ({settings.builder_max_minutes}분)를 넘어 빌드 인스턴스가 꺼졌어요 - 다시 시도해 주세요", tail.tail_text(TAIL_CHARS))
                    raise Builder_Unavailable(f"빌드 인스턴스가 중간에 멈췄어요 (상태 {state}) - 다시 시도해 주세요", tail.tail_text(TAIL_CHARS))
            if now-begin>=limit:
                Remote_Builder.builder_terminate(job)
                raise Builder_Unavailable(f"시간 초과 ({limit}초) :빌드 인스턴스가 응답하지 않아 껐어요", tail.tail_text(TAIL_CHARS))

            _sleep(poll)

        for line in tail.tail_finish():
            if on_line: on_line(line)
        if tail.offset>=LOG_MAX_BYTES:
            full=Builder_Store.store_get(job, prefix+f"log-{n}.txt")
            if full: tail.tail_restart(full)

        try:
            return Remote_Builder.services_builder_parse_result(raw, secrets), tail
        except ValueError as e:
            raise Builder_Unavailable(f"빌드 결과를 읽을 수 없어요 :{e}", tail.tail_text(TAIL_CHARS))


    # 단계 시간을 작업 상한(켠 때부터 builder_max_minutes)의 남은 시간에서 여유를 뺀 만큼으로 줄인다 - 그 시간이 너무 짧으면 인스턴스를 끄고 Builder_Unavailable
    @staticmethod
    def builder_clamp_timeout(job:Builder_Job, timeout:int) -> int:
        left=settings.builder_max_minutes*60-(_now()-job.started_at)
        allowed=int(left-STEP_MARGIN_SECONDS)
        if allowed<MIN_STEP_SECONDS:
            Remote_Builder.builder_terminate(job)
            raise Builder_Unavailable(f"작업 시간 한도 ({settings.builder_max_minutes}분)에 가까워 새 단계를 낼 수 없어 빌드 인스턴스를 껐어요 - 다시 시도해 주세요")

        return min(timeout, allowed)


    # 단계 하나 내고 결과를 기다린다 - 인스턴스를 (아직이면) 켜고, 서명 주소를 새로 받아 step-N 을 올린다
    @staticmethod
    def builder_run_step(job:Builder_Job, kind:str, fields:dict, timeout:int,
                         on_line:Callable[[str], None]|None=None, context:Path|None=None, secrets=()) -> tuple[dict, Log_Tail]:
        if job.stopped:
            raise Builder_Unavailable("빌드 인스턴스가 이미 꺼졌어요 - 다시 시도해 주세요")
        if job.launched:
            timeout=Remote_Builder.builder_clamp_timeout(job, timeout)

        n=job.step+1
        prefix=f"jobs/{job.job_id}/"
        Builder_Store.store_assume(job)
        if not job.launched:
            Remote_Builder.builder_ensure_started(job, on_line)
            timeout=Remote_Builder.builder_clamp_timeout(job, timeout)

        step={"kind":kind, **fields, "timeout":timeout}
        if context is not None:
            with open(context, "rb") as source:
                Builder_Store.store_put(job, prefix+f"ctx-{n}.tar.gz", source)
            step["context_url"]=Builder_Store.store_presign(job, prefix+f"ctx-{n}.tar.gz", "GET")
        step["log_url"]=Builder_Store.store_presign(job, prefix+f"log-{n}.txt", "PUT")
        step["result_url"]=Builder_Store.store_presign(job, prefix+f"result-{n}.json", "PUT")
        step["next_url"]=Builder_Store.store_presign(job, prefix+f"step-{n+1}.json", "GET")

        Builder_Store.store_put(job, prefix+f"step-{n}.json", json.dumps(step).encode("utf-8"))
        job.step=n

        try:
            result, tail=Remote_Builder.builder_wait_result(job, n, timeout, on_line, secrets)

            # 빌드·설정 읽기가 실패했는데 인스턴스가 이미 꺼지는 중이면 사용자 코드 탓이 아니다 - 꺼질 때 죽어 가는 docker 의 실패를 에이전트가 보고한 것 (2026-12-20 실제 시험: 빌드 중 강제 종료가 exit 1 로 왔다).
            # 올리기 단계는 에이전트가 끝나면 스스로 끄는 설계라 실패해도 꺼지는 중이 정상이다 - 제외
            if kind!="push" and not result["ok"] and Remote_Builder.builder_instance_state(job) in DEAD_STATES:
                raise Builder_Unavailable("빌드 인스턴스가 빌드 도중 꺼졌어요 - 다시 시도해 주세요", tail.tail_text(TAIL_CHARS))

            return result, tail
        finally:
            # 비밀번호가 든 단계 객체는 결과가 온 뒤(실패해도) 바로 지운다
            if secrets:
                try:
                    Builder_Store.store_delete(job, prefix+f"step-{n}.json")
                except Exception as e:
                    logger.warning("빌더 단계 객체 삭제 실패 (배포 %s): %s", job.d_id, mask_text(str(e)))


    # 원격 인스턴스에서 빌드 - 출력 전체를 돌려주고, 실패하면 로그 꼬리와 함께 Proc_Error
    @staticmethod
    def services_builder_build(d_id:int, app_path:Path, image_tag:str, support_level:str,
                               on_line:Callable[[str], None]|None=None, extra_instruction:str|None=None) -> str:
        job=Remote_Builder.builder_job(d_id)
        timeout=settings.build_timeout_official
        if support_level=="experimental":
            timeout=settings.build_timeout_experimental

        file_args=Build_Service.services_build_extra_dockerfile(app_path, extra_instruction)
        archive=Remote_Builder.services_builder_context(app_path)
        try:
            result, tail=Remote_Builder.builder_run_step(
                job, "build", {"tag":image_tag, "dockerfile":"Dockerfile.dw" if file_args else "Dockerfile"}, timeout, on_line, archive)
        finally:
            archive.unlink(missing_ok=True)

        output=tail.tail_output()
        if result["exit_code"]==124:
            raise Proc_Error(f"시간 초과 ({timeout}초) :docker build", tail.tail_text(TAIL_CHARS))
        if not result["ok"]:
            raise Proc_Error(f"명령 실패 (exit {result['exit_code']}) :docker build", tail.tail_text(TAIL_CHARS))

        return output


    # 원격에는 이어하기용 이미지가 남지 않는다 (인스턴스가 사라진다) - 푸시 실패 뒤 다시 배포는 빌드부터
    @staticmethod
    def services_builder_image_exists(d_id:int, image_tag:str) -> bool:
        return False


    # 원격 이미지의 USER·ENTRYPOINT·CMD - 가려진 값이 있으면 망가진 시작 명령을 쓰지 않고 멈춘다
    @staticmethod
    def services_builder_image_config(d_id:int, image_tag:str) -> dict:
        job=Remote_Builder.builder_job(d_id)
        result, tail=Remote_Builder.builder_run_step(job, "inspect", {"tag":image_tag}, INSPECT_TIMEOUT_SECONDS)
        if not result["ok"] or result["config"] is None:
            raise Proc_Error(f"이미지 설정을 읽지 못했어요 :{result['message']}", tail.tail_text(TAIL_CHARS))

        config={key:result["config"].get(key) for key in CONFIG_KEYS}
        for key, value in config.items():
            if not (value is None or isinstance(value, str) or (isinstance(value, list) and all(isinstance(item, str) for item in value))):
                raise ValueError(f"이미지 설정 {key} 의 모양이 올바르지 않아요 - 다시 시도해 주세요")
        text=json.dumps(config)
        if MASK in text or mask_text(text)!=text:
            raise ValueError("백엔드 이미지의 시작 명령을 읽을 수 없어요 - 명령에 비밀값을 직접 적지 말고 환경변수로 넣어 주세요")

        return config


    # 원격 이미지를 ECR 에 올리고 이미지 주소를 돌려준다 - 서버가 사용자 세션으로 저장소·로그인 정보를 만들고, 비밀번호는 빌드 뒤 올리기 단계 객체로만 보낸다. 주소는 서버가 정한다
    @staticmethod
    def services_builder_push(d_id:int, session:boto3.Session, image_tag:str, repository_name:str, version:str,
                              on_line:Callable[[str], None]|None=None) -> str:
        job=Remote_Builder.builder_job(d_id)
        if job.step==0:
            raise Proc_Error("올릴 이미지가 없어요 - 빌드부터 다시 해 주세요")

        repository_uri=Build_Service.services_build_ensure_repository(session, repository_name)
        username, password, registry=Build_Service.services_build_ecr_credentials(session)
        image_uri=f"{repository_uri}:{version}"
        result, tail=Remote_Builder.builder_run_step(
            job, "push", {"tag":image_tag, "image_uri":image_uri, "registry":registry, "username":username, "password":password},
            PUSH_TIMEOUT_SECONDS, on_line, secrets=[password])

        if result["exit_code"]==124:
            raise Proc_Error(f"시간 초과 ({PUSH_TIMEOUT_SECONDS}초) :ECR 푸시", tail.tail_text(TAIL_CHARS))
        if not result["ok"]:
            raise Proc_Error(f"ECR 푸시 실패 (exit {result['exit_code']}) :{result['message']}", tail.tail_text(TAIL_CHARS))

        return image_uri


    # 원격 인스턴스의 이미지는 인스턴스와 함께 사라진다 - 지울 것이 없다
    @staticmethod
    def services_builder_remove_local(d_id:int, image_tags:list[str]) -> None:
        return None
