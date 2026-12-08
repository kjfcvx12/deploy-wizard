import os
import re
import json
import fnmatch
from pathlib import Path
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from features.stacks.scheme import Stack_Front, Stack_Rewrite


# 레포 내용은 믿을 수 없는 입력이다 - 파일 수·크기·찾은 곳의 수를 제한하고 심볼릭 링크는 따라가지 않는다
SCAN_EXTS={".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".html"}
MARKUP_EXTS={".vue", ".svelte", ".html"}
SKIP_DIRS={"node_modules", "dist", "build", "out", ".git", "tests", "__tests__", "e2e", "cypress"}
SKIP_FILES=("*.test.*", "*.spec.*", "vite.config.*", "playwright.config.*", "cypress.config.*")
MAX_FILES=500
MAX_FILE_BYTES=200_000
MAX_HITS=2000
MAX_WARNINGS=50
MAX_NAME_CHARS=100
SCAN_MARKS=("localhost", "127.0.0.1", "VITE_", "REACT_APP_")

# Vite 가 설정 파일을 고르는 순서
VITE_CONFIGS=("vite.config.js", "vite.config.mjs", "vite.config.ts",
              "vite.config.cjs", "vite.config.mts", "vite.config.cts")
OUT_DIRS={"vite": "dist", "cra": "build", "next": "out"}
# 화면 자신의 포트 - vite 는 개발 서버와 preview
DEV_PORTS={"vite": (5173, 4173), "cra": (3000,), "next": (3000,)}
# 번들러가 빌드 때 넣어 주는 변수 이름 앞부분
ENV_PREFIXES={"vite": ("VITE_",), "cra": ("REACT_APP_",), "next": ()}

# 이름 조각이 이러면 API 주소 변수가 아니다
NOT_API_PARTS={"KEY", "SECRET", "TOKEN", "PASSWORD", "ID", "TIMEOUT", "VERSION", "MOCK", "ENABLED", "DEBUG"}
# 이름 조각의 끝이 이래도 비밀값이다 (APIKEY)
NOT_API_ENDINGS=("KEY", "SECRET", "TOKEN")
API_WORDS=("API", "BACKEND", "SERVER")

NOTHING_FOUND="화면이 API를 부르는 곳을 찾지 못했어요"

# 주석·문자열을 가를 때 볼 글자 - \ 는 다음 글자와 묶어 건너뛴다
LEX_RE=re.compile(r"""\\[\s\S]|//|/\*|['"`\n]""")
NOT_NEWLINE_RE=re.compile(r"[^\r\n]")

ADDRESS_RE=re.compile(r"(?<![A-Za-z0-9])http://(?:localhost|127\.0\.0\.1):(\d{1,5})(?!\d)")
# 바꾸지 않고 알리기만 하는 주소 - ws·https, 포트가 글자로 정해지지 않은 http
UNCHANGEABLE_RE=re.compile(r"(?<![A-Za-z0-9])(?:(?:wss?|https)://(?:localhost|127\.0\.0\.1)(?![A-Za-z0-9.\-])(?::(\d{1,5}))?"
                           r"|http://(?:localhost|127\.0\.0\.1):(?!\d))")
LOCAL_URL_RE=re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::(\d{1,5}))?(?![A-Za-z0-9.\-])")
VAR_RE=re.compile(r"\b(?:VITE|REACT_APP)_[A-Za-z0-9_]+\b", re.ASCII)

# 변수 이름 바로 뒤에서 기본값 주소가 시작하는 모양 - 모두 길이를 제한해 긴 한 줄에서도 느려지지 않는다
_URL_QUOTE=r"""["'`](?=(?:https?|wss?)://)"""
DEFAULT_OR_RE=re.compile(r"([^;,{}\n]{0,100}?)(?:\|\||\?\?)\s{0,20}\(?\s{0,20}" + _URL_QUOTE)
DEFAULT_TERNARY_RE=re.compile(r"""["'\]]{0,2}\s{0,20}\?(?![.?])([^;{}\n]{0,100}?):\s{0,20}""" + _URL_QUOTE)
DEFAULT_DESTRUCTURE_RE=re.compile(r"\s{0,20}(?::\s{0,20}[A-Za-z_$][\w$]{0,60}\s{0,20})?=\s{0,20}" + _URL_QUOTE)
# 변수와 || ?? 사이에 이게 있으면 변수는 조건일 뿐이다 (?. 와 ?? 는 지우고 본다)
CONDITION_RE=re.compile(r"&&|\?|==|!=")

