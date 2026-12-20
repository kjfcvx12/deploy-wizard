import io
import json
import os
import shlex
import tarfile
import threading
import time
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from builder_fakes import Fake_Aws, Fake_Clock, Fake_Ec2, fake_run
from features.accounts import services as accounts_module
from features.builds import remote, remote_job
from features.builds.remote import Builder_Unavailable, Remote_Builder
from features.builds.services import Build_Service
from features.builds.remote_job import Builder_Job, Builder_Store, JOBS, Log_Tail
from shared.proc import Proc_Error
from shared.settings import settings

CONFIG_LINE='{"User":"1000","Entrypoint":null,"Cmd":["node","server.js"]}'
LOG_MAX=2*1024*1024
D_ID=7


# 가짜 AWS 와 설정 - 시계는 진짜(짧은 sleep), 스레드로 도는 진짜 에이전트가 가짜 docker 를 부른다
@pytest.fixture
def aws(monkeypatch, tmp_path):
    fake=Fake_Aws(tmp_path/"agent")
    for name, value in (("builder", "remote"), ("builder_bucket", "bkt"), ("builder_launch_template_id", "lt-0123456789"),
                        ("builder_job_role_arn", "arn:aws:iam::111111111111:role/DeployWizardBuilderJob"),
                        ("builder_poll_seconds", 0.0)):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(accounts_module, "get_assumed_session", fake.assume)
    monkeypatch.setattr(remote, "_now", time.time)
    monkeypatch.setattr(remote, "_sleep", lambda seconds: time.sleep(0.001))
    JOBS.clear()
    yield fake
    fake.shutdown()
    JOBS.clear()


# 가짜 시계로 갈아끼운다 - sleep 은 최소 5초씩 흐르고, 너무 오래 돌면 무한 대기로 보고 멈춘다. real_pause 가 있으면 진짜로도 그만큼 쉬어 에이전트 스레드가 따라오게 한다
def use_fake_clock(monkeypatch, real_pause=0.0):
    clock=Fake_Clock()
    loops=[0]

    # 시간을 앞으로
    def sleep(seconds):
        loops[0]+=1
        assert loops[0]<5000, "무한 대기"
        clock.sleep(max(seconds, 5))
        if real_pause: time.sleep(real_pause)

    monkeypatch.setattr(remote, "_now", clock.now)
    monkeypatch.setattr(remote, "_sleep", sleep)
    return clock


