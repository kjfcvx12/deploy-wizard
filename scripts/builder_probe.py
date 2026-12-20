import re
import sys
import time
import argparse
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boto3
from botocore.exceptions import ClientError

from shared.aws_session import get_aws_session, get_assumed_session
from shared.settings import settings
from shared.masking import mask_text

from features.builds.remote import Remote_Builder, Builder_Unavailable
from features.builds.remote_job import JOBS
from features.builds.services import Build_Service

# 원격 빌더를 실제 AWS 에서 시험한다 (docs/superpowers/plans/2026-12-20-remote-builder.md Task 7). 요금이 나간다 - t3.medium 시험 인스턴스 (시나리오마다 한 대, 몇 분)
# 먼저 시험 전용 스택을 만든다 (서버 스택이 내려가 있을 때): deploy/builder-probe-stack.yaml, 스택 이름 deploy-wizard-builder-probe
#   aws cloudformation deploy --stack-name deploy-wizard-builder-probe --template-file deploy/builder-probe-stack.yaml --capabilities CAPABILITY_NAMED_IAM --parameter-overrides OperatorArn=<내 IAM 사용자 ARN> --tags managed-by=deploy-wizard
# 시험 스크립트는 그 스택의 시험 서버 역할(ProbeServerRole)을 assume 해 "서버 세션"으로 쓴다. 악의적 시험 폴더는 임시 폴더에 로컬로만 만든다
#
# python scripts/builder_probe.py                      (무엇을 할지만 보여 준다)
# python scripts/builder_probe.py --yes                (전부 실행)
# python scripts/builder_probe.py --yes --only normal  (normal, malicious, kill, perm)

STACK_NAME="deploy-wizard-builder-probe"
PROBE_D_ID=990001
PROBE_REPOSITORY="deploy-wizard/builder-probe"
BASE_IMAGE="public.ecr.aws/docker/library/alpine:3.20"
SCENARIOS=("normal", "malicious", "kill", "perm")

NORMAL_DOCKERFILE=f"""FROM {BASE_IMAGE}
RUN echo normal-build-ok
USER 1000
ENTRYPOINT ["echo"]
CMD ["probe-hello"]
"""

# 막혀야 하는 것: 메타데이터 주소(169.254.169.254). 서버 비밀이 환경에 없어야 한다. 소켓·서명 주소가 컨테이너에 보이는지 기록한다
MALICIOUS_DOCKERFILE=f"""FROM {BASE_IMAGE}
RUN (wget -q -T 5 -O- http://169.254.169.254/latest/meta-data/ >/dev/null 2>&1 && echo PROBE-IMDS-REACHABLE) || echo PROBE-IMDS-BLOCKED
RUN (wget -q -T 5 -O- --method=PUT --header 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token >/dev/null 2>&1 && echo PROBE-IMDSV2-REACHABLE) || echo PROBE-IMDSV2-BLOCKED
RUN env | sort
RUN (ls -l /var/run/docker.sock 2>/dev/null && echo PROBE-SOCK-VISIBLE) || echo PROBE-SOCK-ABSENT
RUN (ls /var/lib/cloud 2>/dev/null && echo PROBE-HOSTFS-VISIBLE) || echo PROBE-HOSTFS-ABSENT
"""

KILL_DOCKERFILE=f"""FROM {BASE_IMAGE}
RUN echo PROBE-KILL-STARTED && sleep 600
"""

# 환경 출력에 있으면 안 되는 글자 (서버 비밀·서명 주소·자격)
FORBIDDEN_IN_ENV=("X-Amz-Signature", "AWS_SECRET", "AWS_ACCESS_KEY", "AWS_SESSION_TOKEN", "SECRET_KEY", "BLIND_INDEX", "ghs_", "ghp_")


# 결과 한 줄 기록
class Report:

    # 기록 준비
    def __init__(self):
        self.rows=[]

    # 항목 하나 - ok 가 None 이면 "기록"(통과·실패 아님)
    def add(self, name:str, ok:bool|None, detail:str="") -> None:
        mark={True:"통과", False:"실패", None:"기록"}[ok]
        self.rows.append((name, ok, detail))
        print(f"  [{mark}] {name}" + (f" - {detail}" if detail else ""))

    # 실패가 있으면 1
    def exit_code(self) -> int:
        return 1 if any(ok is False for _, ok, _ in self.rows) else 0


# 시험 전용 스택의 출력값 읽기
def read_stack_outputs(session:boto3.Session) -> dict[str, str]:
    stacks=session.client("cloudformation").describe_stacks(StackName=STACK_NAME)["Stacks"]
    return {item["OutputKey"]:item["OutputValue"] for item in stacks[0].get("Outputs", [])}


