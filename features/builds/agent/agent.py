# 원격 빌더 에이전트 - 빌드용 임시 인스턴스 안에서 도는 프로그램. 표준 라이브러리만 쓴다 (서버 패키지 없음)
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path, PurePosixPath

IMAGE_CONFIG_FORMAT='{"User":{{json .Config.User}},"Entrypoint":{{json .Config.Entrypoint}},"Cmd":{{json .Config.Cmd}}}'
LOG_MAX_BYTES=2*1024*1024
LINE_MAX_CHARS=2000
CONTEXT_MAX_BYTES=300*1024*1024
POLL_SECONDS=3
PUT_TRIES=3


# 로그 올리기 - 줄을 모아 두었다가 3초마다 덮어써 올린다 (마지막 2 MB 만)
class Log_Uploader:

    # 로그 올리기 준비 - 주소·가릴 비밀 값·올리는 간격을 받고 줄 보관함을 만든다
    def __init__(self, http, url, secrets=(), interval=POLL_SECONDS):
        self.http=http
        self.url=url
        self.secrets=[s for s in secrets if s]
        self.interval=interval
        self.lines=deque()
        self.size=0
        self.dirty=False
        self.lock=threading.Lock()
        self.put_lock=threading.Lock()
        self.stop_event=threading.Event()
        self.thread=None

    # 한 줄 더하기 - 비밀 값을 가리고 2000자로 자르고 2 MB 를 넘는 앞부분은 버린다
    def log_add(self, line):
        for secret in self.secrets: line=line.replace(secret, "***")
        data=(line[:LINE_MAX_CHARS]+"\n").encode("utf-8", "replace")
        with self.lock:
            self.lines.append(data)
            self.size+=len(data)
            self.dirty=True
            while self.size-len(self.lines[0])>=LOG_MAX_BYTES: self.size-=len(self.lines.popleft())

    # 지금까지의 로그를 올린다 - 바뀐 게 없으면 건너뛴다 (force 면 그래도 올림)
    def log_flush(self, force=False):
        with self.put_lock:
            with self.lock:
                if not (self.dirty or force): return True
                data=b"".join(self.lines)[-LOG_MAX_BYTES:]
                self.dirty=False
            try:
                self.http.put(self.url, data)
                return True
            except Exception:
                self.dirty=True
                return False

    # 주기 올리기 스레드 본문
    def log_loop(self):
        while not self.stop_event.wait(self.interval): self.log_flush()

    # 주기 올리기를 시작한다
    def log_start(self):
        self.thread=threading.Thread(target=self.log_loop, daemon=True)
        self.thread.start()

    # 스레드를 멈추고 마지막으로 한 번 더 올린다
    def log_stop(self):
        self.stop_event.set()
        if self.thread: self.thread.join()
        for _ in range(PUT_TRIES):
            if self.log_flush(force=True): return


