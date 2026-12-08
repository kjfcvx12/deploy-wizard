import json
import time

import pytest

from features.stacks.proxy import Stack_Proxy_Service
from features.stacks.scan import Stack_Scan_Service
from features.stacks.scheme import Stack_Proxy
from tests.test_stacks_scan import CRA_PACKAGE, NEXT_PACKAGE, make_front, scan


# server.proxy 안에 body 를 넣은 vite 설정 - body 는 5번째 줄부터
def vite_config(body:str) -> str:
    return ("import { defineConfig } from 'vite'\n"
            "export default defineConfig({\n"
            "  server: {\n"
            "    proxy: {\n"
            f"      {body},\n"
            "    },\n"
            "  },\n"
            "})\n")


# 설정 파일 하나를 쓰고 중계 설정을 읽는다
def read_vite(tmp_path, text:str, name:str="vite.config.js"):
    return Stack_Proxy_Service.services_stack_proxy_read(make_front(tmp_path, {name: text}), "vite")


# CRA 화면 폴더의 중계 설정 읽기
def read_cra(tmp_path, files:dict, proxy=None):
    package=CRA_PACKAGE if proxy is None else {**CRA_PACKAGE, "proxy": proxy}
    return Stack_Proxy_Service.services_stack_proxy_read(make_front(tmp_path, files, package), "cra")


def test_stack_proxy_string_target(tmp_path):
    result=read_vite(tmp_path, vite_config("'/api': 'http://localhost:8081'"))

    assert result == ([Stack_Proxy(prefix="/api", strip=False)], False, None)


@pytest.mark.parametrize("name", ["vite.config.js", "vite.config.ts", "vite.config.mjs",
                                  "vite.config.cjs", "vite.config.mts", "vite.config.cts"])
def test_stack_proxy_every_config_name(tmp_path, name):
    rules, _, reason=read_vite(tmp_path, vite_config('"/api": "http://127.0.0.1:8081/"'), name)

    assert (rules, reason) == ([Stack_Proxy(prefix="/api")], None)


@pytest.mark.parametrize("rewrite", [
    r"(path)=>path.replace(/^\/api/, '')",
    r'path => path.replace(/^\/api/, "")',
    r"(p: string) =>" "\n          " r"p.replace( /^\/api/ , `` )",
])
def test_stack_proxy_strip(tmp_path, rewrite):
    body=f"'/api': {{ target:'http://localhost:8081', changeOrigin:true, secure: false, rewrite:{rewrite} }}"

    assert read_vite(tmp_path, vite_config(body)) == ([Stack_Proxy(prefix="/api", strip=True)], False, None)


def test_stack_proxy_two_prefixes_and_later_wins(tmp_path):
    body=("// 주석 { '/no': 'x' }\n"
          "      '/api': 'http://localhost:8081',\n"
          "      '/auth/v1.0': { target: 'http://localhost:8081' },\n"
          "      '/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\\/api/, '') }")

    rules, _, reason=read_vite(tmp_path, vite_config(body))

    assert reason is None
    assert rules == [Stack_Proxy(prefix="/api", strip=True), Stack_Proxy(prefix="/auth/v1.0")]


def test_stack_proxy_function_config_and_long_comment(tmp_path):
    comment="/* " + "설명 " * 100 + "*/"
    text=("export default defineConfig(({ mode }) => {\n"
          "  return {\n"
          f"    plugins: [react()], {comment}\n"
          f"    'server': {comment}" "{\n"
          "      host: true,\n"
          "      proxy: { '/api': 'http://localhost:8081' }\n"
          "    },\n"
          "  }\n"
          "})\n")

    assert read_vite(tmp_path, text) == ([Stack_Proxy(prefix="/api")], False, None)


@pytest.mark.parametrize("text", [
    "export default { server: { port: 4000 } }",
    "export default { server: { proxy: {} } }",
    "// server: { proxy: myProxy }\nexport default {}",
    "export default { define: { A: 'proxy: x', B: \"{ proxy }\" } }",
    "import { proxy } from 'valtio'\nexport default {}",
    "export default { preview: { proxy: { '/p': 'http://localhost:1' } } }",
    "export default { plugins: [named('proxy')], resolve: { alias: { a: 'proxy' } } }",
])
def test_stack_proxy_none(tmp_path, text):
    assert read_vite(tmp_path, text) == ([], False, None)


