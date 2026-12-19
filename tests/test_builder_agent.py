import io
import json
import os
import tarfile

import pytest

from builder_fakes import Memory_Http, Fake_Clock, fake_run
from features.builds.agent.agent import Agent

CONFIG_LINE='{"User":"1000","Entrypoint":null,"Cmd":["node","server.js"]}'
LOG_MAX=2*1024*1024


# 단계 객체 하나 - 로그·결과·다음 단계 주소를 함께 담는다
def make_step(n, kind, **extra):
    step={"kind":kind, "log_url":f"mem://jobs/j1/log-{n}.txt", "result_url":f"mem://jobs/j1/result-{n}.json",
          "next_url":f"mem://jobs/j1/step-{n+1}.json"}
    step.update(extra)
    return step


# 단계 객체를 저장소에 넣는다
def put_step(http, n, kind, **extra):
    http.objects[f"jobs/j1/step-{n}.json"]=json.dumps(make_step(n, kind, **extra)).encode()


# tar 바이트를 만든다 - files 는 일반 파일, extra 는 TarInfo 를 직접 넣는다
def make_tar(files, extra=()):
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, content in files.items():
            info=tarfile.TarInfo(name)
            info.size=len(content)
            tar.addfile(info, io.BytesIO(content))
        for info in extra: tar.addfile(info)
    return buf.getvalue()


# 종류만 정한 TarInfo
def make_info(name, kind, linkname=""):
    info=tarfile.TarInfo(name)
    info.type=kind
    info.linkname=linkname
    return info


# 시험용 에이전트 한 벌 (시계는 sleep 이 흘린다)
def make_agent(tmp_path, http, run):
    clock=Fake_Clock()
    return Agent(http, run, tmp_path/"work", sleep=clock.sleep, now=clock.now), clock


# 결과 객체를 읽는다
def result_of(http, n):
    return json.loads(http.objects[f"jobs/j1/result-{n}.json"])


# 빌드 단계 하나와 stop 을 넣은 저장소
def build_http(tar_bytes, **extra):
    http=Memory_Http()
    http.objects["jobs/j1/ctx.tar"]=tar_bytes
    put_step(http, 1, "build", tag="dw-1:abc", dockerfile="Dockerfile", context_url="mem://jobs/j1/ctx.tar", timeout=900, **extra)
    put_step(http, 2, "stop")
    return http


# 빌드: tar 가 풀리고 정해진 docker build 가 그 폴더에서 돈다
def test_agent_build_ok(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"FROM scratch\n", "app/main.py":b"print(1)\n"}))
    run=fake_run([(("docker", "build"), ["Step 1/2 : FROM scratch", "built ok"], 0)])
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    call=run.calls[0]
    assert call["args"]==["docker", "build", "--platform", "linux/amd64", "--progress", "plain", "-f", "Dockerfile", "-t", "dw-1:abc", "."]
    assert call["cwd"]==tmp_path/"work"/"context" or str(call["cwd"])==str(tmp_path/"work"/"context")
    assert call["cwd_files"]==["Dockerfile", "app"]
    assert call["timeout"]==900
    assert (tmp_path/"work"/"context"/"app"/"main.py").read_bytes()==b"print(1)\n"
    assert result_of(http, 1)["ok"] is True
    assert result_of(http, 1)["exit_code"]==0
    assert b"built ok" in http.objects["jobs/j1/log-1.txt"]


# 빌드 실패: ok false·종료 코드, 그래도 다음 단계를 받는다
def test_agent_build_failure_continues(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"x"}))
    run=fake_run([(("docker", "build"), ["error: boom"], 1)])
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    result=result_of(http, 1)
    assert result["ok"] is False and result["exit_code"]==1
    assert b"error: boom" in http.objects["jobs/j1/log-1.txt"]
    assert http.gets[-1]=="mem://jobs/j1/step-2.json"


# 시간 초과(124)는 시간 초과라고 알린다
def test_agent_build_timeout(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"x"}))
    agent, _=make_agent(tmp_path, http, fake_run([(("docker", "build"), [], 124)]))
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    result=result_of(http, 1)
    assert result["ok"] is False and result["exit_code"]==124
    assert "시간" in result["message"]


