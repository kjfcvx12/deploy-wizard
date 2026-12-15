import json

from botocore.exceptions import ClientError

# RDS 시험 공용 가짜 AWS - 호출 인자를 모두 기록한다 (실제 AWS 호출 없음)


# 오류 응답을 가진 ClientError
def client_error(code:str, message:str="") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}}, "Op")


# 호출을 기록하고 정해 둔 오류를 던지는 가짜 AWS 세션 - 서비스 클라이언트 셋을 한 객체가 겸한다
class Fake_Aws:

    def __init__(self, subnets=None, vpcs=None, fail=None, existing_secret_password="old-secret-pw"):
        self.calls=[]
        self.fail=fail or {}
        self.vpcs=[{"VpcId": "vpc-1", "IsDefault": True}] if vpcs is None else vpcs
        self.subnets=[{"SubnetId": "subnet-a", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2a"},
                      {"SubnetId": "subnet-b", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2b"},
                      {"SubnetId": "subnet-c", "VpcId": "vpc-1", "AvailabilityZone": "ap-northeast-2b"}] if subnets is None else subnets
        self.existing_secret_password=existing_secret_password
        self.secret_value=None
        self.statuses=[]

    # 세션처럼 서비스 이름으로 클라이언트를 돌려준다
    def client(self, name):
        return Fake_Client(self, name)


class Fake_Client:

    def __init__(self, aws:Fake_Aws, service:str):
        self.aws=aws
        self.service=service

    def __getattr__(self, method):
        def call(**kwargs):
            self.aws.calls.append((self.service, method, kwargs))
            error=self.aws.fail.get(method)
            # 목록이면 호출 순서대로 하나씩 (None 은 성공), 함수면 호출해서 돌려준 오류(또는 None)를 쓴다
            if isinstance(error, list):
                error=error.pop(0) if error else None
            elif callable(error) and not isinstance(error, Exception):
                error=error()
            if error is not None:
                raise error
            return getattr(self, f"do_{method}")(**kwargs)
        return call

    def do_create_service_linked_role(self, **kw):
        return {"Role": {"RoleName": "AWSServiceRoleFor" + kw["AWSServiceName"].split(".")[0]}}

    def do_describe_vpcs(self, **kw):
        return {"Vpcs": self.aws.vpcs}

    def do_describe_subnets(self, **kw):
        return {"Subnets": self.aws.subnets}

    def do_create_db_subnet_group(self, **kw):
        return {}

    def do_create_security_group(self, **kw):
        return {"GroupId": "sg-new"}

    def do_describe_security_groups(self, **kw):
        return {"SecurityGroups": [{"GroupId": "sg-existing", "GroupName": "dw-db-sg-7"}]}

    def do_authorize_security_group_ingress(self, **kw):
        return {}

    def do_revoke_security_group_ingress(self, **kw):
        return {}

    # Express 서비스 조회 - 작업 보안그룹은 sg-task 하나
    def do_describe_express_gateway_service(self, **kw):
        return {"service": {"activeConfigurations": [{"networkConfiguration": {"securityGroups": ["sg-task"]}}]}}

    def do_create_secret(self, **kw):
        self.aws.secret_value=kw["SecretString"]
        return {"ARN": "arn:aws:secretsmanager:ap-northeast-2:1:secret:new"}

    def do_describe_secret(self, **kw):
        return {"ARN": "arn:aws:secretsmanager:ap-northeast-2:1:secret:existing"}

    def do_get_secret_value(self, **kw):
        if self.aws.secret_value is None:
            self.aws.secret_value=json.dumps({"username": "appuser", "password": self.aws.existing_secret_password})
        return {"SecretString": self.aws.secret_value}

    def do_put_secret_value(self, **kw):
        self.aws.secret_value=kw["SecretString"]
        return {}

    def do_create_db_instance(self, **kw):
        return {"DBInstance": {"DBInstanceIdentifier": kw["DBInstanceIdentifier"]}}

    def do_describe_db_instances(self, **kw):
        item=self.aws.statuses.pop(0) if len(self.aws.statuses) > 1 else self.aws.statuses[0]
        if isinstance(item, Exception):
            raise item
        return {"DBInstances": [item]}


# 멈춤·복원·삭제까지 흉내 내는 상태 가진 가짜 세션 (스냅샷·인스턴스 상태를 들고 있다)
class Life_Aws(Fake_Aws):

    def __init__(self, instance="available", snapshot_polls=2, snapshot_final="available", delete_polls=2, restore_polls=1, **kw):
        super().__init__(**kw)
        self.instance={"DBInstanceStatus": "available", "Endpoint": {"Address": "old.rds", "Port": 5432}} if instance == "available" else None
        if instance == "deleting":
            self.instance={"DBInstanceStatus": "deleting"}
        self.snapshot_polls=snapshot_polls
        self.snapshot_final=snapshot_final
        self.delete_polls=delete_polls
        self.restore_polls=restore_polls
        self.restore_host="new.rds"
        self.snapshots={}
        self.status_at_delete=None
        self.sg_failures=[]
        self.sng_failures=[]
        self.snapshot_delete_fail=set()
        self.page_size=2

    def client(self, name):
        return Life_Client(self, name)

    def add_snapshot(self, *ids):
        for i in ids:
            self.snapshots[i]={"polls": 0, "final": "available"}


class Life_Client(Fake_Client):

    def do_create_db_snapshot(self, **kw):
        if self.aws.instance is None:
            raise client_error("DBInstanceNotFound")
        self.aws.snapshots[kw["DBSnapshotIdentifier"]]={"polls": self.aws.snapshot_polls, "final": self.aws.snapshot_final}
        return {}

    def do_describe_db_snapshots(self, **kw):
        if "DBSnapshotIdentifier" in kw:
            snap=self.aws.snapshots.get(kw["DBSnapshotIdentifier"])
            if snap is None:
                raise client_error("DBSnapshotNotFound")
            status="creating" if snap["polls"] > 0 else snap["final"]
            snap["polls"]=max(0, snap["polls"] - 1)
            return {"DBSnapshots": [{"DBSnapshotIdentifier": kw["DBSnapshotIdentifier"], "Status": status}]}
        ids=sorted(self.aws.snapshots)
        start=int(kw.get("Marker") or 0)
        page=ids[start:start + self.aws.page_size]
        out={"DBSnapshots": [{"DBSnapshotIdentifier": i, "Status": "available"} for i in page]}
        if start + self.aws.page_size < len(ids):
            out["Marker"]=str(start + self.aws.page_size)
        return out

    def do_delete_db_snapshot(self, **kw):
        if kw["DBSnapshotIdentifier"] in self.aws.snapshot_delete_fail:
            raise client_error("InvalidDBSnapshotState")
        self.aws.snapshots.pop(kw["DBSnapshotIdentifier"])
        return {}

    def do_delete_db_instance(self, **kw):
        self.aws.status_at_delete={i: s["final"] if s["polls"] == 0 else "creating" for i, s in self.aws.snapshots.items()}
        if not kw["SkipFinalSnapshot"]:
            self.aws.snapshots[kw["FinalDBSnapshotIdentifier"]]={"polls": 0, "final": "available"}
        self.aws.instance={"DBInstanceStatus": "deleting"}
        return {}

    def do_restore_db_instance_from_db_snapshot(self, **kw):
        if self.aws.instance is not None:
            raise client_error("DBInstanceAlreadyExists")
        self.aws.instance={"DBInstanceStatus": "creating", "restoring": self.aws.restore_polls}
        return {}

    def do_describe_db_instances(self, **kw):
        inst=self.aws.instance
        if inst is None:
            raise client_error("DBInstanceNotFound")
        if inst["DBInstanceStatus"] == "deleting":
            if self.aws.delete_polls <= 0:
                self.aws.instance=None
                raise client_error("DBInstanceNotFound")
            self.aws.delete_polls-=1
        if inst["DBInstanceStatus"] == "creating":
            if inst["restoring"] <= 0:
                self.aws.instance={"DBInstanceStatus": "available", "Endpoint": {"Address": self.aws.restore_host, "Port": 5432}}
                return {"DBInstances": [self.aws.instance]}
            inst["restoring"]-=1
        return {"DBInstances": [{k: v for k, v in inst.items() if k != "restoring"}]}

    def do_delete_security_group(self, **kw):
        if self.aws.sg_failures:
            raise self.aws.sg_failures.pop(0)
        return {}

    def do_delete_db_subnet_group(self, **kw):
        if self.aws.sng_failures:
            raise self.aws.sng_failures.pop(0)
        return {}

    def do_delete_secret(self, **kw):
        return {}


# 호출 이름으로 기록을 찾는다
def calls_of(aws:Fake_Aws, method:str) -> list[dict]:
    return [kw for _, m, kw in aws.calls if m == method]


# 진행 문구 수집
def collector() -> tuple[list[str], object]:
    messages=[]
    return messages, messages.append


# 시계를 흉내 내는 가짜 time - sleep 이 시계를 앞으로 보낸다
class Fake_Time:

    def __init__(self):
        self.now=0.0
        self.sleeps=[]

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now+=seconds


# ---- 태그 API 까지 흉내 내는 세계 (정리·작업 종료 스크립트 시험용) ----

# 태그 API 가 쓰는 자원 종류 글자 - ARN 에 들어 있는 서비스:종류 (rds:db, secretsmanager:secret, ec2:security-group ...)
def type_of_arn(arn:str) -> str:
    parts=arn.split(":", 5)
    return f"{parts[2]}:{parts[5].split(':')[0].split('/')[0]}"


# 계정에 있는 자원 목록(arn, tags)과 호출 기록을 가진 가짜 세션 - 태그·종류 필터를 지켜서 돌려주고, 지우기 호출은 모두 기록한다
# fail: {(메서드, 인자 값 하나): 던질 오류(또는 오류 목록)} - 호출 인자 값 중 하나가 맞으면 던진다
class World_Aws:

    def __init__(self, items, fail=None, instance_polls=1, group_names=None):
        self.items=items
        # 보안그룹 id -> 이름 (describe_security_groups 가 돌려준다). 없는 id 는 InvalidGroup.NotFound
        self.group_names=group_names or {}
        self.fail=fail or {}
        self.calls=[]
        self.instance_polls=instance_polls
        self.deleting={}

    def client(self, name):
        return World_Client(self, name)

    def deletes(self) -> list[tuple[str, str]]:
        return [(method, next(iter(kw.values()))) for _, method, kw in self.calls if method.startswith("delete_")]


class World_Client:

    def __init__(self, world:World_Aws, service:str):
        self.world=world
        self.service=service

    def get_paginator(self, name):
        assert self.service == "resourcegroupstaggingapi" and name == "get_resources"
        world=self.world

        class Paginator:
            def paginate(self, TagFilters, ResourceTypeFilters):
                world.calls.append(("resourcegroupstaggingapi", "get_resources", {"TagFilters": TagFilters, "ResourceTypeFilters": ResourceTypeFilters}))
                found=[]
                for item in world.items:
                    if all(item["tags"].get(f["Key"]) in f["Values"] for f in TagFilters) and type_of_arn(item["arn"]) in ResourceTypeFilters:
                        found.append({"ResourceARN": item["arn"]})
                return [{"ResourceTagMappingList": found}]

        return Paginator()

    def describe_db_instances(self, DBInstanceIdentifier):
        self.world.calls.append((self.service, "describe_db_instances", {"DBInstanceIdentifier": DBInstanceIdentifier}))
        left=self.world.deleting.get(DBInstanceIdentifier)
        if left is None:
            raise client_error("DBInstanceNotFound")
        if left <= 0:
            raise client_error("DBInstanceNotFound")
        self.world.deleting[DBInstanceIdentifier]=left - 1
        return {"DBInstances": [{"DBInstanceIdentifier": DBInstanceIdentifier, "DBInstanceStatus": "deleting"}]}

    def describe_security_groups(self, GroupIds):
        self.world.calls.append((self.service, "describe_security_groups", {"GroupIds": GroupIds}))
        if GroupIds[0] not in self.world.group_names:
            raise client_error("InvalidGroup.NotFound")
        return {"SecurityGroups": [{"GroupId": GroupIds[0], "GroupName": self.world.group_names[GroupIds[0]]}]}

    def __getattr__(self, method):
        def call(**kwargs):
            self.world.calls.append((self.service, method, kwargs))
            for value in kwargs.values():
                error=self.world.fail.get((method, value))
                # 목록이면 호출 순서대로 하나씩 던지고 비면 성공
                if isinstance(error, list):
                    error=error.pop(0) if error else None
                if error is not None:
                    raise error
            if method == "delete_db_instance":
                self.world.deleting[kwargs["DBInstanceIdentifier"]]=self.world.instance_polls
            return {}
        return call