def test_stack_proxy_no_config_and_next(tmp_path):
    assert Stack_Proxy_Service.services_stack_proxy_read(make_front(tmp_path / "a", {}), "vite") == ([], False, None)
    next_front=make_front(tmp_path / "b", {}, {**NEXT_PACKAGE, "proxy": "http://localhost:1"})
    assert Stack_Proxy_Service.services_stack_proxy_read(next_front, "next") == ([], False, None)


@pytest.mark.parametrize("body", [
    "'/api': { target: 'http://localhost:8081', configure: (proxy, options) => { proxy.on('error', f) } }",
    "'/api': { target: 'http://localhost:8081', ws: true }",
    "'^/x': 'http://localhost:8081'",
    "'/': 'http://localhost:8081'",
    "'/a;}': 'http://localhost:8081'",
    "'/../x': 'http://localhost:8081'",
    "'//x': 'http://localhost:8081'",
    "'/" + "a" * 61 + "': 'http://localhost:8081'",
    "'/a b': 'http://localhost:8081'",
    "api: 'http://localhost:8081'",
    "'/api': 'https://api.example.com'",
    "'/api': 'http://localhost'",
    "'/api': 'http://localhost:8081/v1'",
    "'/api': 'http://localhost.evil.com:8081'",
    "'/api': `http://localhost:${port}`",
    "'/api': target",
    "'/api': 'http://localhost:8081' + base",
    "'/api': { changeOrigin: true }",
    "'/api': { target: env.URL }",
    "'/api': { target: 'http://localhost:8081', ...extra }",
    "'/api': { target: 'http://localhost:8081', rewrite }",
    "'/api': { target: 'http://localhost:8081' } as ProxyOptions",
    "...shared",
    "[key]: 'http://localhost:8081'",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\/other/, '') }",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\/api/, '/v1') }",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\/api/, ' ') }",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => other.replace(/^\/api/, '') }",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/\/api/, '') }",
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\/api/, '').trim() }",
    "'/api': { target: 'http://localhost:8081', rewrite: stripApi }",
])
def test_stack_proxy_unreadable_entry(tmp_path, body):
    rules, cra_proxy, reason=read_vite(tmp_path, vite_config(body))

    assert rules == [] and cra_proxy is False
    assert "vite.config.js:5" in reason


@pytest.mark.parametrize("text", [
    "export default {\n  server: { proxy: myProxy } }",
    "export default {\n  server: { proxy } }",
    "export default {\n  server: { proxy: makeProxy() } }",
    "const server = {\n  proxy: { '/api': 'http://localhost:1' } }\nexport default { server }",
    "export default { server: mode ? {\n  proxy: { '/api': 'http://localhost:1' } } : {} }",
    "export default { server: {\n  ['proxy']: { '/api': 'http://localhost:1' } } }",
    "export default { server: {} }\nconfig.server.proxy = rules",
    "export default { server: {\n  proxy: { '/api': 'http://localhost:1' }",
    "export default { server: {\n  proxy: { '/api': 'http://localhost:1' ) } }",
])
def test_stack_proxy_unreadable_shape(tmp_path, text):
    rules, _, reason=read_vite(tmp_path, text)

    assert rules == []
    assert "vite.config.js:2" in reason


def test_stack_proxy_too_many_rules(tmp_path):
    body=",\n".join(f"'/p{i}': 'http://localhost:8081'" for i in range(30))

    assert "vite.config.js" in read_vite(tmp_path, vite_config(body))[2]


def test_stack_proxy_unreadable_file(tmp_path):
    front=make_front(tmp_path, {"vite.config.js": b"\xff\xfe\x00"})

    assert "vite.config.js" in Stack_Proxy_Service.services_stack_proxy_read(front, "vite")[2]