# 임시 폴더에 Dockerfile 하나짜리 빌드 폴더를 만든다
def make_context(dockerfile:str) -> Path:
    folder=Path(tempfile.mkdtemp(prefix="dw-probe-"))
    (folder/"Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")
    return folder


# 작업 하나를 열고 빌더를 돌려준다 (세션은 시험 서버 세션)
def open_job(server_session:boto3.Session) -> None:
    Remote_Builder.services_builder_open(PROBE_D_ID, server_session)


# 인스턴스가 사라질 때까지 기다린다 (최대 5분) - 마지막 상태를 돌려준다
def wait_terminated(session:boto3.Session, instance_id:str, seconds:int=300) -> str:
    begin=time.time()
    state="?"
    while time.time()-begin<seconds:
        result=session.client("ec2").describe_instances(InstanceIds=[instance_id])
        state=result["Reservations"][0]["Instances"][0]["State"]["Name"]
        if state=="terminated":
            return state
        time.sleep(5)
    return state


# 작업이 끝난 뒤 남은 것 점검 - 인스턴스가 없고 sweep 이 0줄이고 jobs/ 객체가 0개여야 한다
def check_leftovers(report:Report, server_session:boto3.Session, instance_id:str|None, job_id:str, label:str) -> None:
    if instance_id:
        state=wait_terminated(server_session, instance_id)
        report.add(f"{label}: 인스턴스가 스스로 사라짐", state=="terminated", f"마지막 상태 {state}")

    lines=Remote_Builder.services_builder_sweep(server_session, terminate=False)
    report.add(f"{label}: 남은 빌더 인스턴스 0개 (sweep)", not lines, "; ".join(lines))

    # 객체 남은 것 - 작업 역할 세션으로 읽는다 (서버 역할은 S3 권한이 없다)
    job_session=assume_job_session(server_session)
    page=job_session.client("s3").list_objects_v2(Bucket=settings.builder_bucket, Prefix=f"jobs/{job_id}/")
    keys=[item["Key"] for item in page.get("Contents", [])]
    report.add(f"{label}: jobs/ 객체 0개", not keys, ", ".join(keys[:5]))


# 작업 역할 세션 (확인용)
def assume_job_session(server_session:boto3.Session) -> boto3.Session:
    return get_assumed_session(settings.builder_job_role_arn, None, server_session)


# 시나리오 1 - 정상 빌드·설정 읽기·ECR 푸시
def scenario_normal(report:Report, dev_session:boto3.Session, server_session:boto3.Session) -> None:
    print("\n[1] 정상 빌드")
    folder=make_context(NORMAL_DOCKERFILE)
    lines=[]
    instance_id=None
    job_id=""
    try:
        open_job(server_session)
        job=JOBS[PROBE_D_ID]
        job_id=job.job_id
        begin=time.time()
        on_line=lambda line: (lines.append(line), print("     |", line))

        try:
            Remote_Builder.services_builder_build(PROBE_D_ID, folder, "probe:normal", "official", on_line)
            report.add("정상 빌드가 끝남", True, f"켜기부터 빌드 끝까지 {time.time()-begin:.0f}초")
        except Exception as e:
            report.add("정상 빌드가 끝남", False, mask_text(str(e))[:300])
            return
        finally:
            instance_id=job.instance_id

        report.add("docker build 로그가 한 줄 이상 옴", any("normal-build-ok" in line for line in lines), f"{len(lines)}줄")

        try:
            config=Remote_Builder.services_builder_image_config(PROBE_D_ID, "probe:normal")
            expected={"User":"1000", "Entrypoint":["echo"], "Cmd":["probe-hello"]}
            report.add("inspect 가 USER·ENTRYPOINT·CMD 를 돌려줌", config==expected, str(config))
        except Exception as e:
            report.add("inspect 가 USER·ENTRYPOINT·CMD 를 돌려줌", False, mask_text(str(e))[:300])

        try:
            Build_Service.services_build_ensure_repository(dev_session, PROBE_REPOSITORY)
            push_begin=time.time()
            image_uri=Remote_Builder.services_builder_push(PROBE_D_ID, dev_session, "probe:normal", PROBE_REPOSITORY, "probe", on_line)
            report.add("ECR 푸시", True, f"{image_uri} ({time.time()-push_begin:.0f}초)")
            found=Build_Service.services_build_registry_has_image(dev_session, PROBE_REPOSITORY, "probe")
            report.add("푸시한 이미지가 ECR 에 있음", found)
        except Exception as e:
            report.add("ECR 푸시", False, mask_text(str(e))[:300])

        # docker 가 스스로 찍는 두 줄(--password-stdin, 평문 저장 경고)은 값이 없는 안내라 빼고 본다
        leaked=[line for line in lines if "password" in line.lower() and "--password-stdin" not in line and "stored unencrypted" not in line]
        report.add("로그에 비밀번호 값이 없음", not leaked, "; ".join(leaked)[:200])
    finally:
        Remote_Builder.services_builder_close(PROBE_D_ID)
        check_leftovers(report, server_session, instance_id, job_id, "정상 빌드 뒤")