# 위험한 tar 멤버가 하나라도 있으면 아무것도 풀지 않고 실패한다
@pytest.mark.parametrize("bad", [
    make_info("../x", tarfile.REGTYPE),
    make_info("/etc/x", tarfile.REGTYPE),
    make_info("a/../../x", tarfile.REGTYPE),
    make_info("link", tarfile.SYMTYPE, "/etc/passwd"),
    make_info("hard", tarfile.LNKTYPE, "Dockerfile"),
    make_info("dev", tarfile.CHRTYPE),
    make_info("fifo", tarfile.FIFOTYPE),
])
def test_agent_build_rejects_unsafe_tar(tmp_path, bad):
    http=build_http(make_tar({"Dockerfile":b"x"}, extra=[bad]))
    run=fake_run()
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    result=result_of(http, 1)
    assert result["ok"] is False
    assert "빌드 폴더" in result["message"]
    assert run.calls==[]
    assert not (tmp_path/"work"/"context"/"Dockerfile").exists()
    assert not (tmp_path/"x").exists() and not (tmp_path/"work"/"x").exists()


# 풀 내용이 없거나 tar 가 아니면 실패한다
def test_agent_build_missing_or_broken_context(tmp_path):
    http=build_http(b"not a tar")
    agent, _=make_agent(tmp_path, http, fake_run())
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert result_of(http, 1)["ok"] is False
    http=build_http(b"")
    del http.objects["jobs/j1/ctx.tar"]
    agent, _=make_agent(tmp_path, http, fake_run())
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert result_of(http, 1)["ok"] is False


# inspect: 출력에서 { 로 시작하는 마지막 줄이 config
def test_agent_inspect_config(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "inspect", tag="dw-1:abc")
    put_step(http, 2, "stop")
    run=fake_run([(("docker", "image", "inspect"), ["WARNING: something", '{"old":1}', CONFIG_LINE, "trailer"], 0)])
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert run.calls[0]["args"]==["docker", "image", "inspect", "--format",
        '{"User":{{json .Config.User}},"Entrypoint":{{json .Config.Entrypoint}},"Cmd":{{json .Config.Cmd}}}', "dw-1:abc"]
    result=result_of(http, 1)
    assert result["ok"] is True
    assert result["config"]=={"User":"1000", "Entrypoint":None, "Cmd":["node", "server.js"]}


# inspect: 출력이 없거나 깨지면 실패
def test_agent_inspect_bad_output(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "inspect", tag="dw-1:abc")
    put_step(http, 2, "stop")
    agent, _=make_agent(tmp_path, http, fake_run([(("docker", "image", "inspect"), ["no json here"], 0)]))
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    result=result_of(http, 1)
    assert result["ok"] is False and result["config"] is None


# push: 비밀번호는 stdin 으로만, login -> tag -> push, 임시 DOCKER_CONFIG 는 지워진다
def test_agent_push_password_only_on_stdin(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "push", tag="dw-1:abc", image_uri="123.dkr.ecr.ap-northeast-2.amazonaws.com/dw:abc",
             registry="123.dkr.ecr.ap-northeast-2.amazonaws.com", username="AWS", password="s3cret-pw")
    put_step(http, 2, "stop")
    run=fake_run([(("docker", "login"), ["Login Succeeded", "debug s3cret-pw echoed"], 0)])
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    login, tag, push=[call["args"] for call in run.calls]
    assert login==["docker", "login", "--username", "AWS", "--password-stdin", "123.dkr.ecr.ap-northeast-2.amazonaws.com"]
    assert tag==["docker", "tag", "dw-1:abc", "123.dkr.ecr.ap-northeast-2.amazonaws.com/dw:abc"]
    assert push==["docker", "push", "123.dkr.ecr.ap-northeast-2.amazonaws.com/dw:abc"]
    assert run.calls[0]["stdin_text"]=="s3cret-pw"
    assert all(call["stdin_text"] is None for call in run.calls[1:])
    assert all("s3cret-pw" not in arg for call in run.calls for arg in call["args"])
    config_dirs={call["env"]["DOCKER_CONFIG"] for call in run.calls}
    assert len(config_dirs)==1
    assert all(call["config_dir_existed"] for call in run.calls)
    assert not os.path.exists(config_dirs.pop())
    assert b"s3cret-pw" not in http.objects["jobs/j1/log-1.txt"]
    assert b"s3cret-pw" not in http.objects["jobs/j1/result-1.json"]
    assert result_of(http, 1)["ok"] is True


