import io
import json
import os
import shlex
import tarfile
import time
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from builder_fakes import Fake_Aws, Fake_Clock, Fake_Ec2, fake_run
from features.builds import remote, remote_job
from features.builds.remote import Remote_Builder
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
    monkeypatch.setattr(remote_job, "get_assumed_session", fake.assume)
    monkeypatch.setattr(remote, "_now", time.time)
    monkeypatch.setattr(remote, "_sleep", lambda seconds: time.sleep(0.001))
    JOBS.clear()
    yield fake
    fake.shutdown()
    JOBS.clear()


# 가짜 시계로 갈아끼운다 - sleep 은 최소 5초씩 흐르고, 너무 오래 돌면 무한 대기로 보고 멈춘다
def use_fake_clock(monkeypatch):
    clock=Fake_Clock()
    loops=[0]

    # 시간을 앞으로
    def sleep(seconds):
        loops[0]+=1
        assert loops[0]<5000, "무한 대기"
        clock.sleep(max(seconds, 5))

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
    assert "sleep 50m" in userdata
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


# inspect 결과의 User·Entrypoint·Cmd 가 dict 로 온다 (모양 검사는 다음 작업)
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
    monkeypatch.setattr(remote_job, "get_assumed_session", boom)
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
    assert len(aws.describe_calls)>=1
    assert aws.describe_calls[0]["InstanceIds"]==[JOBS[D_ID].instance_id]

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