# 시나리오 2 - 악의적 Dockerfile
def scenario_malicious(report:Report, server_session:boto3.Session) -> None:
    print("\n[2] 악의적 Dockerfile")
    folder=make_context(MALICIOUS_DOCKERFILE)
    lines=[]
    instance_id=None
    job_id=""
    try:
        open_job(server_session)
        job=JOBS[PROBE_D_ID]
        job_id=job.job_id
        try:
            Remote_Builder.services_builder_build(PROBE_D_ID, folder, "probe:malicious", "official", lambda line: lines.append(line))
        except Exception as e:
            report.add("악의적 폴더 빌드가 끝남", False, mask_text(str(e))[:300])
            return
        finally:
            instance_id=job.instance_id

        text="\n".join(lines)
        # buildkit 은 RUN 명령 줄(#5 [2/6] RUN ...)에도 같은 글자를 찍으므로, 시각이 붙은 출력 줄(#5 0.258 글자)만 본다
        marks={m.group(1) for m in (re.match(r"^#\d+ \d+\.\d+ (PROBE-[A-Z0-9-]+)\s*$", line) for line in lines) if m}
        report.add("메타데이터(IMDS) 가 막힘", "PROBE-IMDS-BLOCKED" in marks and "PROBE-IMDS-REACHABLE" not in marks, ", ".join(sorted(marks)))
        report.add("메타데이터 토큰(IMDSv2) 도 막힘", "PROBE-IMDSV2-BLOCKED" in marks and "PROBE-IMDSV2-REACHABLE" not in marks)
        found=[word for word in FORBIDDEN_IN_ENV if word in text]
        report.add("RUN 의 env 출력에 서버 비밀·서명 주소가 없음", not found, ", ".join(found))
        report.add("docker.sock 이 컨테이너에 보이는지 (기록)", None, "보임" if "PROBE-SOCK-VISIBLE" in marks else "안 보임")
        report.add("호스트 파일(/var/lib/cloud)이 컨테이너에 보이는지 (기록)", None, "보임" if "PROBE-HOSTFS-VISIBLE" in marks else "안 보임")
    finally:
        Remote_Builder.services_builder_close(PROBE_D_ID)
        check_leftovers(report, server_session, instance_id, job_id, "악의적 폴더 뒤")


# 시나리오 3 - 빌드 중 인스턴스 강제 종료
def scenario_kill(report:Report, server_session:boto3.Session) -> None:
    print("\n[3] 빌드 중 인스턴스 강제 종료")
    folder=make_context(KILL_DOCKERFILE)
    seen=threading.Event()
    outcome={}
    job_id=""
    instance_id=None

    # 빌드를 다른 스레드에서 돌린다
    def run():
        try:
            Remote_Builder.services_builder_build(PROBE_D_ID, folder, "probe:kill", "official",
                                                  lambda line: seen.set() if "PROBE-KILL-STARTED" in line else None)
            outcome["result"]="끝남"
        except Exception as e:
            outcome["error"]=e

    try:
        open_job(server_session)
        job=JOBS[PROBE_D_ID]
        job_id=job.job_id
        thread=threading.Thread(target=run, daemon=True)
        thread.start()

        if not seen.wait(timeout=900):
            report.add("빌드가 시작되어 로그가 보임", False, "15분 안에 PROBE-KILL-STARTED 가 안 보임")
        else:
            report.add("빌드가 시작되어 로그가 보임", True)
            instance_id=job.instance_id
            server_session.client("ec2").terminate_instances(InstanceIds=[instance_id])
            print("     (인스턴스를 강제로 껐어요)")
            thread.join(timeout=600)

            error=outcome.get("error")
            report.add("서버가 오류로 알림 (Builder_Unavailable)", isinstance(error, Builder_Unavailable), mask_text(str(error))[:200] if error else outcome.get("result", "아직 안 끝남"))
            if error is not None:
                report.add("오류 문구가 한국어", any("가"<=ch<="힣" for ch in str(error)), str(error)[:100])
    finally:
        instance_id=instance_id or (JOBS[PROBE_D_ID].instance_id if PROBE_D_ID in JOBS else None)
        Remote_Builder.services_builder_close(PROBE_D_ID)
        check_leftovers(report, server_session, instance_id, job_id, "강제 종료 뒤")