@pytest.mark.parametrize("text", [
    "export default { server: { proxy: { '/api': { target: 'http://localhost:1', rewrite: (p" + " " * 150_000 + "x } } } }",
    "export default { server: { proxy: { '/api'" + " " * 150_000 + "} } }",
    "server:{proxy:{}}," * 8000,
    "{proxy: 1}" * 15000,
    "{" * 100_000 + "proxy:" + "}" * 50_000,
    "export default { server: { proxy: " + "{" * 50_000 + "}" * 50_000 + " } }",
    "export default { server: { proxy: { '/�': '",
    # 같은 괄호 안의 proxy 가 많고 괄호 앞 빈칸이 긴 경우
    "server:" + " " * 90_000 + "{" + "proxy:{}," * 8000 + "}",
])
def test_stack_proxy_hostile_input_finishes(tmp_path, text):
    started=time.monotonic()

    rules, _, reason=read_vite(tmp_path, text[:190_000])

    assert time.monotonic() - started < 10
    assert reason is None or isinstance(reason, str)


def test_stack_proxy_cra(tmp_path):
    assert read_cra(tmp_path / "a", {}, "http://localhost:8081") == ([], True, None)
    assert read_cra(tmp_path / "b", {}) == ([], False, None)

    _, cra_proxy, reason=read_cra(tmp_path / "c", {}, "https://api.example.com")
    assert cra_proxy is False and "package.json:1" in reason

    assert "package.json" in read_cra(tmp_path / "d", {}, {"/api": {"target": "http://localhost:1"}})[2]

    _, cra_proxy, reason=read_cra(tmp_path / "e", {"src/setupProxy.js": "module.exports=()=>{}"})
    assert cra_proxy is False and "src/setupProxy.js" in reason


def test_stack_proxy_lone_surrogate_stays_serializable(tmp_path):
    _, _, reason=read_cra(tmp_path, {}, f"http://a{chr(0xD800)}")

    json.dumps(reason, ensure_ascii=False).encode("utf-8")


API_PROXY={"vite.config.js": vite_config("'/api': 'http://localhost:8081'")}
STRIP_PROXY={"vite.config.js": vite_config(
    r"'/api': { target: 'http://localhost:8081', rewrite: (p) => p.replace(/^\/api/, '') }")}


def test_stack_proxy_scan_only_proxy(tmp_path):
    result=scan(tmp_path, {**API_PROXY, "src/a.js": 'fetch("/api/x")'})

    assert result.proxy == [Stack_Proxy(prefix="/api")]
    assert result.cra_proxy is False
    assert result.problem is None


def test_stack_proxy_scan_collision_with_rewrite(tmp_path):
    result=scan(tmp_path, {**API_PROXY, "src/a.js": 'const A="http://localhost:8081"'})

    assert "겹칩니다" in result.problem and "src/a.js:1" in result.problem
    assert result.framework == "vite" and result.out_dir == "dist"


def test_stack_proxy_scan_collision_with_local_default(tmp_path):
    result=scan(tmp_path, {**API_PROXY,
                           "src/a.js": 'const A=import.meta.env.VITE_API_URL || "http://localhost:8081"'})

    assert "겹칩니다" in result.problem and "src/a.js:1" in result.problem


def test_stack_proxy_scan_does_not_inject_over_proxy(tmp_path):
    result=scan(tmp_path, {**API_PROXY, "src/a.js": "const A=import.meta.env.VITE_API_URL"})

    assert result.build_vars == []
    assert any("VITE_API_URL" in warning for warning in result.warnings)
    assert result.problem is None


@pytest.mark.parametrize("config", [
    STRIP_PROXY,
    {"vite.config.js": vite_config("'/users': 'http://localhost:8081'")},
])
def test_stack_proxy_scan_no_collision(tmp_path, config):
    result=scan(tmp_path, {**config, "src/a.js": 'const A="http://localhost:8081"\n'
                                                 "const B=import.meta.env.VITE_API_URL"})

    assert result.problem is None
    assert result.build_vars == ["VITE_API_URL"]
    assert len(result.rewrites) == 1