# 에이전트 - 단계 파일을 차례로 받아 실행하고 결과를 올린다
class Agent:

    # 에이전트 준비 - 주소를 읽고 쓰는 도구·명령 실행기·작업 폴더와 시계(시험에서 바꾼다)를 받는다
    def __init__(self, http, run, workdir, sleep=time.sleep, now=time.time, interval=POLL_SECONDS):
        self.http=http
        self.run=run
        self.workdir=Path(workdir)
        self.sleep=sleep
        self.now=now
        self.interval=interval

    # 결과 객체 모양
    @staticmethod
    def agent_result(ok, exit_code, message, config=None):
        return {"ok":ok, "exit_code":exit_code, "message":message, "config":config}

    # 인자로 쓰는 값이 문자열이고 옵션처럼 - 로 시작하지 않는지
    @staticmethod
    def agent_arg_ok(*values):
        return all(isinstance(v, str) and v and not v.startswith("-") for v in values)

    # 다음 단계 객체를 기다린다 - 없으면(404) 3초 뒤 다시, 기한이 지나면 None
    def agent_wait_step(self, url, deadline):
        while True:
            try: data=self.http.get(url)
            except Exception: data=None
            if data is not None: return json.loads(data.decode("utf-8"))
            if self.now()>=deadline: return None
            self.sleep(self.interval)

    # 결과 객체를 올린다 (몇 번 다시 시도)
    def agent_put_result(self, url, result):
        for _ in range(PUT_TRIES):
            try:
                self.http.put(url, json.dumps(result, ensure_ascii=False).encode("utf-8"))
                return
            except Exception:
                self.sleep(self.interval)

    # 메인 루프 - step-1 부터 받아 실행하다 stop 이나 올리기 단계가 끝나면 0, 기한이 지나면 3, 이어갈 수 없으면 1
    def agent_main(self, first_step_url, deadline_minutes):
        deadline=self.now()+deadline_minutes*60
        self.workdir.mkdir(parents=True, exist_ok=True)
        url=first_step_url
        while True:
            try: step=self.agent_wait_step(url, deadline)
            except ValueError: return 1
            if step is None: return 3
            if not isinstance(step, dict): return 1
            if step.get("kind")=="stop": return 0
            result=self.agent_run_step(step)
            if step.get("result_url"): self.agent_put_result(step["result_url"], result)
            # 올리기가 마지막 단계다 - 결과가 어떻든 여기서 끝내야 시작 스크립트의 shutdown 이 돈다 (서버의 끄기가 실패해도)
            if step.get("kind")=="push": return 0
            url=step.get("next_url")
            if not url: return 1

    # 단계 하나 실행 - 로그를 주기로 올리고, 끝나면 마지막으로 올린 뒤 결과를 돌려준다
    def agent_run_step(self, step):
        log=Log_Uploader(self.http, step.get("log_url") or "", [step.get("password")], self.interval)
        handlers={"build":self.agent_build, "inspect":self.agent_inspect, "push":self.agent_push}
        handler=handlers.get(step.get("kind"))
        if step.get("log_url"): log.log_start()
        try:
            if handler is None: result=self.agent_result(False, 1, "알 수 없는 단계 종류다")
            else: result=handler(step, log)
        except Exception as e:
            log.log_add(f"에이전트 오류: {e}")
            result=self.agent_result(False, 1, f"에이전트 오류: {str(e)[:200]}")
        if step.get("log_url"): log.log_stop()
        return result

    # 명령 하나 실행 - 명령과 출력을 로그에 남기고 종료 코드를 돌려준다
    def agent_exec(self, args, cwd, timeout, log, stdin_text=None, env=None, collect=None):
        log.log_add("$ "+" ".join(args))

        # 출력 줄 하나 - 로그에 남기고 모아 둘 곳이 있으면 거기에도 담는다
        def on_line(line):
            log.log_add(line)
            if collect is not None: collect.append(line)
        return self.run(args, cwd=cwd, timeout=timeout, on_line=on_line, stdin_text=stdin_text, env=env)

    # 빌드 폴더 tar 를 푼다 - 일반 파일·폴더만, 하나라도 위험하면 아무것도 풀지 않고 이유(한국어)를 돌려준다
    def agent_extract(self, data, dest):
        try: tar=tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
        except tarfile.TarError: return "빌드 폴더(tar)를 열 수 없다"
        with tar:
            root=os.path.realpath(dest)
            members=tar.getmembers()
            total=0
            for m in members:
                parts=PurePosixPath(m.name).parts
                try: inside=os.path.commonpath([root, os.path.realpath(os.path.join(root, *parts))])==root
                except ValueError: inside=False
                if not (m.isfile() or m.isdir()) or m.name.startswith("/") or ".." in parts or not inside:
                    return "빌드 폴더에 풀 수 없는 항목이 있다: "+m.name[:100]
                total+=m.size if m.isfile() else 0
            if total>CONTEXT_MAX_BYTES: return "빌드 폴더가 300 MB 를 넘는다"
            Path(root).mkdir(parents=True, exist_ok=True)
            for m in members:
                target=Path(root, *PurePosixPath(m.name).parts)
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as src, open(target, "wb") as out: shutil.copyfileobj(src, out)
                os.chmod(target, (m.mode & 0o777)|0o600)
        return None

    # 빌드 단계 - 빌드 폴더를 받아 풀고 docker build
    def agent_build(self, step, log):
        tag=step.get("tag")
        dockerfile=step.get("dockerfile")
        if dockerfile not in ("Dockerfile", "Dockerfile.dw") or not self.agent_arg_ok(tag):
            return self.agent_result(False, 1, "빌드 단계 값이 올바르지 않다")
        data=self.http.get(step.get("context_url") or "")
        if data is None: return self.agent_result(False, 1, "빌드 폴더를 받지 못했다")
        context=self.workdir/"context"
        shutil.rmtree(context, ignore_errors=True)
        error=self.agent_extract(data, context)
        if error:
            log.log_add(error)
            return self.agent_result(False, 1, error)
        args=["docker", "build", "--platform", "linux/amd64", "--progress", "plain", "-f", dockerfile, "-t", tag, "."]
        code=self.agent_exec(args, context, int(step.get("timeout") or 1800), log)
        if code==124: return self.agent_result(False, code, "빌드가 제한 시간을 넘겼다")
        if code!=0: return self.agent_result(False, code, f"빌드 실패 (종료 코드 {code})")
        return self.agent_result(True, 0, "빌드 완료")

    # 이미지 설정 단계 - docker image inspect 출력의 { 로 시작하는 마지막 줄이 config
    def agent_inspect(self, step, log):
        tag=step.get("tag")
        if not self.agent_arg_ok(tag): return self.agent_result(False, 1, "이미지 이름이 올바르지 않다")
        lines=[]
        code=self.agent_exec(["docker", "image", "inspect", "--format", IMAGE_CONFIG_FORMAT, tag], self.workdir, 60, log, collect=lines)
        if code!=0: return self.agent_result(False, code, f"이미지 설정을 읽지 못했다 (종료 코드 {code})")
        line=next((x for x in reversed(lines) if x.startswith("{")), None)
        try: config=json.loads(line) if line else None
        except ValueError: config=None
        if not isinstance(config, dict): return self.agent_result(False, 1, "이미지 설정 출력을 읽지 못했다")
        return self.agent_result(True, 0, "이미지 설정 확인", config)

    # 올리기 단계 - 임시 DOCKER_CONFIG 에서 login(비밀번호는 stdin) -> tag -> push, 끝나면 폴더를 지운다
    def agent_push(self, step, log):
        tag, image_uri, registry, username, password=[step.get(k) for k in ("tag", "image_uri", "registry", "username", "password")]
        if not self.agent_arg_ok(tag, image_uri, registry, username) or not password:
            return self.agent_result(False, 1, "올리기 단계 값이 올바르지 않다")
        timeout=int(step.get("timeout") or 900)
        config_dir=tempfile.mkdtemp(prefix="dw-docker-", dir=str(self.workdir))
        env={"DOCKER_CONFIG":config_dir}
        commands=[("로그인", ["docker", "login", "--username", username, "--password-stdin", registry], password),
                  ("태그", ["docker", "tag", tag, image_uri], None),
                  ("올리기", ["docker", "push", image_uri], None)]
        try:
            for name, args, stdin_text in commands:
                code=self.agent_exec(args, self.workdir, timeout, log, stdin_text=stdin_text, env=env)
                if code!=0: return self.agent_result(False, code, f"이미지 {name} 실패 (종료 코드 {code})")
            return self.agent_result(True, 0, "이미지 올리기 완료")
        finally:
            shutil.rmtree(config_dir, ignore_errors=True)


