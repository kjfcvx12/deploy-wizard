import threading
from collections import deque
from dataclasses import dataclass

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from shared.masking import mask_text
from shared.settings import settings

from features.accounts.services import Aws_Account_Service

# 원격 빌더의 작업 상태와 S3 저장소 (jobs/<job_id>/ 아래 객체만 만진다)
# 인스턴스가 올리는 로그·결과는 믿지 않는 입력이다 - 줄 길이·전체 크기를 서버가 다시 제한하고 마스킹한다

LOG_MAX_BYTES=2*1024*1024
LINE_MAX_CHARS=2000
PENDING_MAX_BYTES=16*1024
READ_MAX_BYTES=4*1024*1024
PRESIGN_SECONDS=3600
NOT_FOUND_CODES=("NoSuchKey", "404", "NotFound")


# 작업 하나의 상태 - 배포(d_id) 하나가 작업 하나를 갖는다
@dataclass
class Builder_Job:
    d_id:int
    job_id:str
    session:boto3.Session
    job_session:boto3.Session|None=None
    instance_id:str|None=None
    step:int=0
    started_at:float=0.0
    launched:bool=False
    stopped:bool=False


# 진행 중인 작업 - d_id 로 찾는다
JOBS:dict[int, Builder_Job]={}
JOBS_LOCK=threading.Lock()


# 로그 읽기 상태 - 새 바이트를 받아 줄로 쪼개고, 마스킹·길이 제한 뒤 최근 2 MB 만 보관한다
class Log_Tail:

    # 로그 읽기 준비 - 가릴 비밀 값을 받고 읽은 위치·보관 줄을 비운다
    def __init__(self, secrets=()):
        self.secrets=[secret for secret in secrets if secret]
        self.offset=0
        self.pending=b""
        self.skipping=False
        self.lines=deque()
        self.size=0

    # 한 줄 정리 - 마스킹 뒤 2000자로 자른다
    @staticmethod
    def tail_clean(raw:bytes) -> str:
        return mask_text(raw.decode("utf-8", "replace").rstrip("\r"))[:LINE_MAX_CHARS]

    # 줄 하나를 보관하고 2 MB 를 넘는 앞쪽은 버린다 (빈 줄은 로컬 빌더처럼 건너뛴다). 알려진 비밀 값은 먼저 가린다
    def tail_add(self, raw:bytes) -> str|None:
        for secret in self.secrets:
            raw=raw.replace(secret.encode("utf-8"), b"***")
        line=self.tail_clean(raw)
        if not line:
            return None

        cost=len(line.encode("utf-8"))+1
        self.lines.append((line, cost))
        self.size+=cost
        while self.size>LOG_MAX_BYTES and len(self.lines)>1:
            self.size-=self.lines.popleft()[1]

        return line

    # 새 바이트를 먹이고 완성된 줄들을 돌려준다 - 개행 없는 거대한 줄은 한 줄로 자르고 개행까지 버린다
    def tail_feed(self, data:bytes) -> list[str]:
        self.offset+=len(data)
        out=[]
        buf=self.pending+data
        self.pending=b""

        if self.skipping:
            if b"\n" not in buf:
                return out
            buf=buf.split(b"\n", 1)[1]
            self.skipping=False

        parts=buf.split(b"\n")
        self.pending=parts.pop()
        for raw in parts:
            line=self.tail_add(raw)
            if line is not None: out.append(line)

        if len(self.pending)>PENDING_MAX_BYTES:
            line=self.tail_add(self.pending)
            if line is not None: out.append(line)
            self.pending=b""
            self.skipping=True

        return out

    # 개행 없이 끝난 마지막 줄을 내보낸다
    def tail_finish(self) -> list[str]:
        raw=self.pending
        self.pending=b""
        line=self.tail_add(raw) if raw and not self.skipping else None
        return [line] if line is not None else []

    # 처음부터 다시 읽은 전체 로그로 보관분을 바꾼다 (보여 주지는 않는다)
    def tail_restart(self, data:bytes) -> None:
        self.__init__(self.secrets)
        self.tail_feed(data)
        self.tail_finish()

    # 보관한 로그 전체
    def tail_output(self) -> str:
        return "\n".join(line for line, _ in self.lines)

    # 보관한 로그의 마지막 max_chars 자
    def tail_text(self, max_chars:int) -> str:
        return self.tail_output()[-max_chars:]