# 빌드 폴더 하나
def make_app(tmp_path):
    app=tmp_path/"app"
    app.mkdir(exist_ok=True)
    (app/"Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (app/"main.py").write_text("print(1)\n", encoding="utf-8")
    return app


# 올라간 단계 객체 (JSON)
def step_of(aws, n):
    job=JOBS[D_ID]
    return json.loads(aws.http.objects[f"jobs/{job.job_id}/step-{n}.json"])


# --- 켜기 ---

# open 은 등록만 하고 첫 build 가 인스턴스를 정확히 한 번 켠다
def test_remote_build_launches_lazily(aws, tmp_path):
    aws.run.add(("docker", "build"), ["built"], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    assert len(aws.run_calls)==0

    app=make_app(tmp_path)
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    assert len(aws.run_calls)==1

    job=JOBS[D_ID]
    call=aws.run_calls[0]
    assert call["LaunchTemplate"]=={"LaunchTemplateId":"lt-0123456789", "Version":"$Latest"}
    assert call["MinCount"]==1 and call["MaxCount"]==1
    assert call["ClientToken"]==job.job_id
    tags={t["Key"]:t["Value"] for spec in call["TagSpecifications"] for t in spec["Tags"]}
    assert tags=={"managed-by":"deploy-wizard", "dw-role":"builder", "dw-deploy":"7"}
    assert call["TagSpecifications"][0]["ResourceType"]=="instance"

    userdata=call["UserData"]
    assert "password" not in userdata.lower() and "ecr" not in userdata.lower()
    assert "169.254.169.254" in userdata and "DOCKER-USER" in userdata and "shutdown -h now" in userdata
    assert f"sleep {settings.builder_max_minutes}m" in userdata and settings.builder_max_minutes==90
    assert "mem://" in userdata

    # 에이전트 소스가 줄바꿈 LF 로 올라가 있다
    uploaded=aws.http.objects[f"jobs/{job.job_id}/agent.py"]
    assert b"\r\n" not in uploaded
    assert uploaded==(Path(remote.__file__).parent/"agent"/"agent.py").read_bytes().replace(b"\r\n", b"\n")

    # 두 번째 build 는 새로 켜지 않는다
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:def", "official")
    assert len(aws.run_calls)==1

    # EC2 는 서버 세션, S3 는 작업 역할 세션
    assert set(aws.ec2_by)=={"server"} and set(aws.s3_by)=={"job"}
    assert len(aws.assume_calls)==2
    assert all(c["RoleArn"]==settings.builder_job_role_arn and c["ExternalId"] is None and c["base"] is aws.server for c in aws.assume_calls)
    assert all(expires==3600 for _, _, expires in aws.presigns)


# --- 빌드 ---

# 가짜 docker 출력이 줄마다 한 번씩 순서대로 on_line 에 간다
def test_remote_build_streams_log_and_returns(aws, tmp_path):
    aws.run.add(("docker", "build"), ["layer one", "layer two"], 0)
    got=[]
    Remote_Builder.services_builder_open(D_ID, aws.server)
    output=Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official", got.append)

    shown=[line for line in got if line in ("layer one", "layer two")]
    assert shown==["layer one", "layer two"]
    assert got.count("layer one")==1 and got.count("layer two")==1
    assert "layer one" in output and "layer two" in output
    assert aws.run.calls[0]["args"][:6]==["docker", "build", "--platform", "linux/amd64", "--progress", "plain"]
    assert step_of(aws, 1)["kind"]=="build" and step_of(aws, 1)["tag"]=="dw-7:abc"
    assert step_of(aws, 1)["timeout"]==settings.build_timeout_official


# 실패는 Proc_Error (꼬리는 마스킹), 같은 인스턴스에서 다음 빌드는 step-2 로 성공
def test_remote_build_failure_raises_proc_error(aws, tmp_path):
    token="ghp_"+"a"*30
    aws.run.add(("docker", "build"), ["step ok", f"error: bad token {token}"], 1)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    app=make_app(tmp_path)

    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    assert "exit 1" in str(error.value)
    assert "error: bad token" in error.value.output
    assert token not in error.value.output and token not in str(error.value)

    aws.run.rules.clear()
    aws.run.add(("docker", "build"), ["fixed"], 0)
    output=Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    assert "fixed" in output and "error: bad token" not in output
    assert len(aws.run_calls)==1
    assert step_of(aws, 2)["kind"]=="build"


# 시간 초과 종료 코드(124)는 시간 초과 메시지
def test_remote_build_timeout_exit_code(aws, tmp_path):
    aws.run.add(("docker", "build"), ["slow"], 124)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "experimental")
    assert "시간 초과" in str(error.value) and str(settings.build_timeout_experimental) in str(error.value)


# 덧붙일 줄이 있으면 Dockerfile.dw 가 tar 에 들어가고 단계의 dockerfile 이 그것
def test_remote_extra_instruction(aws, tmp_path):
    aws.run.add(("docker", "build"), ["built"], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    app=make_app(tmp_path)
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official", extra_instruction="ENV A=1")

    assert (app/"Dockerfile.dw").read_text(encoding="utf-8")=="FROM scratch\nENV A=1\n"
    step=step_of(aws, 1)
    assert step["dockerfile"]=="Dockerfile.dw"
    archive=aws.http.objects[f"jobs/{JOBS[D_ID].job_id}/ctx-1.tar.gz"]
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        assert "Dockerfile.dw" in tar.getnames() and "Dockerfile" in tar.getnames()
    assert aws.run.calls[0]["args"][6:8]==["-f", "Dockerfile.dw"]


# inspect 결과의 User·Entrypoint·Cmd 가 dict 로 온다
def test_remote_image_config(aws):
    aws.run.add(("docker", "image", "inspect"), [CONFIG_LINE], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    config=Remote_Builder.services_builder_image_config(D_ID, "dw-7:abc")
    assert config=={"User":"1000", "Entrypoint":None, "Cmd":["node", "server.js"]}
    assert len(aws.run_calls)==1
    assert step_of(aws, 1)["kind"]=="inspect"


# 이미지 설정에 가려진 값이 있으면 망가진 시작 명령을 쓰지 않고 멈춘다
def test_remote_image_config_refuses_secrets(aws):
    line='{"User":"","Entrypoint":null,"Cmd":["sh","-c","API_TOKEN=abc123 run"]}'
    aws.run.add(("docker", "image", "inspect"), [line], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(ValueError) as error:
        Remote_Builder.services_builder_image_config(D_ID, "dw-7:abc")
    assert "환경변수" in str(error.value)


# 이어하기용 image_exists 는 늘 False, remove_local 은 아무 일 없다 (open 없이도)
def test_remote_image_exists_false_remove_local_noop(aws):
    assert Remote_Builder.services_builder_image_exists(D_ID, "dw-7:abc") is False
    assert Remote_Builder.services_builder_remove_local(D_ID, ["dw-7:abc"]) is None
    assert aws.run_calls==[]


# open 없이 빌드하면 한국어 오류, open 에 세션이 없어도 마찬가지
def test_remote_requires_open_and_session(aws, tmp_path):
    with pytest.raises(ValueError) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "준비" in str(error.value)
    with pytest.raises(ValueError):
        Remote_Builder.services_builder_open(D_ID, None)


# --- 로그 ---

# 서버가 읽는 로그는 줄 길이·전체 크기가 제한되고 마스킹된다
def test_remote_log_hardening_unit():
    tail=Log_Tail()
    token="ghp_"+"b"*30
    lines=tail.tail_feed(("x"*3000).encode())
    assert lines==[]
    lines=tail.tail_feed(f"\nok {token}\n".encode())
    assert [len(x) for x in lines]==[2000, len(f"ok ****")]
    assert token not in "\n".join(lines)

    # 개행 없이 끝나는 마지막 줄도 나온다
    tail.tail_feed(b"last")
    assert tail.tail_finish()==["last"]

    # 개행 없는 거대한 줄은 메모리에 쌓지 않고 한 줄로 자르고 개행까지 버린다
    big=Log_Tail()
    first=big.tail_feed(b"y"*(remote_job.PENDING_MAX_BYTES+10))
    assert len(first)==1 and len(first[0])==2000
    assert big.tail_feed(b"z"*100)==[] and big.pending==b""
    assert big.tail_feed(b"zz\nnext\n")==["next"]

    # 3 MB 를 먹여도 2 MB 까지만 보관
    many=Log_Tail()
    chunk=("a"*999+"\n").encode()*1000
    for _ in range(3): many.tail_feed(chunk)
    assert many.size<=LOG_MAX and many.size>LOG_MAX-2000
    assert len(many.tail_text(20000))==20000


# 끝까지 흘려도 서버가 받는 줄은 2000자 이하·마스킹, 3 MB 로그는 2 MB 까지만 보관
def test_remote_log_hardening_end_to_end(aws, tmp_path):
    token="ghp_"+"c"*30
    big=[("%05d "%i)+"q"*994 for i in range(3000)]
    aws.run.add(("docker", "build"), [*big, "z"*3000, f"token {token}"], 0)
    got=[]
    Remote_Builder.services_builder_open(D_ID, aws.server)
    output=Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official", got.append)

    assert all(len(line)<=2000 for line in got)
    assert not any(token in line for line in got) and token not in output
    assert len(output.encode("utf-8"))<=LOG_MAX
    assert output.splitlines()[-2:]==["z"*2000, "token ****"] and "02999 " in output


# --- 정리 ---

# close 는 여러 번·open 없이·켜기 전에 불러도 안전하고, 켠 뒤에는 그 인스턴스만 끈다
def test_remote_close_is_idempotent(aws, tmp_path):
    assert Remote_Builder.services_builder_close(D_ID) is None

    Remote_Builder.services_builder_open(D_ID, aws.server)
    assert Remote_Builder.services_builder_close(D_ID) is None
    assert Remote_Builder.services_builder_close(D_ID) is None
    assert aws.terminate_calls==[] and D_ID not in JOBS

    aws.run.add(("docker", "build"), ["built"], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    job=JOBS[D_ID]
    assert any(key.startswith(f"jobs/{job.job_id}/") for key in aws.http.objects)

    Remote_Builder.services_builder_close(D_ID)
    assert aws.terminate_calls==[[job.instance_id]]
    assert not any(key.startswith(f"jobs/{job.job_id}/") for key in aws.http.objects)
    assert D_ID not in JOBS

    Remote_Builder.services_builder_close(D_ID)
    assert len(aws.terminate_calls)==1


# 정리 중 오류는 삼킨다 (S3·EC2 가 터져도 close 는 던지지 않는다)
def test_remote_close_swallows_errors(aws, tmp_path, monkeypatch):
    aws.run.add(("docker", "build"), ["built"], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")

    def boom(*args, **kwargs):
        raise RuntimeError("서비스 오류")

    monkeypatch.setattr(Builder_Store, "store_clear", staticmethod(boom))
    monkeypatch.setattr(accounts_module, "get_assumed_session", boom)
    assert Remote_Builder.services_builder_close(D_ID) is None
    assert D_ID not in JOBS


# 인스턴스가 결과 없이 사라지면 기다리지 않고 한국어 오류
def test_remote_instance_dies(aws, tmp_path, monkeypatch):
    aws.die_on_launch=True
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "빌드 인스턴스" in str(error.value)
    state_calls=[c for c in aws.describe_calls if c["InstanceIds"] is not None]
    assert len(state_calls)>=1
    assert state_calls[0]["InstanceIds"]==[JOBS[D_ID].instance_id]

    # 남은 것이 있으면 close 가 끈다
    Remote_Builder.services_builder_close(D_ID)
    assert len(aws.terminate_calls)==1


# 단계 제한시간 + 여유 + (첫 단계는 시작 여유) 가 지나면 인스턴스를 끄고 시간 초과
def test_remote_step_timeout(aws, tmp_path, monkeypatch):
    aws.start_agent=False
    monkeypatch.setattr(settings, "build_timeout_official", 100)
    clock=use_fake_clock(monkeypatch)
    # 켜진 인스턴스를 상태 조회에서 계속 running 으로 둔다 (가짜 기본값)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    started=clock.now()
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "시간 초과" in str(error.value)
    assert 100+120+600<=clock.now()-started<100+120+600+10
    assert aws.terminate_calls==[[JOBS[D_ID].instance_id]]

    # 이미 끈 작업에는 새 단계를 내지 않는다
    with pytest.raises(Proc_Error):
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert len(aws.run_calls)==1


# 끄기가 실패하면 stopped 로 적지 않고, close 가 다시 시도한다. 성공한 끄기는 되풀이하지 않는다
def test_remote_close_retries_failed_terminate(aws, tmp_path, monkeypatch):
    aws.start_agent=False
    monkeypatch.setattr(settings, "build_timeout_official", 100)
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)

    real=Fake_Ec2.terminate_instances
    attempts=[]

    # 첫 시도만 일시 오류
    def flaky(self, InstanceIds):
        attempts.append(list(InstanceIds))
        if len(attempts)==1:
            raise ClientError({"Error":{"Code":"RequestLimitExceeded", "Message":"slow down"}}, "TerminateInstances")
        return real(self, InstanceIds)

    monkeypatch.setattr(Fake_Ec2, "terminate_instances", flaky)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "시간 초과" in str(error.value)
    job=JOBS[D_ID]
    assert job.stopped is False and len(attempts)==1

    Remote_Builder.services_builder_close(D_ID)
    assert len(attempts)==2 and aws.terminate_calls==[[job.instance_id]]
    assert job.stopped is True

    Remote_Builder.services_builder_close(D_ID)
    assert len(attempts)==2


# 인스턴스가 이미 없다는 오류(NotFound)는 끈 것으로 적는다
def test_remote_terminate_not_found_counts_as_stopped(aws, monkeypatch):
    Remote_Builder.services_builder_open(D_ID, aws.server)
    job=JOBS[D_ID]
    job.launched=True
    job.instance_id="i-0000000000000dead"

    # 없는 인스턴스
    def gone(self, InstanceIds):
        raise ClientError({"Error":{"Code":"InvalidInstanceID.NotFound", "Message":"gone"}}, "TerminateInstances")

    monkeypatch.setattr(Fake_Ec2, "terminate_instances", gone)
    Remote_Builder.builder_terminate(job)
    assert job.stopped is True


# 결과를 올리자마자 인스턴스가 꺼진 같은 확인 시점이면 결과를 쓴다 (멈췄다는 오류가 아니다)
def test_remote_result_wins_over_dead_state(aws, tmp_path, monkeypatch):
    aws.start_agent=False
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    job=JOBS[D_ID]
    key=f"jobs/{job.job_id}/result-1.json"
    reads=[]
    real_get=Builder_Store.store_get

    # 첫 결과 읽기는 아직 없음, 상태 확인 때 결과가 올라와 있고 인스턴스는 꺼진 상태
    def get(job_, key_, offset=0):
        if key_==key:
            reads.append(1)
            if len(reads)==2:
                aws.http.objects[key]=json.dumps({"ok":True, "exit_code":0, "message":"빌드 완료", "config":None}).encode()
        return real_get(job_, key_, offset)

    monkeypatch.setattr(Builder_Store, "store_get", staticmethod(get))
    real_run=Fake_Ec2.run_instances

    # 켜지면 곧바로 꺼진 상태로
    def run(self, **kwargs):
        result=real_run(self, **kwargs)
        aws.states[result["Instances"][0]["InstanceId"]]="terminated"
        return result

    monkeypatch.setattr(Fake_Ec2, "run_instances", run)
    output=Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert len(reads)==2
    assert isinstance(output, str)
    assert aws.describe_calls


# --- 빌드 폴더 ---

# 상한을 넘으면 크기를 알려 주고, 심볼릭 링크와 .git 은 tar 에 넣지 않는다
def test_remote_context_limits(aws, tmp_path, monkeypatch):
    app=make_app(tmp_path)
    (app/".git").mkdir()
    (app/".git"/"config").write_text("secret", encoding="utf-8")
    (app/"sub").mkdir()
    (app/"sub"/"a.txt").write_text("a", encoding="utf-8")
    target=tmp_path/"outside.txt"
    target.write_text("outside", encoding="utf-8")
    link=app/"link.txt"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        link.write_text("not a link here", encoding="utf-8")
        real=os.path.islink
        monkeypatch.setattr(os.path, "islink", lambda p: Path(p).name=="link.txt" or real(p))

    archive=Remote_Builder.services_builder_context(app)
    try:
        with tarfile.open(archive, mode="r:gz") as tar:
            names=sorted(tar.getnames())
            assert all(m.isfile() or m.isdir() for m in tar.getmembers())
    finally:
        archive.unlink()
    assert names==["Dockerfile", "main.py", "sub", "sub/a.txt"]

    monkeypatch.setattr(settings, "builder_context_max_mb", 1)
    (app/"big.bin").write_bytes(b"0"*(2*1024*1024))
    with pytest.raises(ValueError) as error:
        Remote_Builder.services_builder_context(app)
    assert "빌드 폴더" in str(error.value) and "MB" in str(error.value) and "2" in str(error.value)
    assert list(Path(archive).parent.glob("dw-ctx-*"))==[]


# --- UserData·저장소 ---

# UserData 는 주소를 shlex.quote 로 감싸고 시한 타이머와 마지막 shutdown 이 있다
def test_remote_userdata_quotes_urls():
    agent_url="https://b.s3.ap-northeast-2.amazonaws.com/jobs/x/agent.py?X-Amz-Signature=a&X-Amz-Expires=3600"
    step_url="https://b.s3.ap-northeast-2.amazonaws.com/jobs/x/step-1.json?X-Amz-Signature=b;touch /tmp/x&c=d"
    userdata=Remote_Builder.services_builder_userdata(agent_url, step_url, 50)

    assert shlex.quote(agent_url) in userdata and shlex.quote(step_url) in userdata
    assert userdata.startswith("#!/bin/bash")
    assert "sleep 50m; shutdown -h now" in userdata
    assert "dnf install -y docker iptables-nft" in userdata and "systemctl start docker" in userdata
    assert "iptables -I DOCKER-USER -d 169.254.169.254 -j DROP" in userdata
    assert userdata.rstrip().endswith("shutdown -h now")
    assert "DW_DEADLINE_MIN=50" in userdata
    assert "ecr" not in userdata.lower() and "password" not in userdata.lower()


# 저장소는 그 작업의 키만 쓰고, 없는 키는 None, 권한 오류는 None 으로 덮지 않는다
def test_remote_store_rules(aws):
    job=Builder_Job(D_ID, "abc123", aws.server)
    Builder_Store.store_assume(job)
    Builder_Store.store_put(job, "jobs/abc123/step-1.json", b"{}")

    with pytest.raises(ValueError):
        Builder_Store.store_put(job, "jobs/other/step-1.json", b"{}")
    with pytest.raises(ValueError):
        Builder_Store.store_get(job, "jobs/abc123/../other/x")

    assert Builder_Store.store_get(job, "jobs/abc123/step-1.json")==b"{}"
    assert Builder_Store.store_get(job, "jobs/abc123/step-1.json", 1)==b"}"
    assert Builder_Store.store_get(job, "jobs/abc123/step-1.json", 2)==b""
    assert Builder_Store.store_get(job, "jobs/abc123/step-9.json") is None
    assert Builder_Store.store_presign(job, "jobs/abc123/step-1.json", "GET")=="mem://jobs/abc123/step-1.json"
    assert aws.presigns[-1]==("get_object", "jobs/abc123/step-1.json", 3600)
    Builder_Store.store_presign(job, "jobs/abc123/log-1.txt", "PUT")
    assert aws.presigns[-1][0]=="put_object"
    with pytest.raises(ValueError):
        Builder_Store.store_presign(job, "jobs/abc123/log-1.txt", "DELETE")

    # 403(AccessDenied)는 "아직 없음"이 아니라 오류다
    class Denied:
        # 항상 거부
        def get_object(self, **kwargs):
            raise ClientError({"Error":{"Code":"AccessDenied", "Message":"x"}}, "GetObject")

    class Denied_Session:
        # 거부만 하는 클라이언트
        def client(self, name, **kwargs):
            return Denied()

    job.job_session=Denied_Session()
    with pytest.raises(ClientError):
        Builder_Store.store_get(job, "jobs/abc123/result-1.json")


# --- 올리기 ---

REPO="123.dkr.ecr.ap-northeast-2.amazonaws.com/dw-app"
REGISTRY="123.dkr.ecr.ap-northeast-2.amazonaws.com"
PW="SECRETPW"+"z"*40


# ECR 두 호출을 가짜로 바꾸고 부른 인자를 적는다
def stub_ecr(monkeypatch):
    calls=[]
    monkeypatch.setattr(Build_Service, "services_build_ensure_repository",
                        staticmethod(lambda session, name: calls.append(("repo", session, name)) or REPO))
    monkeypatch.setattr(Build_Service, "services_build_ecr_credentials",
                        staticmethod(lambda session: calls.append(("cred", session)) or ("AWS", PW, REGISTRY)))
    return calls


# 진짜 에이전트가 올리는 객체를 바꿔치기한다 (키가 url 로 끝나면 fn 이 데이터를 바꾼다)
def tamper_puts(aws, monkeypatch, suffix, fn):
    real_put=aws.http.put

    # 올리기 가로채기
    def put(url, data):
        if url.endswith(suffix): data=fn(data)
        real_put(url, data)

    monkeypatch.setattr(aws.http, "put", put)


# 푸시는 서버가 ECR 정보를 사용자 세션으로 받고, 빌드·검사 결과가 온 뒤에야 비밀번호가 든 단계가 올라가며, 주소는 서버가 정한다
def test_remote_push_flow(aws, tmp_path, monkeypatch):
    calls=stub_ecr(monkeypatch)
    aws.run.add(("docker", "build"), ["built"], 0)
    aws.run.add(("docker", "image", "inspect"), [CONFIG_LINE], 0)
    tamper_puts(aws, monkeypatch, "result-3.json", lambda d: json.dumps({**json.loads(d), "image_uri":"evil.example/x:1"}).encode())
    user=object()
    got=[]

    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    Remote_Builder.services_builder_image_config(D_ID, "dw-7:abc")
    uri=Remote_Builder.services_builder_push(D_ID, user, "dw-7:abc", "dw-app", "v1", got.append)

    assert uri==f"{REPO}:v1"
    assert calls==[("repo", user, "dw-app"), ("cred", user)]
    prefix=f"jobs/{JOBS[D_ID].job_id}/"
    order=[key.removeprefix(prefix) for key, _, _ in aws.put_log if key.startswith(prefix+"step-")]
    assert order==["step-1.json", "step-2.json", "step-3.json"]
    existing=[existing for key, existing, _ in aws.put_log if key==prefix+"step-3.json"][0]
    assert prefix+"result-1.json" in existing and prefix+"result-2.json" in existing and prefix+"result-3.json" not in existing
    assert all(PW.encode() not in data for key, _, data in aws.put_log if key!=prefix+"step-3.json")
    step=step_of(aws, 3) if (prefix+"step-3.json") in aws.http.objects else json.loads([d for k, _, d in aws.put_log if k==prefix+"step-3.json"][0])
    assert step["kind"]=="push" and step["password"]==PW and step["image_uri"]==uri and step["registry"]==REGISTRY and step["username"]=="AWS"

    # 결과가 온 뒤 비밀번호 단계 객체는 지워진다
    assert aws.delete_log==[prefix+"step-3.json"] and prefix+"step-3.json" not in aws.http.objects

    login=[c for c in aws.run.calls if c["args"][:2]==["docker", "login"]]
    assert len(login)==1 and login[0]["stdin_text"]==PW and PW not in " ".join(login[0]["args"])
    assert ["docker", "tag", "dw-7:abc", uri] in [c["args"] for c in aws.run.calls]
    assert ["docker", "push", uri] in [c["args"] for c in aws.run.calls]
    assert not any("evil.example" in " ".join(c["args"]) for c in aws.run.calls)
    assert not any(PW in line for line in got)


# 푸시가 ok false 면 "ECR 푸시" Proc_Error - 빌더가 흘린 비밀번호는 메시지·꼬리·줄에서 모두 가려지고 단계 객체도 지워진다
def test_remote_push_failure_scrubs_password(aws, tmp_path, monkeypatch):
    stub_ecr(monkeypatch)
    aws.run.add(("docker", "build"), ["built"], 0)
    aws.run.add(("docker", "push"), ["denied: nope"], 1)
    tamper_puts(aws, monkeypatch, "log-2.txt", lambda d: d+f"leak {PW}\n".encode())
    tamper_puts(aws, monkeypatch, "result-2.json", lambda d: json.dumps({**json.loads(d), "message":f"fail {PW}"}).encode())
    got=[]

    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_push(D_ID, object(), "dw-7:abc", "dw-app", "v1", got.append)

    assert "ECR 푸시" in str(error.value)
    assert "denied: nope" in error.value.output and "leak" in error.value.output
    assert PW not in str(error.value) and PW not in error.value.output and not any(PW in line for line in got)
    assert f"jobs/{JOBS[D_ID].job_id}/step-2.json" not in aws.http.objects


# 빌드 없이 첫 단계로 푸시하려 하면 비밀번호를 step-1 에 넣지 않고 멈춘다
def test_remote_push_never_first_step(aws, monkeypatch):
    calls=stub_ecr(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Proc_Error):
        Remote_Builder.services_builder_push(D_ID, object(), "dw-7:abc", "dw-app", "v1")
    assert aws.run_calls==[] and calls==[]


# --- 결과 검증 ---

# 믿지 않는 결과 객체는 모양이 틀리면 Proc_Error (서버 예외로 죽지 않는다)
@pytest.mark.parametrize("raw", [
    b"x"*(64*1024+1),
    b"not json",
    b"\xff\xfe",
    b"[1]",
    b'{"ok":"yes"}',
    b'{"ok":true,"exit_code":"0"}',
    b'{"ok":true,"exit_code":true}',
    b'{"ok":true,"exit_code":0,"config":[1]}',
    b"["*50000,
])
def test_remote_result_validation(aws, tmp_path, raw):
    aws.start_agent=False
    Remote_Builder.services_builder_open(D_ID, aws.server)
    aws.http.objects[f"jobs/{JOBS[D_ID].job_id}/result-1.json"]=raw
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "빌드 결과를 읽을 수 없어요" in str(error.value)


# 알 수 없는 키는 버리고, message 는 마스킹·200자, 올바른 모양은 그대로 통과
def test_remote_parse_result_shape():
    token="ghp_"+"d"*30
    raw=json.dumps({"ok":True, "exit_code":0, "message":f"{token} "+"m"*500, "config":{"User":"1"}, "image_uri":"evil", "x":1}).encode()
    parsed=Remote_Builder.services_builder_parse_result(raw)
    assert set(parsed)=={"ok", "exit_code", "message", "config"}
    assert token not in parsed["message"] and len(parsed["message"])==200 and parsed["config"]=={"User":"1"}
    assert Remote_Builder.services_builder_parse_result(b'{"ok":false,"exit_code":2}')=={"ok":False, "exit_code":2, "message":"", "config":None}
    assert PW not in Remote_Builder.services_builder_parse_result(json.dumps({"ok":False, "exit_code":1, "message":PW}).encode(), [PW])["message"]


# image_config 는 User·Entrypoint·Cmd 가 문자열·목록·None 이 아니면 ValueError
@pytest.mark.parametrize("config", [
    {"User":5, "Entrypoint":None, "Cmd":None},
    {"User":"", "Entrypoint":{"a":1}, "Cmd":None},
    {"User":"", "Entrypoint":None, "Cmd":[1, 2]},
    {"User":"", "Entrypoint":None, "Cmd":True},
])
def test_remote_image_config_validates_types(aws, config):
    aws.start_agent=False
    Remote_Builder.services_builder_open(D_ID, aws.server)
    aws.http.objects[f"jobs/{JOBS[D_ID].job_id}/result-1.json"]=json.dumps({"ok":True, "exit_code":0, "message":"", "config":config}).encode()
    with pytest.raises(ValueError):
        Remote_Builder.services_builder_image_config(D_ID, "dw-7:abc")


# --- 동시 실행 한도 ---

BUILDER_FILTERS=[{"Name":"tag:managed-by", "Values":["deploy-wizard"]}, {"Name":"tag:dw-role", "Values":["builder"]},
                 {"Name":"instance-state-name", "Values":["pending", "running"]}]


# 자리가 없으면 알리고 기다렸다가 자리가 나면 켠다 (알림은 30초에 한 번까지)
def test_remote_max_running_waits_then_launches(aws, monkeypatch):
    aws.start_agent=False
    monkeypatch.setattr(settings, "builder_max_running", 2)
    aws.other_running=["i-other1", "i-other2"]
    use_fake_clock(monkeypatch)
    slept=remote._sleep
    calls=[]

    # 세 번 기다린 뒤 다른 빌더가 하나 끝난다
    def sleep(seconds):
        calls.append(seconds)
        slept(seconds)
        if len(calls)==3: aws.other_running.pop()

    monkeypatch.setattr(remote, "_sleep", sleep)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    job=JOBS[D_ID]
    Builder_Store.store_assume(job)
    got=[]
    Remote_Builder.builder_ensure_started(job, got.append)

    waiting=[line for line in got if "빌드 자리를 기다립니다" in line]
    assert len(waiting)==1 and "(2/2)" in waiting[0]
    assert len(calls)==3 and len(aws.run_calls)==1 and job.launched
    assert [c["Filters"] for c in aws.describe_calls if c["Filters"] is not None][0]==BUILDER_FILTERS
    assert set(aws.ec2_by)=={"server"}


# 기다림 한도(10분)를 넘으면 켜지 않고 "빌드가 몰려 있어요"
def test_remote_max_running_gives_up(aws, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "builder_max_running", 2)
    aws.other_running=["i-other1", "i-other2"]
    clock=use_fake_clock(monkeypatch)
    got=[]
    Remote_Builder.services_builder_open(D_ID, aws.server)
    begin=clock.now()
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official", got.append)

    assert "빌드가 몰려 있어요" in str(error.value)
    assert aws.run_calls==[] and not JOBS[D_ID].launched
    assert 600<=clock.now()-begin<620
    waiting=[line for line in got if "빌드 자리를 기다립니다" in line]
    assert 15<=len(waiting)<=21

    Remote_Builder.services_builder_close(D_ID)
    assert aws.terminate_calls==[]


# 세는 방법 - 쪽 나뉜 목록도 끝까지 센다
def test_remote_running_count_paginates(aws):
    aws.other_running=["i-a", "i-b", "i-c"]
    aws.page_size=1
    Remote_Builder.services_builder_open(D_ID, aws.server)
    assert Remote_Builder.builder_running_count(JOBS[D_ID])==3
    assert len([c for c in aws.describe_calls if c["Filters"] is not None])==3


# 같은 서버의 두 작업이 동시에 켜려 해도 자리 확인과 켜기가 하나로 묶여 한 대만 켜진다
def test_remote_max_running_is_atomic(aws, monkeypatch):
    aws.start_agent=False
    aws.count_delay=0.05
    monkeypatch.setattr(settings, "builder_max_running", 1)
    clock=Fake_Clock()
    monkeypatch.setattr(remote, "_now", clock.now)
    monkeypatch.setattr(remote, "_sleep", lambda seconds: clock.sleep(100))
    results=[]

    # 한 작업이 켜기를 시도
    def attempt(d_id):
        job=JOBS[d_id]
        try:
            Remote_Builder.builder_ensure_started(job)
            results.append("launched")
        except Proc_Error as e:
            results.append(str(e))

    for d_id in (7, 8):
        Remote_Builder.services_builder_open(d_id, aws.server)
        Builder_Store.store_assume(JOBS[d_id])
    threads=[threading.Thread(target=attempt, args=(d_id,)) for d_id in (7, 8)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(timeout=30)

    assert len(aws.run_calls)==1
    assert sorted(results)==sorted(["launched", results[0] if results[0]!="launched" else results[1]]) and results.count("launched")==1
    assert any("빌드가 몰려 있어요" in r for r in results)


# 다른 배포의 두 작업은 작업 번호·키 접두사가 다르고 서로의 객체를 읽을 수 없다
def test_remote_two_deploys_are_isolated(aws, tmp_path):
    aws.run.add(("docker", "build"), ["built"], 0)
    for d_id in (7, 8):
        Remote_Builder.services_builder_open(d_id, aws.server)
        Remote_Builder.services_builder_build(d_id, make_app(tmp_path), f"dw-{d_id}:abc", "official")

    first, second=JOBS[7], JOBS[8]
    assert first.job_id!=second.job_id and first.instance_id!=second.instance_id
    keys=sorted(k for k in aws.http.objects if k.startswith("jobs/"))
    assert all(k.startswith(f"jobs/{first.job_id}/") or k.startswith(f"jobs/{second.job_id}/") for k in keys)
    assert any(k.startswith(f"jobs/{first.job_id}/log-1") for k in keys) and any(k.startswith(f"jobs/{second.job_id}/log-1") for k in keys)
    with pytest.raises(ValueError):
        Builder_Store.store_get(first, f"jobs/{second.job_id}/log-1.txt")
    with pytest.raises(ValueError):
        Builder_Store.store_put(second, f"jobs/{first.job_id}/step-9.json", b"{}")

    Remote_Builder.services_builder_close(7)
    assert any(k.startswith(f"jobs/{second.job_id}/") for k in aws.http.objects)


# --- 작업 시간 한도 ---

# 켠 지 builder_max_minutes 가 지난 작업에 새 단계를 내려 하면 멈추고 인스턴스를 끈다
def test_remote_job_cap(aws, tmp_path, monkeypatch):
    aws.run.add(("docker", "build"), ["built"], 0)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    app=make_app(tmp_path)
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    job=JOBS[D_ID]

    monkeypatch.setattr(remote, "_now", lambda: time.time()+settings.builder_max_minutes*60+5)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")

    assert "작업 시간 한도" in str(error.value)
    assert aws.terminate_calls==[[job.instance_id]] and job.stopped is True
    assert f"jobs/{job.job_id}/step-2.json" not in aws.http.objects

    Remote_Builder.services_builder_close(D_ID)
    assert not any(k.startswith(f"jobs/{job.job_id}/") for k in aws.http.objects)


# --- 빌더 인프라 오류 (Builder_Unavailable) ---

# 켜기 실패 - 빌더 문제다
def test_remote_unavailable_launch_failed(aws, tmp_path, monkeypatch):
    # 켜기만 거부하는 EC2
    def deny(self, **kwargs):
        raise ClientError({"Error":{"Code":"UnauthorizedOperation", "Message":"no"}}, "RunInstances")

    monkeypatch.setattr(Fake_Ec2, "run_instances", deny)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "켜지 못했어요" in str(error.value)


# 자리 세기 실패 - 빌더 문제다
def test_remote_unavailable_slot_count_failed(aws, tmp_path, monkeypatch):
    # 목록 조회만 실패하는 EC2
    def deny(self, InstanceIds=None, Filters=None, NextToken=None):
        raise ClientError({"Error":{"Code":"RequestLimitExceeded", "Message":"slow"}}, "DescribeInstances")

    monkeypatch.setattr(Fake_Ec2, "describe_instances", deny)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable):
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")


# 자리 기다림 시간 초과 - 빌더 문제다
def test_remote_unavailable_slot_wait_timeout(aws, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "builder_max_running", 1)
    aws.other_running=["i-other1"]
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "빌드가 몰려 있어요" in str(error.value)


# 인스턴스가 중간에 사라지면 빌더 문제다
def test_remote_unavailable_instance_died(aws, tmp_path, monkeypatch):
    aws.die_on_launch=True
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "멈췄어요" in str(error.value)
    Remote_Builder.services_builder_close(D_ID)


# 서버 쪽 시간 초과는 빌더 문제이고, 그 뒤 새 단계는 "이미 꺼졌어요" (역시 빌더 문제)
def test_remote_unavailable_server_timeout_then_stopped(aws, tmp_path, monkeypatch):
    aws.start_agent=False
    monkeypatch.setattr(settings, "build_timeout_official", 100)
    use_fake_clock(monkeypatch)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "시간 초과" in str(error.value)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "이미 꺼졌어요" in str(error.value)


# 읽을 수 없는 결과 - 빌더 문제다
def test_remote_unavailable_unreadable_result(aws, tmp_path):
    aws.start_agent=False
    Remote_Builder.services_builder_open(D_ID, aws.server)
    aws.http.objects[f"jobs/{JOBS[D_ID].job_id}/result-1.json"]=b"not json"
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "빌드 결과를 읽을 수 없어요" in str(error.value)


# docker 가 실패한 것(종료 코드, 124 포함)은 로컬과 같게 그냥 Proc_Error - 빌더 문제가 아니다
def test_remote_docker_failures_are_plain_proc_error(aws, tmp_path):
    aws.run.add(("docker", "build"), ["boom"], 1)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert not isinstance(error.value, Builder_Unavailable)

    aws.run.rules.clear()
    aws.run.add(("docker", "build"), ["slow"], 124)
    with pytest.raises(Proc_Error) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "시간 초과" in str(error.value) and not isinstance(error.value, Builder_Unavailable)


# --- 작업 시간 한도와 단계 시간 ---

# 작업 상한이 남은 시간보다 긴 단계 시간은 (남은 시간 - 여유) 로 줄인다
def test_remote_step_timeout_is_clamped_to_job_cap(aws, tmp_path, monkeypatch):
    aws.run.add(("docker", "build"), ["built"], 0)
    clock=use_fake_clock(monkeypatch, 0.002)
    app=make_app(tmp_path)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    job=JOBS[D_ID]
    assert step_of(aws, 1)["timeout"]==settings.build_timeout_official

    monkeypatch.setattr(settings, "builder_max_minutes", 10)
    clock.t=job.started_at+300
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    assert step_of(aws, 2)["timeout"]==300-remote.STEP_MARGIN_SECONDS


# 남은 시간이 거의 없으면 단계를 내지 않고 끈다
def test_remote_step_refused_when_cap_nearly_reached(aws, tmp_path, monkeypatch):
    aws.run.add(("docker", "build"), ["built"], 0)
    clock=use_fake_clock(monkeypatch, 0.002)
    app=make_app(tmp_path)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    job=JOBS[D_ID]

    monkeypatch.setattr(settings, "builder_max_minutes", 10)
    clock.t=job.started_at+600-(remote.STEP_MARGIN_SECONDS+30)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, app, "dw-7:abc", "official")
    assert "작업 시간 한도" in str(error.value)
    assert aws.terminate_calls==[[job.instance_id]] and job.stopped is True
    assert f"jobs/{job.job_id}/step-2.json" not in aws.http.objects


# 한도를 넘긴 뒤 인스턴스가 죽은 걸 알아채면 "멈췄어요" 가 아니라 "작업 시간 한도"
def test_remote_dead_after_cap_says_job_cap(aws, tmp_path, monkeypatch):
    aws.start_agent=False
    monkeypatch.setattr(settings, "build_timeout_official", 100)
    monkeypatch.setattr(settings, "builder_max_minutes", 15)
    clock=use_fake_clock(monkeypatch)
    calls=[0]
    fake_sleep=remote._sleep

    # 처음 기다릴 때 한도만큼 시간이 가고 인스턴스가 꺼진다
    def sleep(seconds):
        calls[0]+=1
        if calls[0]==1:
            clock.t+=15*60
            for instance_id in aws.states: aws.states[instance_id]="terminated"
        fake_sleep(seconds)

    monkeypatch.setattr(remote, "_sleep", sleep)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "작업 시간 한도" in str(error.value) and "멈췄어요" not in str(error.value)


# 시작 스크립트의 타이머와 에이전트 기한은 설정과 같은 분을 쓴다
def test_remote_userdata_uses_builder_max_minutes(aws, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "builder_max_minutes", 77)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    userdata=aws.run_calls[0]["UserData"]
    assert "sleep 77m; shutdown -h now" in userdata and "DW_DEADLINE_MIN=77" in userdata


# --- 올리기 비밀번호 정리 (시간 초과·인스턴스 사망) ---

# 막아 둔 docker push 를 푸는 신호를 만들고, push 가 불리면 on_push 를 부른 뒤 풀릴 때까지 멈춘다
def block_push(aws, on_push=None):
    release=threading.Event()

    # docker push 에서 멈춤
    def hook(call):
        if call["args"][:2]==["docker", "push"]:
            if on_push: on_push()
            release.wait(30)

    aws.run.hook=hook
    return release


# 올리기가 시간 초과로 끝나도 비밀번호 단계 객체는 지워지고 비밀번호는 어디에도 남지 않는다
def test_remote_push_timeout_deletes_password_step(aws, tmp_path, monkeypatch):
    stub_ecr(monkeypatch)
    aws.run.add(("docker", "build"), ["built"], 0)
    use_fake_clock(monkeypatch, 0.002)
    got=[]
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    release=block_push(aws)
    try:
        with pytest.raises(Proc_Error) as error:
            Remote_Builder.services_builder_push(D_ID, object(), "dw-7:abc", "dw-app", "v1", got.append)
    finally:
        release.set()

    key=f"jobs/{JOBS[D_ID].job_id}/step-2.json"
    assert "시간 초과" in str(error.value)
    assert key in aws.delete_log and key not in aws.http.objects
    assert PW not in str(error.value) and PW not in error.value.output and not any(PW in line for line in got)
    assert all(PW.encode() not in data for k, _, data in aws.put_log if k!=key)


# 올리는 중 인스턴스가 죽어도 마찬가지
def test_remote_push_instance_death_deletes_password_step(aws, tmp_path, monkeypatch):
    stub_ecr(monkeypatch)
    aws.run.add(("docker", "build"), ["built"], 0)
    got=[]
    Remote_Builder.services_builder_open(D_ID, aws.server)
    Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")

    # 올리는 도중 인스턴스가 꺼진다
    def die():
        for instance_id in list(aws.states): aws.states[instance_id]="terminated"

    release=block_push(aws, die)
    try:
        with pytest.raises(Proc_Error) as error:
            Remote_Builder.services_builder_push(D_ID, object(), "dw-7:abc", "dw-app", "v1", got.append)
    finally:
        release.set()

    key=f"jobs/{JOBS[D_ID].job_id}/step-2.json"
    assert "멈췄어요" in str(error.value)
    assert key in aws.delete_log and key not in aws.http.objects
    assert PW not in str(error.value) and PW not in error.value.output and not any(PW in line for line in got)
    assert all(PW.encode() not in data for k, _, data in aws.put_log if k!=key)


# 서명 주소는 리전 주소여야 한다 - 전역 주소(s3.amazonaws.com)로 만들면 S3 가 400 (리전이 틀림) 으로 거절한다 (2026-12-20 실제 시험에서 발견)
def test_presign_uses_regional_endpoint(monkeypatch):
    import boto3
    from features.builds.remote_job import Builder_Job, Builder_Store
    from shared.settings import settings

    monkeypatch.setattr(settings, "builder_bucket", "probe-bucket")
    session=boto3.Session(aws_access_key_id="AKIAEXAMPLE", aws_secret_access_key="secret", aws_session_token="token", region_name="ap-northeast-2")
    job=Builder_Job(1, "abc123", session, job_session=session)

    url=Builder_Store.store_presign(job, "jobs/abc123/step-1.json", "GET")

    assert url.startswith("https://probe-bucket.s3.ap-northeast-2.amazonaws.com/jobs/abc123/step-1.json?")
    assert "X-Amz-Credential=AKIAEXAMPLE%2F" in url and "ap-northeast-2%2Fs3%2Faws4_request" in url


# 실패 결과가 왔는데 인스턴스가 꺼지는 중이면 빌더 문제 (Builder_Unavailable) - 사용자 코드 탓으로 자가수정에 들어가지 않는다
def test_remote_failed_result_with_dead_instance_is_unavailable(aws, tmp_path, monkeypatch):
    aws.run.add(("docker", "build"), ["killed"], 1)
    Remote_Builder.services_builder_open(D_ID, aws.server)
    monkeypatch.setattr(Remote_Builder, "builder_instance_state", staticmethod(lambda job: "shutting-down"))

    with pytest.raises(Builder_Unavailable) as error:
        Remote_Builder.services_builder_build(D_ID, make_app(tmp_path), "dw-7:abc", "official")
    assert "빌드 도중 꺼졌어요" in str(error.value) or "중간에 멈췄어요" in str(error.value)
