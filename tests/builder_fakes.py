import os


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