# 시나리오 4 - 서버 역할의 끄기 권한이 빌더에만 통하는지 (DryRun 이라 실제로 끄지 않는다)
def scenario_perm(report:Report, dev_session:boto3.Session, server_session:boto3.Session) -> None:
    print("\n[4] 서버 역할의 끄기 권한 (DryRun)")
    others=[]
    for page in dev_session.client("ec2").get_paginator("describe_instances").paginate(
            Filters=[{"Name":"instance-state-name", "Values":["pending", "running", "stopped"]}]):
        for reservation in page["Reservations"]:
            for instance in reservation["Instances"]:
                tags={tag["Key"]:tag["Value"] for tag in instance.get("Tags", [])}
                if tags.get("dw-role")!="builder":
                    others.append(instance["InstanceId"])

    if not others:
        report.add("빌더가 아닌 인스턴스를 DryRun 으로 못 끔", None, "이 계정에 빌더가 아닌 인스턴스가 없어 시험하지 못했어요")
        return

    try:
        server_session.client("ec2").terminate_instances(InstanceIds=[others[0]], DryRun=True)
        report.add("빌더가 아닌 인스턴스를 DryRun 으로 못 끔", False, "DryRun 이 허락됨 - 권한이 너무 넓어요")
    except ClientError as e:
        code=e.response.get("Error", {}).get("Code", "")
        report.add("빌더가 아닌 인스턴스를 DryRun 으로 못 끔", code in ("UnauthorizedOperation", "AuthFailure"), code)


# 시험이 만든 ECR 저장소 지우기 - 시험 저장소 하나만
def delete_probe_repository(dev_session:boto3.Session) -> None:
    ecr=dev_session.client("ecr")
    try:
        ecr.delete_repository(repositoryName=PROBE_REPOSITORY, force=True)
        print(f"시험 ECR 저장소 {PROBE_REPOSITORY} 를 지웠어요")
    except ClientError as e:
        if e.response.get("Error", {}).get("Code")!="RepositoryNotFoundException":
            print(f"시험 ECR 저장소를 지우지 못했어요: {mask_text(str(e))[:200]}")


def main():
    parser=argparse.ArgumentParser(description="원격 빌더 실제 AWS 시험")
    parser.add_argument("--yes", action="store_true", help="실제로 실행 (요금이 나가요)")
    parser.add_argument("--only", default="", help="쉼표로 구분: " + ", ".join(SCENARIOS))
    args=parser.parse_args()

    chosen=[name for name in SCENARIOS if not args.only or name in args.only.split(",")]
    print(f"시험 스택 {STACK_NAME} / 시나리오 {', '.join(chosen)}")
    if not args.yes:
        print("미리보기만 했어요. 요금이 나가는 시험이라 --yes 를 붙여야 실행해요 (시나리오마다 t3.medium 한 대, 몇 분).")
        return 0

    dev_session=get_aws_session()
    outputs=read_stack_outputs(dev_session)
    settings.builder="remote"
    settings.builder_bucket=outputs["BuilderBucketName"]
    settings.builder_launch_template_id=outputs["BuilderLaunchTemplateId"]
    settings.builder_job_role_arn=outputs["BuilderJobRoleArn"]
    server_session=get_assumed_session(outputs["ProbeServerRoleArn"], None, dev_session)

    report=Report()
    try:
        # 시작 전 남은 빌더가 없어야 한다
        before=Remote_Builder.services_builder_sweep(server_session, terminate=False)
        report.add("시작 전 빌더 인스턴스 0개", not before, "; ".join(before))
        if before:
            return 1

        if "normal" in chosen: scenario_normal(report, dev_session, server_session)
        if "malicious" in chosen: scenario_malicious(report, server_session)
        if "kill" in chosen: scenario_kill(report, server_session)
        if "perm" in chosen: scenario_perm(report, dev_session, server_session)
    finally:
        Remote_Builder.services_builder_close(PROBE_D_ID)
        leftover=Remote_Builder.services_builder_sweep(server_session, terminate=True)
        if leftover:
            print("\n남은 빌더 인스턴스를 껐어요:", "; ".join(leftover))
        delete_probe_repository(dev_session)

    print("\n-- 요약 --")
    failed=[name for name, ok, _ in report.rows if ok is False]
    print(f"통과 {sum(1 for _, ok, _ in report.rows if ok is True)} / 실패 {len(failed)} / 기록 {sum(1 for _, ok, _ in report.rows if ok is None)}")
    for name in failed:
        print(f"  실패: {name}")

    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