def test_stack_proxy_scan_cra(tmp_path):
    package={**CRA_PACKAGE, "proxy": "http://localhost:8081"}

    only=scan(tmp_path / "a", {"src/a.js": "const A=process.env.REACT_APP_API_URL"}, package)
    assert only.cra_proxy is True and only.problem is None and only.build_vars == []
    assert any("REACT_APP_API_URL" in warning for warning in only.warnings)

    both=scan(tmp_path / "b", {"src/a.js": 'const A="http://localhost:8081"'}, package)
    assert "겹칩니다" in both.problem


def test_stack_proxy_scan_problem_order(tmp_path):
    unreadable={"vite.config.js": "export default { server: { proxy: myProxy } }"}
    two_ports={"src/a.js": 'a("http://localhost:8081");b("http://localhost:9000")'}

    # 못 읽는 중계 설정은 포트 둘보다 먼저, 설정 문제보다는 뒤
    result=scan(tmp_path / "a", {**unreadable, **two_ports})
    assert "vite.config.js:1" in result.problem

    result=scan(tmp_path / "b", {"vite.config.js": "export default { base: '/x/', server: { proxy: myProxy } }"})
    assert "base" in result.problem

    # 포트 둘은 /api 겹침보다 먼저
    result=scan(tmp_path / "c", {**API_PROXY, **two_ports})
    assert "9000" in result.problem and "겹칩니다" not in result.problem


def test_stack_proxy_scan_setup_proxy(tmp_path):
    result=scan(tmp_path, {"src/setupProxy.js": "module.exports=()=>{}"}, CRA_PACKAGE)

    assert "src/setupProxy.js" in result.problem
    assert Stack_Scan_Service.services_stack_scan_front(tmp_path).out_dir == "build"


# 중계 대상의 포트도 "포트가 둘" 검사에 들어간다
def test_stack_proxy_scan_two_target_ports(tmp_path):
    body="'/users': 'http://localhost:8081',\n      '/auth': { target: 'http://127.0.0.1:9000' }"

    result=scan(tmp_path, {"vite.config.js": vite_config(body)})

    assert "포트가 둘 이상" in result.problem
    assert "8081 (vite.config.js:5)" in result.problem and "9000 (vite.config.js:6)" in result.problem


@pytest.mark.parametrize("config", [STRIP_PROXY, API_PROXY])
def test_stack_proxy_scan_target_port_differs_from_code(tmp_path, config):
    result=scan(tmp_path, {**config, "src/a.js": 'const A="http://localhost:9000"'})

    # /api 겹침보다 포트 둘이 먼저다
    assert "포트가 둘 이상" in result.problem and "겹칩니다" not in result.problem
    assert "9000 (src/a.js:1)" in result.problem and "8081 (vite.config.js:5)" in result.problem


def test_stack_proxy_scan_cra_target_port_differs_from_code(tmp_path):
    package={**CRA_PACKAGE, "proxy": "http://localhost:8081"}

    result=scan(tmp_path, {"src/a.js": 'const A="http://localhost:9000"'}, package)

    assert "포트가 둘 이상" in result.problem
    assert "9000 (src/a.js:1)" in result.problem and "8081 (package.json:1)" in result.problem


def test_stack_proxy_scan_same_port_is_one(tmp_path):
    body="'/users': 'http://localhost:8081',\n      '/auth': 'http://127.0.0.1:8081/'"

    result=scan(tmp_path, {"vite.config.js": vite_config(body), "src/a.js": 'const A="http://127.0.0.1:8081"'})

    assert result.problem is None


# 덮어써진 규칙과 preview 의 대상은 세지 않는다
def test_stack_proxy_scan_unused_target_port_is_not_counted(tmp_path):
    text=("export default {\n"
          "  server: { proxy: { '/users': 'http://localhost:9000', '/users': 'http://localhost:8081' } },\n"
          "  preview: { proxy: { '/p': 'http://localhost:7000' } },\n"
          "}\n")

    result=scan(tmp_path, {"vite.config.js": text, "src/a.js": 'const A="http://localhost:8081"'})

    assert result.problem is None