# urllib 로 서명 주소를 읽고 쓴다 - 없는 객체(404, 권한 없는 목록이면 403)는 None
class Http_Urllib:

    # 객체 읽기
    def get(self, url):
        try:
            with urllib.request.urlopen(url, timeout=30) as response: return response.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404): return None
            raise

    # 객체 쓰기
    def put(self, url, data):
        request=urllib.request.Request(url, data=data, method="PUT")
        with urllib.request.urlopen(request, timeout=60) as response: response.read()


# subprocess 로 명령을 돌린다 - 출력 줄마다 on_line, 시간 초과는 124, 실행 파일이 없으면 127
def agent_run_process(args, cwd=None, timeout=1800, on_line=None, stdin_text=None, env=None):
    merged=dict(os.environ)
    merged.update(env or {})
    try:
        proc=subprocess.Popen(args, cwd=cwd, env=merged, stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        if on_line: on_line(f"실행하지 못했다: {e}")
        return 127
    timed_out=[]

    # 제한 시간이 지나면 프로세스를 죽이고 시간 초과로 적는다
    def kill():
        timed_out.append(True)
        proc.kill()
    timer=threading.Timer(timeout, kill)
    timer.start()
    try:
        if stdin_text is not None:
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError: pass
        for line in proc.stdout:
            if on_line: on_line(line.rstrip("\r\n"))
        proc.wait()
    finally:
        timer.cancel()
    return 124 if timed_out else proc.returncode


# 진입점 - python3 agent.py <step1_url> (기한 분은 환경변수 DW_DEADLINE_MIN)
def main():
    if len(sys.argv)<2: return 2
    agent=Agent(Http_Urllib(), agent_run_process, Path(os.environ.get("DW_WORKDIR", "/var/tmp/dw-agent")))
    return agent.agent_main(sys.argv[1], int(os.environ.get("DW_DEADLINE_MIN", "90")))


if __name__=="__main__":
    sys.exit(main())
