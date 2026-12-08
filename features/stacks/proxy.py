import os
import re
from pathlib import Path

from features.stacks.scan import Stack_Scan_Service, VITE_CONFIGS, BRACKET_RE
from features.stacks.scheme import Stack_Proxy


# 접두사는 nginx 설정에 들어간다 - 허용 글자만 (.. 와 // 는 따로 거른다)
PREFIX_RE=re.compile(r"/[A-Za-z0-9_\-./]{1,60}")
TARGET_RE=re.compile(r"http://(?:localhost|127\.0\.0\.1):([0-9]{1,5})/?")
OPTION_KEYS={"target", "changeOrigin", "secure", "rewrite"}
MAX_RULES=20
MAX_REWRITE_CHARS=300

# proxy 라는 이름이나 'proxy' 글자
MENTION_RE=re.compile(r"""(?<![\w$.\-])(["']?)proxy\1(?![\w$\-])""")
# config.server.proxy = ... 처럼 나중에 끼워 넣는 모양
ASSIGN_RE=re.compile(r"\.proxy(?![\w$])\s*(?:=(?![=>])|\[|\.)")
KEY_NAME_RE=re.compile(r"""(["']?)([A-Za-z_$][\w$]{0,60})\1\Z""")
SPLIT_RE=re.compile(r"[,{\[(]")
# 객체 한 항목의 "키:" - 2번은 따옴표 키, 3번은 이름 키
ENTRY_RE=re.compile(r"""(?:(["'])([^"'\\\n]{0,200})\1|([A-Za-z_$][\w$]{0,60}))\s*:""")
STRING_RE=re.compile(r"""(["'`])([^"'`\\\n$]{0,200})\1""")
# x => x.replace(/^\/접두사/, '') - 빈칸을 하나로 줄인 글자에 쓴다
REWRITE_RE=re.compile(r"""(\()? ?([A-Za-z_$][\w$]{0,40})(?(1) ?(?:: ?string ?)?\)) ?=> ?\2 ?\. ?replace ?\( ?"""
                      r"""/\^((?:\\[/.\-]|[A-Za-z0-9_.\-]){1,120})/ ?, ?(?:''|""|``) ?,? ?\)""")


