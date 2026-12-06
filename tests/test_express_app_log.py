from botocore.exceptions import ClientError

from features.express.services import Express_Service

# 배포 실패 때 앱 컨테이너 로그 꼬리 읽기 (M5) - 읽기만 한다, 실패하면 빈 목록


ARN="arn:aws:ecs:ap-northeast-2:123456789012:service/default/dw-x-1a2b"
LOG_GROUP="/aws/ecs/default/dw-x-1a2b"


class Fake_Ecs:
    def __init__(self, logs_config:dict|None):
        self.logs_config=logs_config
        self.calls=[]

    def describe_express_gateway_service(self, serviceArn):
        self.calls.append({"serviceArn": serviceArn})
        container={"image": "x"}
        if self.logs_config is not None:
            container["awsLogsConfiguration"]=self.logs_config
        return {"service": {"serviceArn": serviceArn, "activeConfigurations": [{"primaryContainer": container}]}}


class Fake_Logs:
    def __init__(self, streams:list[str], events:dict[str, list[str]], denied:bool=False, created:dict[str, int]|None=None):
        self.streams=streams
        self.created=created or {}
        self.events=events
        self.denied=denied
        self.stream_calls=[]
        self.event_calls=[]

    def describe_log_streams(self, **kwargs):
        self.stream_calls.append(kwargs)
        if self.denied:
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "DescribeLogStreams")
        return {"logStreams": [{"logStreamName": name, **({"creationTime": self.created[name]} if name in self.created else {})}
                               for name in self.streams]}

    def get_log_events(self, **kwargs):
        self.event_calls.append(kwargs)
        return {"events": [{"message": message} for message in self.events[kwargs["logStreamName"]]]}


class Fake_Session:
    def __init__(self, ecs, logs):
        self.ecs=ecs
        self.logs=logs

    def client(self, name):
        return {"ecs": self.ecs, "logs": self.logs}[name]


# 가장 최근 스트림의 마지막 줄들을 오래된 것부터 돌려준다
def test_express_app_log_tail_reads_newest_stream():
    ecs=Fake_Ecs({"logGroup": LOG_GROUP, "logStreamPrefix": "ecs"})
    logs=Fake_Logs(["ecs/Main/new", "ecs/Main/old"],
                   {"ecs/Main/new": ["Error: boom", "    at Object.<anonymous> (/app/server.js:2:7)"]})

    lines=Express_Service.services_express_app_log_tail(Fake_Session(ecs, logs), ARN, limit=20)

    assert lines == ["Error: boom", "    at Object.<anonymous> (/app/server.js:2:7)"]
    assert ecs.calls == [{"serviceArn": ARN}]
    assert logs.stream_calls == [{"logGroupName": LOG_GROUP, "orderBy": "LastEventTime", "descending": True, "limit": 5}]
    assert logs.event_calls == [{"logGroupName": LOG_GROUP, "logStreamName": "ecs/Main/new", "limit": 20, "startFromHead": False}]


# 로그 설정이 없으면 빈 목록 - logs 는 부르지 않는다
def test_express_app_log_tail_without_logs_config_is_empty():
    ecs=Fake_Ecs(None)
    logs=Fake_Logs([], {})

    assert Express_Service.services_express_app_log_tail(Fake_Session(ecs, logs), ARN) == []
    assert logs.stream_calls == []


# 스트림이 아직 없으면 빈 목록
def test_express_app_log_tail_without_streams_is_empty():
    ecs=Fake_Ecs({"logGroup": LOG_GROUP, "logStreamPrefix": "ecs"})
    logs=Fake_Logs([], {})

    assert Express_Service.services_express_app_log_tail(Fake_Session(ecs, logs), ARN) == []
    assert logs.event_calls == []


# 권한 없음 등 AWS 오류는 빈 목록 - 실패 처리를 막지 않는다
def test_express_app_log_tail_client_error_is_empty():
    ecs=Fake_Ecs({"logGroup": LOG_GROUP, "logStreamPrefix": "ecs"})
    logs=Fake_Logs(["ecs/Main/new"], {}, denied=True)

    assert Express_Service.services_express_app_log_tail(Fake_Session(ecs, logs), ARN) == []


# 실패한 재배포에서는 옛 작업이 아직 로그를 쓰고 있어 "마지막으로 로그를 쓴" 스트림이 죽은 새 작업의 것이 아닐 수 있다 - 가장 나중에 만들어진 스트림(새 작업)을 읽는다
def test_express_app_log_tail_prefers_newest_created_stream():
    ecs=Fake_Ecs({"logGroup": LOG_GROUP, "logStreamPrefix": "ecs"})
    logs=Fake_Logs(["ecs/Main/old-healthy", "ecs/Main/new-crashed"],
                   {"ecs/Main/old-healthy": ["GET /health 200"], "ecs/Main/new-crashed": ["Error: boom"]},
                   created={"ecs/Main/old-healthy": 1000, "ecs/Main/new-crashed": 2000})

    lines=Express_Service.services_express_app_log_tail(Fake_Session(ecs, logs), ARN)

    assert lines == ["Error: boom"]
    assert [call["logStreamName"] for call in logs.event_calls] == ["ecs/Main/new-crashed"]