# window·globalThis 에서 읽는 값은 실행 중 설정이라 빌드 변수가 아니다 - 이름 바로 앞까지의 접근 경로
RUNTIME_READ_RE=re.compile(r"(?<![\w$.])(?:window|globalThis)(?:\s{1,5}as\s{1,5}[A-Za-z_$][\w$]{0,40}\))?"
                           r"""(?:!?\??\.[A-Za-z_$][\w$]{0,60}|!?(?:\?\.)?\[\s{0,5}["'][\w$]{0,60}["']\s{0,5}\])*"""
                           r"""!?(?:\??\.|(?:\?\.)?\[\s{0,5}["'])$""")
# const { VITE_X } = window.env 형태 - 이름 뒤에서부터 본다
RUNTIME_DESTRUCTURE_RE=re.compile(r"[^{}\n]{0,200}\}\s{0,20}=\s{0,20}\(?(?:window|globalThis)\b")

# 이 줄의 주소는 /api 로 바꾸면 뜻이 달라질 수 있다 (socket.io 의 네임스페이스, URL 의 기준 주소)
RISKY_RE=re.compile(r"(?<![\w$])io\(|\bnew\s{1,5}URL\(")

# 설정 파일에서 볼 키와, 그 키가 있어야 하는 위치 (바깥 키 목록)
CONFIG_KEYS={"base": [], "outDir": ["build"], "port": ["server"]}
CONFIG_KEY_RE=re.compile(r"""(?<![\w$.\-])(["']?)(base|outDir|port)\1(?![\w$])""")
BRACKET_RE=re.compile(r"[{}\[\]()]")
PARENT_KEY_RE=re.compile(r"""[{,]\s*(["']?)([A-Za-z_$][\w$]{0,60})\1\s*:\s*$""")
PATTERN_WORD_RE=re.compile(r"\b(?:const|let|var|import)\s*$")
LITERAL_RE=re.compile(r"""\s*(?:'([^'\\\n]{0,200})'|"([^"\\\n]{0,200})"|`([^`\\\n$]{0,200})`|(\d{1,5}))\s*(?=[,});]|$)""")

OUT_DIR_RE=re.compile(r"[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*")
SCRIPT_PORT_RES=(re.compile(r"(?<!\w)PORT=(\d{1,5})\s+(?:react-scripts|craco|next)\b"),
                 re.compile(r"""\b(?:vite|next)\b[^&|;"'\n]{0,80}?\s(?:--port|-p)(?:=|\s+)(\d{1,5})"""))
FLAG_RES={"base": re.compile(r"""--base(?:=|\s+)["']?([^\s"'&|;]{0,200})"""),
          "outDir": re.compile(r"""--outDir(?:=|\s+)["']?([^\s"'&|;]{0,200})""")}


# 설정에서 읽은 값
@dataclass
class Stack_Config:
    out_dir:str
    own_ports:set[int]
    prefixes:tuple[str, ...]
    problem:str|None=None
    warnings:list[str]=field(default_factory=list)


# 코드에서 찾은 곳들 - 위치는 (파일, 줄, 칸)
@dataclass
class Stack_Hits:
    addresses:list[tuple]=field(default_factory=list)
    unchangeable:list[tuple]=field(default_factory=list)
    variables:set[str]=field(default_factory=set)
    # (변수 이름, 파일, 줄, 칸, local|own|ws|external|other)
    defaults:list[tuple]=field(default_factory=list)
    warnings:list[str]=field(default_factory=list)
    count:int=0
    # 상한을 넘겨 다 살펴보지 못했는지
    overflow:bool=False