# push: 로그인이 실패하면 거기서 멈추고 임시 폴더는 그래도 지운다
def test_agent_push_login_fails(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "push", tag="dw-1:abc", image_uri="r/dw:abc", registry="r", username="AWS", password="s3cret-pw")
    put_step(http, 2, "stop")
    run=fake_run([(("docker", "login"), ["denied"], 1)])
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert len(run.calls)==1
    assert result_of(http, 1)["ok"] is False
    assert not os.path.exists(run.calls[0]["env"]["DOCKER_CONFIG"])
    assert b"s3cret-pw" not in http.objects["jobs/j1/result-1.json"]


# stop 에서 0 으로 끝난다
def test_agent_stop_exits_zero(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "stop")
    run=fake_run()
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert run.calls==[]


# 다음 단계가 안 오고 기한이 지나면 3 으로 끝난다 (404 는 3초마다 다시 본다)
def test_agent_deadline_exits_three(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"x"}))
    del http.objects["jobs/j1/step-2.json"]
    agent, clock=make_agent(tmp_path, http, fake_run())
    start=clock.now()
    assert agent.agent_main("mem://jobs/j1/step-1.json", 1)==3
    assert result_of(http, 1)["ok"] is True
    waits=[url for url in http.gets if url.endswith("step-2.json")]
    assert 15<=len(waits)<=25
    assert clock.now()-start>=60


# 로그가 2 MB 를 넘으면 마지막 2 MB 만 올린다
def test_agent_log_keeps_last_2mb(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"x"}))
    lines=[("%05d "%i)+"x"*994 for i in range(3000)]
    agent, _=make_agent(tmp_path, http, fake_run([(("docker", "build"), lines, 0)]))
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    log=http.objects["jobs/j1/log-1.txt"]
    assert len(log)==LOG_MAX
    assert log.endswith(lines[-1].encode()+b"\n")
    assert lines[0].encode() not in log


# 너무 긴 한 줄은 2000자에서 자른다
def test_agent_log_line_cap(tmp_path):
    http=build_http(make_tar({"Dockerfile":b"x"}))
    agent, _=make_agent(tmp_path, http, fake_run([(("docker", "build"), ["y"*5000], 0)]))
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    longest=max(len(line) for line in http.objects["jobs/j1/log-1.txt"].decode().splitlines())
    assert longest==2000


# 주기 올리기: 실행 중에도 flush 로 올라가고, 바뀐 게 없으면 다시 올리지 않는다
def test_agent_log_periodic_flush(tmp_path):
    from features.builds.agent.agent import Log_Uploader
    http=Memory_Http()
    log=Log_Uploader(http, "mem://jobs/j1/log-1.txt")
    log.log_add("one")
    assert log.log_flush() is True
    assert http.objects["jobs/j1/log-1.txt"]==b"one\n"
    count=len(http.puts)
    log.log_flush()
    assert len(http.puts)==count
    log.log_add("two")
    log.log_flush()
    assert http.objects["jobs/j1/log-1.txt"]==b"one\ntwo\n"
    log.log_stop()


# 모르는 단계 종류는 실패로 알리고 다음으로 간다
def test_agent_unknown_kind(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "format-disk")
    put_step(http, 2, "stop")
    run=fake_run()
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert result_of(http, 1)["ok"] is False
    assert run.calls==[]


# 단계 안의 값이 - 로 시작하면(옵션 끼워넣기) 실행하지 않는다
def test_agent_rejects_option_like_tag(tmp_path):
    http=Memory_Http()
    put_step(http, 1, "inspect", tag="--privileged")
    put_step(http, 2, "stop")
    run=fake_run()
    agent, _=make_agent(tmp_path, http, run)
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert result_of(http, 1)["ok"] is False
    assert run.calls==[]


# push 단계 뒤에는 stop 을 기다리지 않고 결과만 올린 채 0 으로 끝난다 (성공이든 실패든)
@pytest.mark.parametrize("login_code, ok", [(0, True), (1, False)])
def test_agent_push_ends_loop_with_zero(tmp_path, login_code, ok):
    http=Memory_Http()
    put_step(http, 1, "push", tag="dw-1:abc", image_uri="r/dw:abc", registry="r", username="AWS", password="s3cret-pw")
    run=fake_run([(("docker", "login"), ["x"], login_code)])
    agent, clock=make_agent(tmp_path, http, run)
    start=clock.now()
    assert agent.agent_main("mem://jobs/j1/step-1.json", 50)==0
    assert result_of(http, 1)["ok"] is ok
    assert clock.now()==start
    assert "jobs/j1/step-2.json" not in http.gets and "mem://jobs/j1/step-2.json" not in http.gets
