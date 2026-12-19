import os
import re
import threading
import time
from pathlib import Path

from botocore.exceptions import ClientError

from features.builds.agent.agent import Agent


# 메모리 저장소 - 서명 주소 대신 mem://<키> 로 객체를 주고받는다 (404 는 None)
class Memory_Http:

    def __init__(self, objects=None):
        self.objects={}
        self.puts=[]
        self.gets=[]
        for key, data in (objects or {}).items():
            self.objects[key]=data

    # 주소에서 키를 뽑는다
    @staticmethod
    def key_of(url):
        assert url.startswith("mem://"), url
        return url[len("mem://"):]

    # 객체를 읽는다 - 없으면 None
    def get(self, url):
        self.gets.append(url)
        return self.objects.get(self.key_of(url))

    # 객체를 쓴다
    def put(self, url, data):
        assert isinstance(data, bytes)
        self.puts.append(self.key_of(url))
        self.objects[self.key_of(url)]=data


# 가짜 시계 - sleep 이 시간을 앞으로 보낸다
class Fake_Clock:

    def __init__(self, start=1000.0):
        self.t=start

    # 지금 시각
    def now(self):
        return self.t

    # 기다리는 대신 시간을 흘린다
    def sleep(self, seconds):
        self.t+=seconds


# 가짜 실행기 - 부른 인자를 적고 정해 둔 출력·종료 코드를 돌려준다
class Fake_Run:

    def __init__(self, rules=None, hook=None):
        self.rules=list(rules or [])
        self.calls=[]
        self.hook=hook

    # 앞부분이 맞는 규칙을 더한다 (먼저 더한 것이 우선)
    def add(self, prefix, lines=(), code=0):
        self.rules.append((tuple(prefix), list(lines), code))

    # 명령 한 번 - 규칙이 없으면 출력 없이 0
    def __call__(self, args, cwd=None, timeout=0, on_line=None, stdin_text=None, env=None):
        docker_config=(env or {}).get("DOCKER_CONFIG")
        call={"args":list(args), "cwd":cwd, "timeout":timeout, "stdin_text":stdin_text, "env":env,
              "config_dir_existed":bool(docker_config) and os.path.isdir(docker_config),
              "cwd_files":sorted(os.listdir(cwd)) if cwd and os.path.isdir(cwd) else None}
        self.calls.append(call)
        if self.hook: self.hook(call)
        for prefix, lines, code in self.rules:
            if tuple(args[:len(prefix)])==prefix:
                for line in lines:
                    if on_line: on_line(line)
                return code
        return 0


# 가짜 실행기를 만든다
def fake_run(rules=None, hook=None):
    return Fake_Run(rules, hook)


# ---- 원격 빌더 시험용 가짜 AWS (EC2·S3·STS) - 켜지면 진짜 Agent 를 스레드로 돌린다 ----

# 인스턴스가 꺼질 때 에이전트 스레드를 빠져나오게 하는 신호
class Instance_Killed(BaseException):
    pass


# S3 응답 본문
class Fake_Body:

    def __init__(self, data):
        self.data=data

    # 앞에서 n 바이트 (없으면 전부)
    def read(self, n=None):
        return self.data if n is None else self.data[:n]


# 가짜 세션 - 어느 쪽(서버·작업 역할) 세션으로 불렀는지 적는다
class Fake_Session:

    def __init__(self, aws, name):
        self.aws=aws
        self.name=name
        self.region_name="ap-northeast-2"

    # 서비스 이름별 가짜 클라이언트
    def client(self, service, **kwargs):
        if service=="ec2": return Fake_Ec2(self.aws, self)
        if service=="s3": return Fake_S3(self.aws, self)
        if service=="sts": return Fake_Sts(self.aws, self)
        raise AssertionError(f"가짜가 없는 서비스: {service}")


# 가짜 STS
class Fake_Sts:

    def __init__(self, aws, session):
        self.aws=aws

    # 역할 위임 - 받은 인자를 적는다
    def assume_role(self, **kwargs):
        self.aws.assume_calls.append(kwargs)
        return {"Credentials":{"AccessKeyId":"AKIAFAKE", "SecretAccessKey":"s", "SessionToken":"t"}}


# 가짜 S3 - 객체는 Memory_Http 의 사전에 둔다
class Fake_S3:

    def __init__(self, aws, session):
        self.aws=aws
        self.session=session

    @staticmethod
    # S3 오류 모양
    def error(code, operation):
        return ClientError({"Error":{"Code":code, "Message":code}, "ResponseMetadata":{"HTTPStatusCode":404}}, operation)

    # 객체 읽기 - 없으면 NoSuchKey, 범위가 객체 밖이면 InvalidRange (실제 S3 와 같다)
    def get_object(self, Bucket, Key, Range=None):
        self.aws.s3_by.append(self.session.name)
        data=self.aws.http.objects.get(Key)
        if data is None: raise self.error("NoSuchKey", "GetObject")
        if Range:
            start=int(Range.removeprefix("bytes=").removesuffix("-"))
            if start>=len(data): raise self.error("InvalidRange", "GetObject")
            data=data[start:]
        return {"Body":Fake_Body(data)}

    # 객체 쓰기 - bytes 나 파일 객체. 올린 순서와 그때 이미 있던 키를 적어 둔다
    def put_object(self, Bucket, Key, Body):
        self.aws.s3_by.append(self.session.name)
        data=Body if isinstance(Body, bytes) else Body.read()
        self.aws.put_log.append((Key, frozenset(self.aws.http.objects), data))
        self.aws.http.objects[Key]=data
        return {}

    # 객체 하나 삭제 - 지운 키를 적어 둔다
    def delete_object(self, Bucket, Key):
        self.aws.s3_by.append(self.session.name)
        self.aws.delete_log.append(Key)
        self.aws.http.objects.pop(Key, None)
        return {}

    # 접두사 목록
    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None):
        self.aws.s3_by.append(self.session.name)
        return {"Contents":[{"Key":k} for k in sorted(self.aws.http.objects) if k.startswith(Prefix)], "IsTruncated":False}

    # 여러 객체 삭제
    def delete_objects(self, Bucket, Delete):
        self.aws.s3_by.append(self.session.name)
        for item in Delete["Objects"]: self.aws.http.objects.pop(item["Key"], None)
        return {}

    # 서명 주소 대신 mem://<키>
    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn=3600, HttpMethod=None):
        self.aws.presigns.append((ClientMethod, Params["Key"], ExpiresIn))
        return "mem://"+Params["Key"]