# 작업 객체 저장소 - 서버 쪽 S3 접근은 모두 작업 역할 세션으로 한다
class Builder_Store:

    # 이 작업의 키인지 확인 (다른 작업·다른 접두사는 못 만진다)
    @staticmethod
    def store_check(job:Builder_Job, key:str) -> None:
        prefix=f"jobs/{job.job_id}/"
        if not key.startswith(prefix) or ".." in key:
            raise ValueError("빌더 작업 밖의 저장소 키는 쓸 수 없어요")

    # 작업 역할 세션을 새로 받는다 - 단계를 낼 때마다 불러 서명 주소가 1시간 이상 살게 한다
    @staticmethod
    def store_assume(job:Builder_Job) -> None:
        job.job_session=Aws_Account_Service.services_aws_account_builder_job_session(job.session, settings.builder_job_role_arn)

    # 객체 하나 지우기 - 이 작업의 키만 (없어도 오류 아님)
    @staticmethod
    def store_delete(job:Builder_Job, key:str) -> None:
        Builder_Store.store_check(job, key)
        Builder_Store.store_client(job).delete_object(Bucket=settings.builder_bucket, Key=key)

    # 서명 주소를 만드는 S3 클라이언트 - 리전 주소 + SigV4
    @staticmethod
    def store_client(job:Builder_Job):
        if job.job_session is None:
            raise ValueError("빌더 작업 세션이 아직 없어요")
        # 리전 주소를 직접 준다 - 안 주면 서명 주소가 전역 주소(s3.amazonaws.com)로 만들어져 400 (리전이 틀림) 이 난다 (2026-12-20 실제 시험)
        region=getattr(job.job_session, "region_name", None) or settings.aws_region
        return job.job_session.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                                      config=Config(signature_version="s3v4", s3={"addressing_style":"virtual"}))

    # 객체 쓰기 (bytes 나 파일 객체)
    @staticmethod
    def store_put(job:Builder_Job, key:str, data) -> None:
        Builder_Store.store_check(job, key)
        Builder_Store.store_client(job).put_object(Bucket=settings.builder_bucket, Key=key, Body=data)

    # 객체 읽기 - 없으면 None, offset 이 끝이면 빈 값. 권한 오류(403)는 "없음"으로 덮지 않고 그대로 올린다
    @staticmethod
    def store_get(job:Builder_Job, key:str, offset:int=0) -> bytes|None:
        Builder_Store.store_check(job, key)
        params={"Bucket":settings.builder_bucket, "Key":key}
        if offset>0:
            params["Range"]=f"bytes={offset}-"

        try:
            body=Builder_Store.store_client(job).get_object(**params)["Body"]
        except ClientError as e:
            code=str(e.response.get("Error", {}).get("Code", ""))
            if code in NOT_FOUND_CODES: return None
            if code=="InvalidRange": return b""
            raise

        return body.read(READ_MAX_BYTES)

    # 인스턴스가 쓸 서명 주소 (GET 또는 PUT, 3600초)
    @staticmethod
    def store_presign(job:Builder_Job, key:str, method:str) -> str:
        Builder_Store.store_check(job, key)
        if method not in ("GET", "PUT"):
            raise ValueError("서명 주소는 GET 이나 PUT 만 만들어요")

        client_method="get_object" if method=="GET" else "put_object"
        return Builder_Store.store_client(job).generate_presigned_url(
            client_method, Params={"Bucket":settings.builder_bucket, "Key":key}, ExpiresIn=PRESIGN_SECONDS)

    # 이 작업의 객체를 모두 지운다 (jobs/<job_id>/ 아래만)
    @staticmethod
    def store_clear(job:Builder_Job) -> None:
        client=Builder_Store.store_client(job)
        prefix=f"jobs/{job.job_id}/"
        token=None
        while True:
            params={"Bucket":settings.builder_bucket, "Prefix":prefix}
            if token: params["ContinuationToken"]=token
            page=client.list_objects_v2(**params)
            keys=[item["Key"] for item in page.get("Contents", []) if item["Key"].startswith(prefix)]
            for start in range(0, len(keys), 1000):
                client.delete_objects(Bucket=settings.builder_bucket,
                                      Delete={"Objects":[{"Key":key} for key in keys[start:start+1000]], "Quiet":True})
            token=page.get("NextContinuationToken") if page.get("IsTruncated") else None
            if not token:
                return