class Stack_Proxy_Service:

    # pos 부터 step 방향으로 처음 만나는 빈칸 아닌 글자의 위치 - 없으면 -1
    @staticmethod
    def services_stack_proxy_skip(text:str, pos:int, step:int) -> int:
        while 0 <= pos < len(text) and text[pos].isspace():
            pos+=step
        return pos if 0 <= pos < len(text) else -1


    # proxy 가 나오는 곳 (시작, 끝, 감싼 여는 괄호), 괄호 짝, 짝이 다 맞는지
    @staticmethod
    def services_stack_proxy_walk(code:str, bare:str) -> tuple[list[tuple], dict[int, int], bool]:
        mentions=[(m.start(), m.end()) for m in MENTION_RE.finditer(code)]
        found=[]
        pairs:dict[int, int]={}
        stack:list[int]=[]
        balanced=True
        index=0

        for m in BRACKET_RE.finditer(bare):
            while index < len(mentions) and mentions[index][0] < m.start():
                found.append((*mentions[index], stack[-1] if stack else None))
                index+=1

            char=m.group()
            if char in "{[(":
                stack.append(m.start())
            elif stack and bare[stack[-1]] + char in ("{}", "[]", "()"):
                pairs[stack.pop()]=m.start()
            else:
                balanced=False

        found+=[(*mention, stack[-1] if stack else None) for mention in mentions[index:]]
        return found, pairs, balanced and not stack


    # 여는 괄호 앞의 키 이름 - "server: {" 면 server
    @staticmethod
    def services_stack_proxy_parent(code:str, bare:str, pos:int) -> str|None:
        colon=Stack_Proxy_Service.services_stack_proxy_skip(bare, pos - 1, -1)
        if colon < 0 or bare[colon] != ":":
            return None

        end=Stack_Proxy_Service.services_stack_proxy_skip(bare, colon - 1, -1)
        m=KEY_NAME_RE.search(code[max(0, end - 70):end + 1])
        return m.group(2) if m else None


    # 객체의 쓰임 - (앞의 키 이름, import { } from 이나 const { } = 의 이름 자리인지)
    @staticmethod
    def services_stack_proxy_context(code:str, bare:str, pairs:dict[int, int], opener:int) -> tuple[str|None, bool]:
        parent=Stack_Proxy_Service.services_stack_proxy_parent(code, bare, opener)
        close=pairs.get(opener)
        following=Stack_Proxy_Service.services_stack_proxy_skip(bare, close + 1, 1) if close is not None else -1

        pattern=following >= 0 and (bare.startswith("from", following)
                                    or (bare[following] == "=" and bare[following + 1:following + 2] != ">"))
        return parent, pattern


    # { } 안을 가장 바깥의 쉼표로 나눈 (시작, 끝) 목록 - 빈 조각은 뺀다
    @staticmethod
    def services_stack_proxy_split(bare:str, pairs:dict[int, int], opener:int) -> list[tuple[int, int]]:
        close=pairs[opener]
        pieces=[]
        begin=pos=opener + 1

        while (m:=SPLIT_RE.search(bare, pos, close)):
            if m.group() == ",":
                pieces.append((begin, m.start()))
                begin=pos=m.end()
            else:
                pos=pairs[m.start()] + 1

        pieces.append((begin, close))
        return [(start, end) for start, end in pieces if bare[start:end].strip()]


    # 항목 하나를 (따옴표 키인지, 키, 값이 시작하는 위치, 값 글자) 로 - "키: 값" 모양이 아니면 None
    @staticmethod
    def services_stack_proxy_entry(code:str, bare:str, start:int, end:int) -> tuple[bool, str, int, str]|None:
        begin=Stack_Proxy_Service.services_stack_proxy_skip(bare, start, 1)
        m=ENTRY_RE.match(code, begin, end)
        if not m:
            return None

        quoted=m.group(2) is not None
        value_pos=Stack_Proxy_Service.services_stack_proxy_skip(bare, m.end(), 1)
        return quoted, m.group(2) if quoted else m.group(3), value_pos, code[m.end():end].strip()


    # 대상이 내 PC 주소를 글자 그대로 적은 것이면 그 포트, 아니면 None
    @staticmethod
    def services_stack_proxy_port(value:str) -> int|None:
        m=STRING_RE.fullmatch(value)
        target=TARGET_RE.fullmatch(m.group(2)) if m else None
        return int(target.group(1)) if target else None


    # rewrite 가 접두사를 떼는 모양인지
    @staticmethod
    def services_stack_proxy_is_strip(value:str, prefix:str) -> bool:
        value=" ".join(value.split())
        if len(value) > MAX_REWRITE_CHARS:
            return False

        m=REWRITE_RE.fullmatch(value)
        return bool(m) and re.sub(r"\\(.)", r"\1", m.group(3)) == prefix


    # { target, ... } 형태 읽기 - (접두사를 떼는지, 대상 포트, 못 읽는 이유)
    @staticmethod
    def services_stack_proxy_options(code:str, bare:str, pairs:dict[int, int], opener:int,
                                     prefix:str) -> tuple[bool, int|None, str|None]:
        port=None
        strip=False

        for start, end in Stack_Proxy_Service.services_stack_proxy_split(bare, pairs, opener):
            entry=Stack_Proxy_Service.services_stack_proxy_entry(code, bare, start, end)
            if not entry:
                return False, None, "'키: 값' 모양이 아닌 설정이 있어요"

            _, key, _, value=entry
            if key not in OPTION_KEYS:
                return False, None, f"{Stack_Scan_Service.services_stack_scan_safe(key[:40])} 설정은 옮길 수 없어요"

            if key == "target":
                port=Stack_Proxy_Service.services_stack_proxy_port(value)
                if port is None:
                    return False, None, "target 은 'http://localhost:포트' 를 글자 그대로 적어야 해요"

            elif key == "rewrite":
                if not Stack_Proxy_Service.services_stack_proxy_is_strip(value, prefix):
                    return False, None, "rewrite 는 접두사를 떼는 x => x.replace(/^\\/접두사/, '') 모양만 읽을 수 있어요"
                strip=True

        if port is None:
            return False, None, "target 이 없어요"

        return strip, port, None


    # server.proxy 의 { } 안 읽기 - rules 에 접두사별 (규칙, 대상 포트, 위치) 를 담는다 (뒤의 것이 이긴다). 못 읽으면 (위치, 이유)
    @staticmethod
    def services_stack_proxy_block(code:str, bare:str, pairs:dict[int, int], opener:int,
                                   rules:dict[str, tuple[Stack_Proxy, int, int]]) -> tuple[int, str]|None:
        for start, end in Stack_Proxy_Service.services_stack_proxy_split(bare, pairs, opener):
            where=Stack_Proxy_Service.services_stack_proxy_skip(bare, start, 1)
            entry=Stack_Proxy_Service.services_stack_proxy_entry(code, bare, start, end)
            if not entry or not entry[0]:
                return where, "'/접두사': 대상 모양이 아니에요"

            _, prefix, value_pos, value=entry
            shown=Stack_Scan_Service.services_stack_scan_safe(prefix[:60])
            if not PREFIX_RE.fullmatch(prefix) or ".." in prefix or "//" in prefix:
                return where, f"접두사 '{shown}' 는 쓸 수 없어요 ('/api' 처럼 영문·숫자 경로만 읽어요)"

            strip=False
            if value_pos >= 0 and bare[value_pos] == "{":
                # 객체 뒤에 다른 것이 붙으면 (as, 연산자) 값을 알 수 없다
                if bare[pairs[value_pos] + 1:end].strip():
                    return where, f"'{shown}' 의 값 뒤에 다른 코드가 붙어 있어요"
                strip, port, reason=Stack_Proxy_Service.services_stack_proxy_options(code, bare, pairs, value_pos, prefix)
                if reason:
                    return where, f"'{shown}' 의 {reason}"

            else:
                port=Stack_Proxy_Service.services_stack_proxy_port(value)
                if port is None:
                    return where, f"'{shown}' 의 대상은 'http://localhost:포트' 를 글자 그대로 적어야 해요"

            rules[prefix]=(Stack_Proxy(prefix=prefix, strip=strip), port, where)
            if len(rules) > MAX_RULES:
                return where, f"중계 규칙이 {MAX_RULES}개를 넘어요"

        return None


    # 설정 코드에서 server.proxy 찾아 읽기 - ((규칙, 대상 포트, 위치) 목록, 못 읽으면 (위치, 이유))
    @staticmethod
    def services_stack_proxy_code(code:str) -> tuple[list[tuple[Stack_Proxy, int, int]], tuple[int, str]|None]:
        # 문자열 안과 \ 로 묶인 글자의 괄호·쉼표는 세지 않는다
        _, strings=Stack_Scan_Service.services_stack_scan_spans(code)
        bare=re.sub(r"\\.", "  ", Stack_Scan_Service.services_stack_scan_blank(code, strings))
        found, pairs, balanced=Stack_Proxy_Service.services_stack_proxy_walk(code, bare)
        skip=Stack_Proxy_Service.services_stack_proxy_skip

        rules:dict[str, tuple[Stack_Proxy, int, int]]={}
        read_end=-1
        # 괄호마다 한 번만 살핀다 - proxy 가 많아도 같은 빈칸을 되풀이해 훑지 않게
        contexts:dict[int, tuple[str|None, bool]]={}

        for start, end, outer in found:
            # 이미 읽은 블록 안이거나 문자열 안이면 넘어간다
            if start < read_end or bare[start] != code[start]:
                continue

            before=skip(bare, start - 1, -1)
            after=skip(bare, end, 1)
            previous=bare[before] if before >= 0 else ""
            mark=bare[after] if after >= 0 else ""
            quoted=code[start] in "\"'"

            # ['proxy']: 처럼 계산된 키
            if quoted and previous == "[" and mark == "]":
                following=skip(bare, after + 1, 1)
                if following >= 0 and bare[following] in ":=":
                    return [], (start, "proxy 를 ['proxy'] 처럼 적으면 읽을 수 없어요")
                continue

            # 객체의 키(또는 줄인 표기)가 아니면 설정에 들어가는 자리가 아니다
            if previous not in ("{", ",") or mark not in (":", ",", "}") or (quoted and mark != ":"):
                continue
            if outer is None or bare[outer] != "{":
                continue

            if outer not in contexts:
                contexts[outer]=Stack_Proxy_Service.services_stack_proxy_context(code, bare, pairs, outer)
            parent, pattern=contexts[outer]

            # preview 의 중계는 개발 서버의 것이 아니고, 가져오기·구조 분해의 이름은 설정이 아니다
            if parent == "preview" or pattern:
                continue

            if parent != "server":
                return [], (start, "proxy 가 server 설정 바로 아래에 적혀 있지 않아요")

            opener=skip(bare, after + 1, 1) if mark == ":" else -1
            if opener < 0 or bare[opener] != "{":
                return [], (start, "server.proxy 가 { } 로 직접 적혀 있지 않아요")
            if not balanced:
                return [], (start, "괄호 짝이 맞지 않아요")

            tail=skip(bare, pairs[opener] + 1, 1)
            if tail < 0 or bare[tail] not in ",}":
                return [], (start, "server.proxy 의 { } 뒤에 다른 코드가 붙어 있어요")

            problem=Stack_Proxy_Service.services_stack_proxy_block(code, bare, pairs, opener, rules)
            if problem:
                return [], problem
            read_end=pairs[opener]

        assign=ASSIGN_RE.search(bare)
        if assign:
            return [], (assign.start(), "proxy 를 코드로 바꾸고 있어요")

        return list(rules.values()), None


    # vite 설정 파일의 server.proxy - (규칙 목록, 대상 포트 -> 파일:줄, 못 읽는 이유)
    @staticmethod
    def services_stack_proxy_vite(front_path:Path) -> tuple[list[Stack_Proxy], dict[int, str], str|None]:
        name=next((n for n in VITE_CONFIGS if os.path.lexists(front_path / n)), None)
        if not name:
            return [], {}, None

        text, _=Stack_Scan_Service.services_stack_scan_read(front_path / name)
        if text is None:
            return [], {}, f"{name} 파일을 읽을 수 없어서 중계 설정을 확인하지 못했어요"

        code=Stack_Scan_Service.services_stack_scan_strip_comments(text)
        found, problem=Stack_Proxy_Service.services_stack_proxy_code(code)
        if problem:
            pos, reason=problem
            line=code.count("\n", 0, pos) + 1
            return [], {}, f"{name}:{line} 의 중계 설정을 읽을 수 없어요 - {reason}"

        ports:dict[int, str]={}
        for _, port, pos in found:
            ports.setdefault(port, f"{name}:{code.count(chr(10), 0, pos) + 1}")

        return [rule for rule, _, _ in found], ports, None


    # CRA 의 중계 설정 - (package.json 의 proxy 가 있는지, 대상 포트 -> 파일:줄, 못 읽는 이유)
    @staticmethod
    def services_stack_proxy_cra(front_path:Path) -> tuple[bool, dict[int, str], str|None]:
        if os.path.lexists(front_path / "src" / "setupProxy.js"):
            return False, {}, "src/setupProxy.js:1 의 중계 설정은 코드라서 읽을 수 없어요"

        data, problem=Stack_Scan_Service.services_stack_scan_package(front_path)
        if problem:
            return False, {}, problem

        target=data.get("proxy")
        if target in (None, ""):
            return False, {}, None

        text, _=Stack_Scan_Service.services_stack_scan_read(front_path / "package.json")
        found=re.search(r'"proxy"\s*:', text or "")
        line=text.count("\n", 0, found.start()) + 1 if found else 1

        local=TARGET_RE.fullmatch(target) if isinstance(target, str) else None
        if local:
            return True, {int(local.group(1)): f"package.json:{line}"}, None

        return False, {}, f"package.json:{line} 의 proxy 는 'http://localhost:포트' 만 읽을 수 있어요"


    # 중계 설정과 대상 포트 - (규칙 목록, CRA proxy 여부, 못 읽는 이유, 대상 포트 -> 파일:줄)
    @staticmethod
    def services_stack_proxy_targets(front_path:Path, framework:str) -> tuple[list[Stack_Proxy], bool, str|None, dict[int, str]]:
        if framework == "vite":
            rules, ports, reason=Stack_Proxy_Service.services_stack_proxy_vite(front_path)
            return rules, False, reason, ports

        if framework == "cra":
            cra_proxy, ports, reason=Stack_Proxy_Service.services_stack_proxy_cra(front_path)
            return [], cra_proxy, reason, ports

        return [], False, None, {}


    # 개발 서버 중계 설정 읽기 - (규칙 목록, CRA proxy 여부, 못 읽는 이유)
    @staticmethod
    def services_stack_proxy_read(front_path:Path, framework:str) -> tuple[list[Stack_Proxy], bool, str|None]:
        return Stack_Proxy_Service.services_stack_proxy_targets(front_path, framework)[:3]