# 가짜 EC2
class Fake_Ec2:

    def __init__(self, aws, session):
        self.aws=aws
        self.session=session

    # 인스턴스 켜기 - 인자를 적고, 켜지면 에이전트를 돌린다
    def run_instances(self, **kwargs):
        self.aws.ec2_by.append(self.session.name)
        return {"Instances":[{"InstanceId":self.aws.launch(kwargs)}]}

    # 상태 조회 - 필터만 주면 돌고 있는(pending·running) 빌더 목록 (다른 서버의 빌더 포함, page_size 면 쪼개 준다)
    def describe_instances(self, InstanceIds=None, Filters=None, NextToken=None):
        self.aws.ec2_by.append(self.session.name)
        self.aws.describe_calls.append({"InstanceIds":InstanceIds, "Filters":Filters})
        if InstanceIds is None and Filters is not None:
            if self.aws.count_delay: time.sleep(self.aws.count_delay)
            running=list(self.aws.other_running)+[i for i, state in self.aws.states.items() if state in ("pending", "running")]
            start=int(NextToken or 0)
            size=self.aws.page_size or len(running) or 1
            page={"Reservations":[{"Instances":[{"InstanceId":i, "State":{"Name":"running"}}]} for i in running[start:start+size]]}
            if start+size<len(running): page["NextToken"]=str(start+size)
            return page
        ids=InstanceIds if InstanceIds is not None else list(self.aws.states)
        for instance_id in ids:
            if instance_id not in self.aws.states:
                raise ClientError({"Error":{"Code":"InvalidInstanceID.NotFound", "Message":instance_id}}, "DescribeInstances")
        return {"Reservations":[{"Instances":[{"InstanceId":i, "State":{"Name":self.aws.states[i]}} for i in ids]}]}

    # 인스턴스 끄기
    def terminate_instances(self, InstanceIds):
        self.aws.ec2_by.append(self.session.name)
        self.aws.terminate_calls.append(list(InstanceIds))
        for instance_id in InstanceIds:
            self.aws.states[instance_id]="terminated"
            if instance_id in self.aws.kills: self.aws.kills[instance_id].set()
        return {}


# 가짜 AWS - 서버 세션·작업 역할 세션과 메모리 S3, 켜진 인스턴스마다 진짜 Agent 스레드 하나
class Fake_Aws:

    def __init__(self, workdir, run=None, start_agent=True, die_on_launch=False):
        self.workdir=workdir
        self.run=run or fake_run()
        self.start_agent=start_agent
        self.die_on_launch=die_on_launch
        self.http=Memory_Http()
        self.server=Fake_Session(self, "server")
        self.states={}
        self.kills={}
        self.threads=[]
        self.run_calls=[]
        self.terminate_calls=[]
        self.describe_calls=[]
        self.assume_calls=[]
        self.presigns=[]
        self.s3_by=[]
        self.ec2_by=[]
        self.put_log=[]
        self.delete_log=[]
        self.other_running=[]
        self.page_size=0
        self.count_delay=0.0

    # get_assumed_session 자리에 들어가는 가짜 - 작업 역할 세션을 돌려준다
    def assume(self, role_arn, external_id, base_session=None):
        self.assume_calls.append({"RoleArn":role_arn, "ExternalId":external_id, "base":base_session})
        return Fake_Session(self, "job")

    # run_instances 처리 - 인스턴스 id 를 돌려준다
    def launch(self, kwargs):
        self.run_calls.append(kwargs)
        instance_id=f"i-{len(self.run_calls):017x}"
        self.states[instance_id]="terminated" if self.die_on_launch else "running"
        if self.start_agent and not self.die_on_launch:
            step_url=re.search(r"mem://[^\s'\"]+step-1\.json", kwargs["UserData"]).group(0)
            self.kills[instance_id]=threading.Event()
            thread=threading.Thread(target=self.agent_thread, args=(instance_id, step_url), daemon=True)
            self.threads.append(thread)
            thread.start()
        return instance_id

    # 인스턴스 안 에이전트 - 끝나면(stop·기한·종료 신호) 인스턴스도 꺼진다
    def agent_thread(self, instance_id, step_url):
        kill=self.kills[instance_id]

        # 기다리는 동안 종료 신호를 본다
        def sleep(seconds):
            if kill.wait(0.002): raise Instance_Killed()

        agent=Agent(self.http, self.run, Path(self.workdir)/instance_id, sleep=sleep, now=time.time, interval=0.005)
        try: agent.agent_main(step_url, 50)
        except Instance_Killed: pass
        finally: self.states[instance_id]="terminated"

    # 남은 에이전트 스레드를 모두 끝낸다
    def shutdown(self):
        for event in self.kills.values(): event.set()
        for thread in self.threads: thread.join(timeout=10)