class Stack_Scan_Service:

    # 레포에서 온 글자를 응답에 담을 수 있게 - 짝 없는 대리 문자는 JSON 으로 옮길 수 없다
    @staticmethod
    def services_stack_scan_safe(text:str) -> str:
        return text.encode("utf-8", errors="replace").decode("utf-8")


    # 심볼릭 링크나 Windows 정션인지 - 둘 다 따라가지 않는다
    @staticmethod
    def services_stack_scan_is_link(path:Path|str) -> bool:
        return os.path.islink(path) or os.path.isjunction(path)


    # 주석 구간과 문자열 내용 구간 찾기 - ' " 는 줄 끝에서 풀리고, ':' 바로 뒤의 // 는 주석이 아니다
    @staticmethod
    def services_stack_scan_spans(text:str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        comments:list[tuple[int, int]]=[]
        strings:list[tuple[int, int]]=[]
        quote=None
        start=0
        pos=0
        can_close=True

        while (m:=LEX_RE.search(text, pos)):
            token=m.group()
            pos=m.end()

            if quote:
                if token == quote or (token == "\n" and quote != "`"):
                    strings.append((start, m.start()))
                    quote=None

            elif token in ("'", '"', "`"):
                quote=token
                start=m.end()

            elif token == "//":
                if text[m.start() - 1:m.start()] == ":":
                    while text[pos:pos + 1] == "/":
                        pos+=1
                    continue
                end=text.find("\n", pos)
                pos=len(text) if end == -1 else end
                comments.append((m.start(), pos))

            elif token == "/*" and can_close:
                # 닫히지 않으면 주석으로 보지 않는다. 한 번 없으면 뒤에도 없으니 다시 찾지 않는다
                end=text.find("*/", pos)
                if end == -1:
                    can_close=False
                    continue
                pos=end + 2
                comments.append((m.start(), pos))

        if quote:
            strings.append((start, len(text)))

        return comments, strings


    # 구간을 공백으로 지운다 - 길이와 줄바꿈은 그대로
    @staticmethod
    def services_stack_scan_blank(text:str, spans:list[tuple[int, int]]) -> str:
        pieces=[]
        last=0

        for start, end in spans:
            pieces.append(text[last:start])
            pieces.append(NOT_NEWLINE_RE.sub(" ", text[start:end]))
            last=end

        pieces.append(text[last:])
        return "".join(pieces)


    # 주석만 공백으로 바꾼다
    @staticmethod
    def services_stack_scan_strip_comments(text:str) -> str:
        comments, _=Stack_Scan_Service.services_stack_scan_spans(text)
        return Stack_Scan_Service.services_stack_scan_blank(text, comments)


    # 화면 파일(.html .vue .svelte)의 <!-- --> 주석 지우기
    @staticmethod
    def services_stack_scan_strip_markup(text:str) -> str:
        spans=[]
        start=text.find("<!--")

        while start != -1:
            end=text.find("-->", start + 4)
            if end == -1:
                break
            spans.append((start, end + 3))
            start=text.find("<!--", end + 3)

        return Stack_Scan_Service.services_stack_scan_blank(text, spans)


    # 파일 읽기 - (내용, 못 읽은 이유 link|large|encoding|error). 예외를 내지 않는다
    @staticmethod
    def services_stack_scan_read(path:Path) -> tuple[str|None, str|None]:
        try:
            if Stack_Scan_Service.services_stack_scan_is_link(path) or not path.is_file():
                return None, "link"
            if path.stat().st_size > MAX_FILE_BYTES:
                return None, "large"
            return path.read_bytes().decode("utf-8-sig"), None

        except UnicodeDecodeError:
            return None, "encoding"

        except OSError:
            return None, "error"


    # package.json 읽기 - (내용, 문제)
    @staticmethod
    def services_stack_scan_package(front_path:Path) -> tuple[dict, str|None]:
        text, _=Stack_Scan_Service.services_stack_scan_read(front_path / "package.json")

        try:
            data=json.loads(text)
        except Exception:
            data=None

        if not isinstance(data, dict):
            return {}, "package.json 을 읽을 수 없어서 화면을 어떻게 빌드할지 알 수 없어요"

        return data, None


    # package.json 의 scripts 중 글자인 것만
    @staticmethod
    def services_stack_scan_scripts(data:dict) -> dict[str, str]:
        scripts=data.get("scripts")
        if not isinstance(scripts, dict):
            return {}
        return {name: value[:2000] for name, value in scripts.items() if isinstance(value, str)}


    # 프레임워크 판별 - 빌드 명령이 먼저, 없으면 의존성
    @staticmethod
    def services_stack_scan_framework(data:dict) -> str:
        build=Stack_Scan_Service.services_stack_scan_scripts(data).get("build", "")

        for framework, pattern in (("cra", r"\b(?:react-scripts|craco)\b"), ("next", r"\bnext\b"), ("vite", r"\bvite\b")):
            if re.search(pattern, build):
                return framework

        deps=set()
        for key in ("dependencies", "devDependencies"):
            if isinstance(data.get(key), dict):
                deps|=set(data[key])

        if "next" in deps:
            return "next"
        if "react-scripts" in deps:
            return "cra"
        return "vite"


    # 설정 객체의 base·build.outDir·server.port 찾기 - (키, 위치, 글자 그대로의 값 또는 None)
    @staticmethod
    def services_stack_scan_config_values(code:str) -> list[tuple[str, int, str|None]]:
        # 문자열 안과 \ 로 묶인 글자의 괄호는 세지 않는다
        _, strings=Stack_Scan_Service.services_stack_scan_spans(code)
        bare=re.sub(r"\\.", "  ", Stack_Scan_Service.services_stack_scan_blank(code, strings))

        events=[(m.start(), False, m) for m in BRACKET_RE.finditer(bare)]
        events+=[(m.start(), True, m) for m in CONFIG_KEY_RE.finditer(code)]
        events.sort(key=lambda event: event[0])

        found=[]
        # (여는 괄호, 바깥 키, 구조 분해 자리인지)
        stack:list[tuple[str, str|None, bool]]=[]
        named:list[str]=[]
        opened={"{": 0, "[": 0, "(": 0}

        for pos, is_key, m in events:
            if not is_key:
                char=m.group()

                if char in opened:
                    parent=None
                    pattern=False
                    if char == "{":
                        before=PARENT_KEY_RE.search(code, max(0, pos - 100), pos)
                        parent=before.group(2) if before else None
                        pattern=bool(PATTERN_WORD_RE.search(code, max(0, pos - 20), pos))
                    stack.append((char, parent, pattern))
                    opened[char]+=1
                    if parent:
                        named.append(parent)
                    continue

                # 짝이 안 맞으면 맞는 괄호가 나올 때까지 버린다
                opener={"}": "{", "]": "[", ")": "("}[char]
                while opened[opener]:
                    popped, parent, _=stack.pop()
                    opened[popped]-=1
                    if parent:
                        named.pop()
                    if popped == opener:
                        break
                continue

            key=m.group(2)
            # 문자열 안이거나, 배열(plugins 등) 안이거나, 객체 안이 아니면 설정 키가 아니다
            if bare[pos] != code[pos] or opened["["] or not stack or stack[-1][0] != "{" or stack[-1][2]:
                continue
            if named != CONFIG_KEYS[key]:
                continue

            before=pos - 1
            while before >= 0 and bare[before].isspace():
                before-=1
            if before < 0 or bare[before] not in "{,":
                continue

            after=m.end()
            while after < len(bare) and bare[after].isspace():
                after+=1
            mark=bare[after:after + 1]

            if mark == ":":
                literal=LITERAL_RE.match(code, after + 1)
                value=next((group for group in literal.groups() if group is not None), None) if literal else None
                found.append((key, pos, value))
            elif mark in (",", "}"):
                found.append((key, pos, None))

        return found


    # 빌드 결과 폴더 - 화면 폴더 안의 경로만 받는다. Dockerfile 에 들어가므로 허용 글자만
    @staticmethod
    def services_stack_scan_out_dir(value:str|None) -> str|None:
        if value is None:
            return None

        value=value.strip()
        while value.startswith("./"):
            value=value[2:]
        value=value.rstrip("/")

        if len(value) > MAX_NAME_CHARS or not OUT_DIR_RE.fullmatch(value):
            return None
        if any(part in (".", "..") or part.startswith("-") for part in value.split("/")):
            return None

        return value


    # 화면 설정 읽기 - 결과 폴더, 자기 개발 서버 포트, 변수 이름 앞부분, 함께 배포를 막는 설정 (계획 6)
    @staticmethod
    def services_stack_scan_config(front_path:Path, framework:str, data:dict) -> Stack_Config:
        scripts=Stack_Scan_Service.services_stack_scan_scripts(data)
        config=Stack_Config(out_dir=OUT_DIRS[framework], own_ports=set(DEV_PORTS[framework]),
                            prefixes=ENV_PREFIXES[framework])
        problems=[]

        # SvelteKit 은 결과 폴더와 설정이 vite 와 달라 아직 다루지 않는다
        if any(isinstance(data.get(key), dict) and "@sveltejs/kit" in data[key]
               for key in ("dependencies", "devDependencies")):
            problems.append("SvelteKit 화면은 아직 함께 배포할 수 없어요")

        for script in scripts.values():
            for pattern in SCRIPT_PORT_RES:
                config.own_ports|={int(m.group(1)) for m in pattern.finditer(script)}

        if framework == "cra":
            homepage=data.get("homepage")
            if isinstance(homepage, str):
                try:
                    path=urlsplit(homepage.strip()).path
                except ValueError:
                    path=None

                if path in (".", "./"):
                    config.warnings.append("package.json 의 homepage 가 상대 경로라, 화면 안쪽 주소에서 새로고침하면 깨질 수 있어요")
                elif path not in ("", "/"):
                    shown=Stack_Scan_Service.services_stack_scan_safe(homepage[:60])
                    problems.append(f"package.json 의 homepage({shown}) 에 경로가 있어요 - "
                                    "함께 배포하는 화면은 주소의 맨 앞(/)에서 열려야 해요")

        if framework == "vite":
            # (키, 어디서, 값)
            values:list[tuple[str, str, str|None]]=[]
            name=next((n for n in VITE_CONFIGS if os.path.lexists(front_path / n)), None)

            if name:
                text, _=Stack_Scan_Service.services_stack_scan_read(front_path / name)
                if text is None:
                    problems.append(f"{name} 파일을 읽을 수 없어서 빌드 설정을 확인하지 못했어요")
                else:
                    code=Stack_Scan_Service.services_stack_scan_strip_comments(text)
                    # envPrefix·define 으로 CRA 이름도 넣는 경우
                    if "REACT_APP_" in code:
                        config.prefixes+=("REACT_APP_",)

                    for key, pos, value in Stack_Scan_Service.services_stack_scan_config_values(code):
                        if key == "port":
                            # isdigit() 은 "²" 도 참이라 int() 가 터진다
                            if value and re.fullmatch(r"[0-9]{1,5}", value):
                                config.own_ports.add(int(value))
                        else:
                            values.append((key, f"{name}:{code.count(chr(10), 0, pos) + 1}", value))

            # 빌드 명령의 --base·--outDir 는 설정 파일을 덮어쓴다
            for key, pattern in FLAG_RES.items():
                flag=pattern.search(scripts.get("build", ""))
                if flag:
                    values=[v for v in values if v[0] != key] + [(key, "package.json 의 build 명령", flag.group(1))]

            out_dirs=set()
            for key, where, value in values:
                if key == "outDir":
                    out_dir=Stack_Scan_Service.services_stack_scan_out_dir(value)
                    if out_dir:
                        out_dirs.add(out_dir)
                    else:
                        problems.append(f"{where} 의 build.outDir 은 화면 폴더 안의 경로를 글자 그대로 적어야 해요")

                elif value in ("./", ""):
                    config.warnings.append(f"{where} 의 base 가 상대 경로라, 화면 안쪽 주소에서 새로고침하면 깨질 수 있어요")

                elif value != "/":
                    shown=f"({Stack_Scan_Service.services_stack_scan_safe(value[:60])})" if value else ""
                    problems.append(f"{where} 의 base{shown} 때문에 함께 배포할 수 없어요 - base 는 '/' 여야 해요")

            if len(out_dirs) > 1:
                problems.append("vite 설정에 build.outDir 이 여러 값이라 결과 폴더를 알 수 없어요")
            elif out_dirs:
                config.out_dir=out_dirs.pop()

        config.problem=problems[0] if problems else None
        return config


    # 이름이 { } 구조 분해 자리에 있는지
    @staticmethod
    def services_stack_scan_in_braces(line:str, start:int) -> bool:
        before=line[max(0, start - 200):start]
        return before.rfind("{") > before.rfind("}")


    # window·globalThis 에서 읽는 자리인지
    @staticmethod
    def services_stack_scan_is_runtime(line:str, start:int, end:int) -> bool:
        if RUNTIME_READ_RE.search(line, max(0, start - 200), start):
            return True

        return bool(RUNTIME_DESTRUCTURE_RE.match(line, end)) and Stack_Scan_Service.services_stack_scan_in_braces(line, start)


    # 변수 이름 뒤의 기본값 주소가 시작하는 칸 - 없으면 None
    @staticmethod
    def services_stack_scan_default(line:str, start:int, end:int, reads_env:bool) -> int|None:
        match=DEFAULT_OR_RE.match(line, end)
        if match and CONDITION_RE.search(match.group(1).replace("??", "").replace("?.", "")):
            match=None

        # VAR ? VAR : "..." 만 기본값이다 - 참일 때 다른 값을 쓰면 VAR 는 스위치다
        if not match:
            match=DEFAULT_TERNARY_RE.match(line, end)
            if match and line[start:end] not in VAR_RE.findall(match.group(1)):
                match=None

        # const { VITE_X = "..." } = import.meta.env 형태 - 그냥 상수 대입은 기본값이 아니다
        if not match and reads_env and Stack_Scan_Service.services_stack_scan_in_braces(line, start):
            match=DEFAULT_DESTRUCTURE_RE.match(line, end)

        return match.end() if match else None


    # 기본값 주소의 종류
    @staticmethod
    def services_stack_scan_url_kind(line:str, pos:int, own_ports:set[int]) -> str:
        if line.startswith(("ws://", "wss://"), pos):
            return "ws"

        local=LOCAL_URL_RE.match(line, pos)
        if local:
            return "own" if local.group(1) and int(local.group(1)) in own_ports else "local"

        return "external" if line.startswith("https://", pos) else "other"


    # 찾은 곳 하나를 셀 자리가 있는지 - 상한을 넘으면 overflow 를 켠다
    @staticmethod
    def services_stack_scan_take(hits:Stack_Hits) -> bool:
        if hits.count >= MAX_HITS:
            hits.overflow=True
            return False
        hits.count+=1
        return True


    # 주석을 지운 코드 한 파일에서 주소와 변수 찾기
    @staticmethod
    def services_stack_scan_code(rel:str, code:str, own_ports:set[int], hits:Stack_Hits) -> None:
        lines=code.split("\n")

        for number, line in enumerate(lines, start=1):
            reads_env=".env" in line
            risky=bool(RISKY_RE.search(line))

            # 줄이 || ?? 로 끝나면 다음의 비지 않은 줄까지 이어서 기본값을 본다
            head=line.rstrip()
            joined=line
            wrapped=None
            if head.endswith(("||", "??")):
                following=number
                while following < len(lines) and not lines[following].strip():
                    following+=1
                if following < len(lines):
                    tail=lines[following].lstrip()
                    joined=f"{head} {tail}"
                    # (다음 줄 번호, 이어 붙인 곳에서 tail 이 시작하는 칸, 그 줄의 들여쓰기)
                    wrapped=(following + 1, len(head) + 1, len(lines[following]) - len(tail))

            for m in VAR_RE.finditer(line):
                name=m.group()
                if len(name) > MAX_NAME_CHARS:
                    continue
                if not Stack_Scan_Service.services_stack_scan_take(hits):
                    return
                if Stack_Scan_Service.services_stack_scan_is_runtime(line, m.start(), m.end()):
                    continue
                hits.variables.add(name)

                column=Stack_Scan_Service.services_stack_scan_default(joined, m.start(), m.end(), reads_env)
                if column is None:
                    continue
                kind=Stack_Scan_Service.services_stack_scan_url_kind(joined, column, own_ports)
                if wrapped and column >= wrapped[1]:
                    hits.defaults.append((name, rel, wrapped[0], column - wrapped[1] + wrapped[2], kind))
                else:
                    hits.defaults.append((name, rel, number, column, kind))

            for m in ADDRESS_RE.finditer(line):
                if int(m.group(1)) in own_ports:
                    continue
                if not Stack_Scan_Service.services_stack_scan_take(hits):
                    return
                hits.addresses.append((rel, number, m.start(), m.group(0), int(m.group(1)), risky))

            for m in UNCHANGEABLE_RE.finditer(line):
                if m.group(1) and int(m.group(1)) in own_ports:
                    continue
                if not Stack_Scan_Service.services_stack_scan_take(hits):
                    return
                hits.unchangeable.append((rel, number, m.start()))


    # 화면 폴더 훑기 - skip_dirs 는 화면 폴더 안에 있어도 읽지 않는다 (백엔드 폴더)
    @staticmethod
    def services_stack_scan_files(front_path:Path, own_ports:set[int], skip_dirs:tuple[Path, ...]=()) -> Stack_Hits:
        hits=Stack_Hits()
        read_count=0

        for dir_path, dir_names, file_names in os.walk(front_path):
            # src 를 먼저 읽는다 - 파일 수 상한에 걸려도 앱 코드는 읽히게
            dir_names[:]=sorted((d for d in dir_names
                                 if d not in SKIP_DIRS
                                 and not Stack_Scan_Service.services_stack_scan_is_link(os.path.join(dir_path, d))
                                 and Path(dir_path) / d not in skip_dirs),
                                key=lambda d: (d != "src", d))

            for file_name in sorted(file_names):
                lower=file_name.lower()
                ext=os.path.splitext(lower)[1]
                path=Path(dir_path) / file_name

                if ext not in SCAN_EXTS or any(fnmatch.fnmatch(lower, pattern) for pattern in SKIP_FILES):
                    continue
                if Stack_Scan_Service.services_stack_scan_is_link(path):
                    continue

                if read_count >= MAX_FILES:
                    hits.warnings.append(f"화면 파일이 {MAX_FILES}개를 넘어 일부는 읽지 않았어요")
                    return hits
                read_count+=1

                rel=path.relative_to(front_path).as_posix()
                # 글자로 옮길 수 없는 파일 이름은 응답에 담을 수 없다
                rel_safe=Stack_Scan_Service.services_stack_scan_safe(rel)
                text, skipped=Stack_Scan_Service.services_stack_scan_read(path)

                if skipped == "large":
                    hits.warnings.append(f"{rel_safe} 은 {MAX_FILE_BYTES // 1000}KB 를 넘어 읽지 않았어요")
                elif skipped == "encoding":
                    hits.warnings.append(f"{rel_safe} 은 UTF-8 이 아니라서 읽지 않았어요")
                if text is None or rel_safe != rel or not any(mark in text for mark in SCAN_MARKS):
                    continue

                if ext in MARKUP_EXTS:
                    text=Stack_Scan_Service.services_stack_scan_strip_markup(text)
                code=Stack_Scan_Service.services_stack_scan_strip_comments(text)
                Stack_Scan_Service.services_stack_scan_code(rel, code, own_ports, hits)

                if hits.overflow:
                    return hits

        return hits


    # API 주소 변수인지 (계획 3)
    @staticmethod
    def services_stack_scan_is_api(name:str, kinds:set[str]) -> bool:
        upper=name.upper()

        parts=upper.split("_")
        if set(parts) & NOT_API_PARTS or any(part.endswith(NOT_API_ENDINGS) for part in parts):
            return False
        if kinds & {"external", "ws"}:
            return False

        return any(word in upper for word in API_WORDS) or "local" in kinds


    # 화면 폴더를 읽어 API 호출 방식 정리 - 문제는 설정 > 중계 > 너무 많음 > 포트 둘 > /api 겹침 > 못 찾음 순서로 하나만
    @staticmethod
    def services_stack_scan_front(front_path:Path, skip_dirs:tuple[Path, ...]=()) -> Stack_Front:
        # proxy 가 이 파일의 도우미를 쓰므로 순환 임포트를 피해 여기서 가져온다
        from features.stacks.proxy import Stack_Proxy_Service

        # 1. package.json 과 빌드 설정
        data, package_problem=Stack_Scan_Service.services_stack_scan_package(front_path)
        framework=Stack_Scan_Service.services_stack_scan_framework(data)
        config=Stack_Scan_Service.services_stack_scan_config(front_path, framework, data)

        # 2. 코드
        hits=Stack_Scan_Service.services_stack_scan_files(front_path, config.own_ports, skip_dirs)

        # 3. 변수 - 번들러가 넣어 주지 않는 이름은 /api 를 넣어도 소용없다
        kinds:dict[str, set[str]]={}
        for name, _, _, _, kind in hits.defaults:
            kinds.setdefault(name, set()).add(kind)

        build_vars=[name for name in sorted(hits.variables)
                    if name.startswith(config.prefixes)
                    and Stack_Scan_Service.services_stack_scan_is_api(name, kinds.get(name, set()))]
        empty_vars=sorted(hits.variables - set(build_vars))

        # 4. 바꿀 곳 - API 주소 변수의 기본값 자리는 빌드 변수가 이기므로 뺀다 (계획 4)
        api_vars=set(build_vars)
        defaults={(rel, line, column) for name, rel, line, column, _ in hits.defaults if name in api_vars}

        rewrites:dict[tuple, Stack_Rewrite]={}
        ports:dict[int, str]={}
        risky_places:dict[str, None]={}
        for rel, line, column, before, port, risky in hits.addresses:
            if (rel, line, column) in defaults:
                continue
            rewrites.setdefault((rel, line, before), Stack_Rewrite(path=rel, line=line, before=before))
            ports.setdefault(port, f"{rel}:{line}")
            if risky:
                risky_places[f"{rel}:{line}"]=None

        # 5. 개발 서버 중계 - /api 를 그대로 넘기면 우리가 넣는 /api 와 겹친다 (계획 5)
        proxy, cra_proxy, proxy_problem, target_ports=Stack_Proxy_Service.services_stack_proxy_targets(front_path, framework)
        # 중계 대상의 포트도 "포트가 둘" 검사에 넣는다
        for port, where in target_ports.items():
            ports.setdefault(port, where)
        passes_api=cra_proxy or any(not rule.strip and rule.prefix.startswith("/api") for rule in proxy)

        # /api 를 넣어야 하는 곳 - 바꿀 주소와, 기본값이 localhost 인 API 주소 변수
        api_places=[f"{r.path}:{r.line}" for r in rewrites.values()]
        api_places+=[f"{rel}:{line}" for name, rel, line, _, kind in hits.defaults if kind == "local" and name in api_vars]

        # 겹치는 중계만 있으면 변수에도 /api 를 넣지 않는다
        held:list[str]=[]
        if passes_api and not api_places:
            held, build_vars=build_vars, []

        # 6. 경고
        warnings=list(config.warnings)
        warnings+=[f"{name}: 개발 서버 중계가 /api 를 그대로 넘겨서, /api 를 넣지 않고 비운 채로 빌드해요" for name in held]
        warnings+=[f"{where} 의 주소는 /api 로 바꾸면 동작이 달라질 수 있어요 (io( 나 new URL( 에 쓰는 주소예요)"
                   for where in risky_places]
        warnings+=[f"{name}: /api 를 넣는 API 주소 변수가 아니라서 비운 채로 빌드해요" for name in empty_vars]

        unchanged=dict.fromkeys((rel, line) for rel, line, column in hits.unchangeable
                                if (rel, line, column) not in defaults)
        warnings+=[f"{rel}:{line} 의 localhost 주소는 자동으로 바꾸지 않아요 (ws·https 주소이거나 포트가 정해져 있지 않아요)"
                   for rel, line in unchanged]
        warnings+=hits.warnings

        if len(warnings) > MAX_WARNINGS:
            warnings=warnings[:MAX_WARNINGS] + [f"그 밖의 경고 {len(warnings) - MAX_WARNINGS}개는 생략했어요"]

        # 7. 함께 배포를 막는 문제
        problem=package_problem or config.problem or proxy_problem

        if not problem and hits.overflow:
            problem="API 주소를 쓰는 곳이 너무 많아 다 살펴보지 못했어요"

        if not problem and len(ports) > 1:
            places=", ".join(f"{port} ({where})" for port, where in list(ports.items())[:5])
            problem=f"박힌 주소의 포트가 둘 이상이라 어느 것이 API인지 알 수 없어요: {places}"

        if not problem and passes_api and api_places:
            source="package.json 의 proxy 가" if cra_proxy else "개발 서버 중계 설정이"
            problem=(f"{source} /api 주소를 그대로 넘기는데 {api_places[0]} 에도 /api 를 넣어야 해서 "
                     "/api 처리가 겹칩니다")

        if not problem and not rewrites and not build_vars and not proxy and not cra_proxy:
            problem=NOTHING_FOUND

        return Stack_Front(framework=framework, out_dir=config.out_dir, rewrites=list(rewrites.values()),
                           build_vars=build_vars, proxy=proxy, cra_proxy=cra_proxy, warnings=warnings,
                           problem=problem)
