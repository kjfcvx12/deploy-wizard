import os
import json
import time

import pytest

from features.stacks.scan import Stack_Scan_Service
from features.stacks.scheme import Stack_Rewrite


VITE_PACKAGE={"scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.0.0"}}
CRA_PACKAGE={"scripts": {"start": "react-scripts start", "build": "react-scripts build"},
             "dependencies": {"react-scripts": "5.0.1"}}
NEXT_PACKAGE={"scripts": {"build": "next build && next export"}, "dependencies": {"next": "14.0.0"}}


# 화면 폴더 만들기 - {경로: 내용}, package.json 이 없으면 vite + build 를 넣는다
def make_front(tmp_path, files:dict, package:dict|None=None):
    files={"package.json": json.dumps(package or VITE_PACKAGE), **files}

    for name, content in files.items():
        path=tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="")

    return tmp_path


# 폴더를 만들고 바로 읽는다
def scan(tmp_path, files:dict, package:dict|None=None):
    return Stack_Scan_Service.services_stack_scan_front(make_front(tmp_path, files, package))


def test_stack_scan_hardcoded(tmp_path):
    result=scan(tmp_path, {"src/api.js": 'const A="http://localhost:8081/users"'})

    assert result.rewrites == [Stack_Rewrite(path="src/api.js", line=1, before="http://localhost:8081")]
    assert result.problem is None


def test_stack_scan_ignores_comments_tests_and_own_port(tmp_path):
    result=scan(tmp_path, {
        "src/api.js": '// http://localhost:9999\n/* http://127.0.0.1:7777 */\n'
                      'const me="http://localhost:5173"\nconst A="http://127.0.0.1:8081"\n',
        "src/a.test.js": 'const x="http://localhost:1111"',
        "src/a.spec.ts": 'const x="http://localhost:1112"',
        "__tests__/b.js": 'const x="http://localhost:2222"',
        "node_modules/m/index.js": 'const x="http://localhost:3333"',
        "dist/app.js": 'const x="http://localhost:4444"',
        "index.html": '<!-- <script src="http://localhost:6666"></script> -->\n<div></div>',
    })

    assert result.rewrites == [Stack_Rewrite(path="src/api.js", line=4, before="http://127.0.0.1:8081")]
    assert result.problem is None


def test_stack_scan_ignores_configured_own_port(tmp_path):
    result=scan(tmp_path, {
        "vite.config.js": 'export default {\n  server: { proxy: {}, port: 4000 },\n}\n',
        "src/api.js": 'const me="http://localhost:4000"\nconst A="http://localhost:8081"',
    })

    assert result.rewrites == [Stack_Rewrite(path="src/api.js", line=2, before="http://localhost:8081")]


def test_stack_scan_own_port_from_scripts(tmp_path):
    package={"scripts": {"start": "cross-env PORT=3001 react-scripts start", "build": "react-scripts build"},
             "dependencies": {"react-scripts": "5.0.1"}}
    result=scan(tmp_path, {"src/api.js": 'a("http://localhost:3001");b("http://localhost:3000")\n'
                                         'c("http://localhost:8081")'}, package)

    assert [r.before for r in result.rewrites] == ["http://localhost:8081"]


def test_stack_scan_keeps_urls_in_strings():
    text='const u="https://a.com//x"; // c\nconst r=`/* ${a} // not`\n/* x\ny */ z=\'//\''

    result=Stack_Scan_Service.services_stack_scan_strip_comments(text)

    assert result == 'const u="https://a.com//x";     \nconst r=`/* ${a} // not`\n    \n     z=\'//\''
    assert len(result) == len(text)


def test_stack_scan_strip_comments_edges():
    strip=Stack_Scan_Service.services_stack_scan_strip_comments

    # 따옴표는 줄 끝에서 풀리고, \ 다음 글자는 건너뛰고, ':' 뒤의 // 는 주석이 아니다
    assert strip("<p>Don't</p>\n// c") == "<p>Don't</p>\n    "
    assert strip('"a\\"//b" //c') == '"a\\"//b"    '
    assert strip("url(http://x) //c") == "url(http://x)    "
    # 닫히지 않은 /* 는 주석으로 보지 않는다
    assert strip("accept=image/* x") == "accept=image/* x"
    assert strip("a //c\r\nb") == "a    \r\nb"


def test_stack_scan_two_ports(tmp_path):
    result=scan(tmp_path, {"src/a.js": 'f("http://localhost:8081")', "src/b.js": '\nf("http://localhost:9000")'})

    assert "8081" in result.problem
    assert "9000" in result.problem
    assert "src/a.js:1" in result.problem


def test_stack_scan_unchangeable_warns(tmp_path):
    result=scan(tmp_path, {"src/a.js": 'a("ws://localhost:8081")\nb(`http://localhost:${p}`)\n'
                                       "c('http://localhost:' + p)"})

    assert result.rewrites == []
    for line in (1, 2, 3):
        assert any(f"src/a.js:{line}" in warning for warning in result.warnings)


def test_stack_scan_build_vars(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const a=import.meta.env.VITE_API_URL || "http://localhost:8081"\n'
        'const { VITE_BACKEND } = import.meta.env\n'
        'const k=import.meta.env.VITE_GOOGLE_MAPS_API_KEY\n'
        'const t=import.meta.env.VITE_API_TIMEOUT\n'
        'const w=import.meta.env.VITE_WEATHER_API_URL ?? "https://api.weather.com"\n'
    )})

    assert result.build_vars == ["VITE_API_URL", "VITE_BACKEND"]
    assert result.rewrites == []
    assert result.problem is None
    for name in ("VITE_GOOGLE_MAPS_API_KEY", "VITE_API_TIMEOUT", "VITE_WEATHER_API_URL"):
        assert any(name in warning for warning in result.warnings)


def test_stack_scan_localhost_default_makes_api_var(tmp_path):
    result=scan(tmp_path, {"src/api.js": 'const h=process.env.REACT_APP_HOST || "http://localhost:8081"'}, CRA_PACKAGE)

    assert result.build_vars == ["REACT_APP_HOST"]
    assert result.rewrites == []
    assert result.problem is None


def test_stack_scan_default_positions(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const { VITE_HOST = "http://localhost:8081" } = import.meta.env\n'
        'const b=import.meta.env.VITE_BASE ? import.meta.env.VITE_BASE : "http://localhost:8081"\n'
        'const c=`${import.meta.env.VITE_ROOT || "http://localhost:8081"}/users`\n'
    )})

    assert result.build_vars == ["VITE_BASE", "VITE_HOST", "VITE_ROOT"]
    assert result.rewrites == []


def test_stack_scan_localhost_not_in_default_position_is_rewritten(tmp_path):
    # 환경변수를 읽는 것이 아니라 상수·객체 값이면 기본값 자리가 아니다. 제외 이름의 기본값도 바꿀 곳이다
    result=scan(tmp_path, {"src/api.js": (
        'const VITE_API_URL="http://localhost:8081"\n'
        'const c={ VITE_API_URL: "http://localhost:8081" }\n'
        'const v=import.meta.env.VITE_API_URL; const u="http://localhost:8081"\n'
        'const k=import.meta.env.VITE_API_TOKEN || "http://localhost:8081"\n'
    )})

    assert [r.line for r in result.rewrites] == [1, 2, 3, 4]


def test_stack_scan_other_prefix_is_not_injected(tmp_path):
    # Vite 는 REACT_APP_* 를 넣어 주지 않으므로 기본값의 주소를 바꿔야 한다
    result=scan(tmp_path, {"src/api.js": 'const h=process.env.REACT_APP_API_URL || "http://localhost:8081"'})

    assert result.build_vars == []
    assert [r.before for r in result.rewrites] == ["http://localhost:8081"]
    assert any("REACT_APP_API_URL" in warning for warning in result.warnings)


def test_stack_scan_nothing_found(tmp_path):
    result=scan(tmp_path, {"src/api.js": 'fetch("/api/x")'})

    assert result.problem == "화면이 API를 부르는 곳을 찾지 못했어요"


def test_stack_scan_framework(tmp_path):
    cases=[
        ("vite", {}, None, ("vite", "dist")),
        ("outdir", {"vite.config.js": 'export default defineConfig({ build: { outDir: "public_html" } })'}, None,
         ("vite", "public_html")),
        ("cra", {}, CRA_PACKAGE, ("cra", "build")),
        ("next", {}, NEXT_PACKAGE, ("next", "out")),
    ]

    for name, files, package, expected in cases:
        result=scan(tmp_path / name, files, package)
        assert (result.framework, result.out_dir) == expected, name


def test_stack_scan_base(tmp_path):
    api={"src/api.js": 'f("http://localhost:8081")'}

    bad=scan(tmp_path / "bad", {**api, "vite.config.js": 'export default {\n  base: "/app/",\n}'})
    assert "vite.config.js:2" in bad.problem
    assert (bad.framework, bad.out_dir) == ("vite", "dist")

    relative=scan(tmp_path / "relative", {**api, "vite.config.ts": 'export default defineConfig({ base: "./" })'})
    assert relative.problem is None
    assert any("vite.config.ts:1" in warning for warning in relative.warnings)

    for name, config in (("root", 'export default { base: "/" }'), ("empty", 'export default { base: "" }')):
        assert scan(tmp_path / name, {**api, "vite.config.js": config}).problem is None, name

    for name, config in (("var", "export default { base: process.env.BASE }"),
                         ("short", "const base='/x/'\nexport default defineConfig({ plugins: [], base })"),
                         ("arrow", 'export default defineConfig(({ mode }) => {\n  return { base: "/x/" }\n})')):
        assert scan(tmp_path / name, {**api, "vite.config.js": config}).problem is not None, name


def test_stack_scan_base_only_top_level(tmp_path):
    config=('const { base } = path.parse(__filename)\n'
            '// base: "/old/"\n'
            'export default defineConfig({\n'
            '  plugins: [pwa({ base: "/pwa/", outDir: "../x" })],\n'
            '  resolve: { alias: { base: "/src/base" } },\n'
            '  define: { note: "{ base: \'/s/\' }" },\n'
            '})\n')
    result=scan(tmp_path, {"vite.config.js": config, "src/api.js": 'f("http://localhost:8081")'})

    assert result.problem is None
    assert result.out_dir == "dist"


def test_stack_scan_out_dir_problem(tmp_path):
    values=['"../static"', "someVar", '"/abs"', '"."', '"dist; rm -rf /"', 'path.resolve(__dirname, "dist")',
            '"a/../../b"', '"-rf"']

    for index, value in enumerate(values):
        result=scan(tmp_path / str(index), {"vite.config.js": f"export default {{ build: {{ outDir: {value} }} }}"})
        assert result.problem is not None and "outDir" in result.problem, value
        assert result.out_dir == "dist", value

    result=scan(tmp_path / "ok", {"vite.config.js": "export default { build: { outDir: './web/dist/' } }"})
    assert result.out_dir == "web/dist"


def test_stack_scan_build_script_flags(tmp_path):
    base={"scripts": {"build": "vite build --base=/app/"}, "devDependencies": {"vite": "5"}}
    assert "base" in scan(tmp_path / "base", {}, base).problem

    out={"scripts": {"build": "vite build --outDir out2"}, "devDependencies": {"vite": "5"}}
    assert scan(tmp_path / "out", {}, out).out_dir == "out2"


def test_stack_scan_cra_homepage(tmp_path):
    api={"src/api.js": 'f("http://localhost:8081")'}

    bad=scan(tmp_path / "bad", api, {**CRA_PACKAGE, "homepage": "https://me.github.io/app"})
    assert "homepage" in bad.problem
    assert (bad.framework, bad.out_dir) == ("cra", "build")

    for index, homepage in enumerate(["/", "https://example.com", "https://example.com/"]):
        assert scan(tmp_path / str(index), api, {**CRA_PACKAGE, "homepage": homepage}).problem is None, homepage

    assert scan(tmp_path / "rel", api, {**CRA_PACKAGE, "homepage": "."}).problem is None
    assert scan(tmp_path / "odd", api, {**CRA_PACKAGE, "homepage": "http://["}).problem is not None


def test_stack_scan_config_problem_comes_first(tmp_path):
    result=scan(tmp_path, {"vite.config.js": 'export default { base: "/app/" }',
                           "src/a.js": 'f("http://localhost:8081");f("http://localhost:9000")'})

    assert "base" in result.problem


def test_stack_scan_broken_package(tmp_path):
    for index, content in enumerate(["{ not json", "[1]", '{"scripts": 3, "dependencies": []}', "[" * 100000]):
        result=scan(tmp_path / str(index), {"package.json": content, "src/api.js": 'f("http://localhost:8081")'})
        assert result.framework == "vite", index
        assert len(result.rewrites) == 1, index


def test_stack_scan_not_utf8_warns(tmp_path):
    result=scan(tmp_path, {"src/bad.js": b"\xff\xfe\x00f", "src/api.js": 'f("http://localhost:8081")'})

    assert any("src/bad.js" in warning for warning in result.warnings)
    assert len(result.rewrites) == 1


def test_stack_scan_skips_symlinks(tmp_path, monkeypatch):
    real=os.path.islink
    monkeypatch.setattr(os.path, "islink", lambda p: os.path.basename(p) in ("linked.js", "linkdir") or real(p))

    result=scan(tmp_path, {"src/linked.js": 'f("http://localhost:1111")',
                           "linkdir/a.js": 'f("http://localhost:2222")',
                           "src/api.js": 'f("http://localhost:8081")'})

    assert [r.path for r in result.rewrites] == ["src/api.js"]


def test_stack_scan_size_and_count_limits(tmp_path):
    big='f("http://localhost:1111")' + " " * 200_000
    files={f"public/{i:04d}.js": "x" for i in range(600)}
    result=scan(tmp_path, {**files, "src/big.js": big, "src/api.js": 'f("http://localhost:8081")'})

    assert [r.path for r in result.rewrites] == ["src/api.js"]
    assert any("src/big.js" in warning for warning in result.warnings)
    assert any("500" in warning for warning in result.warnings)


def test_stack_scan_too_many_places(tmp_path):
    result=scan(tmp_path, {"src/a.js": 'f("http://localhost:8081")\n' * 3000})

    assert "너무 많" in result.problem
    assert len(result.rewrites) <= 2000


def test_stack_scan_hostile_long_lines_finish(tmp_path):
    # 조각마다 폴더를 따로 둔다 - 한 폴더면 앞 파일이 개수 상한에 걸려 뒤 파일을 읽지 않는다
    pieces=["VITE_A ", "'\\", "\\'", "/* ", "VITE_API_URL ?", "VITE_API_URL ||", "http://localhost:", "`",
            "{ VITE_A =", "{ base ", "port:{ ", "{ ] ", "{ port, ", "    ",
            "window.a.VITE_A ", "{ VITE_A = window ", "VITE_A ||\n", "VITE_A ||\n\n\n", "io(new URL(http://localhost:1 "]
    started=time.monotonic()

    for index, piece in enumerate(pieces):
        long_line="localhost " + piece * (190_000 // len(piece))
        scan(tmp_path / str(index), {"src/a.js": long_line, "vite.config.js": long_line})

    assert time.monotonic() - started < 30


def test_stack_scan_flag_variable_is_not_api(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const a=import.meta.env.VITE_USE_PROD ? "https://api.myapp.com" : "http://localhost:8081"\n'
        'const b=import.meta.env.VITE_MODE_FLAG === "true" && PROD || "http://localhost:8081"\n'
        'const c=import.meta.env.VITE_LOCAL != "1" ?? "http://localhost:8081"\n'
        'const d=import.meta.env.VITE_FLAG && custom || "http://localhost:8081"\n'
        'const e=(import.meta.env.VITE_STAGE ? stage : other) || "http://localhost:8081"\n'
    )})

    assert result.build_vars == []
    assert [r.line for r in result.rewrites] == [1, 2, 3, 4, 5]


def test_stack_scan_optional_chaining_keeps_default(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const h=import.meta.env?.VITE_HOST?.trim() || "http://localhost:8081"\n'
        'const i=import.meta.env.VITE_ONE ?? import.meta.env.VITE_TWO ?? "http://localhost:8081"\n'
    )})

    assert result.build_vars == ["VITE_HOST", "VITE_ONE", "VITE_TWO"]
    assert result.rewrites == []


def test_stack_scan_odd_port_value_does_not_raise(tmp_path):
    result=scan(tmp_path, {"vite.config.js": 'export default { server: { port: "²" } }',
                           "src/api.js": 'f("http://localhost:8081")'})

    assert len(result.rewrites) == 1


def test_stack_scan_lone_surrogate_stays_serializable(tmp_path):
    # json.dumps 가 짝 없는 대리 문자를 \u 표기로 적으므로 package.json 자체는 정상 파일이다
    surrogate=chr(0xD800)

    homepage=scan(tmp_path / "cra", {}, {**CRA_PACKAGE, "homepage": f"https://a.com/{surrogate}"})
    assert "homepage" in homepage.problem
    homepage.model_dump_json()

    flag={"scripts": {"build": f"vite build --base=/{surrogate}/"}, "devDependencies": {"vite": "5"}}
    base=scan(tmp_path / "vite", {}, flag)
    assert "base" in base.problem
    base.model_dump_json()


def test_stack_scan_key_suffix_is_not_api(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'a(import.meta.env.VITE_FIREBASE_APIKEY)\n'
        'b(import.meta.env.VITE_API_CLIENTSECRET)\n'
        'c(import.meta.env.VITE_APITOKEN)\n'
    )})

    assert result.build_vars == []
    for name in ("VITE_FIREBASE_APIKEY", "VITE_API_CLIENTSECRET", "VITE_APITOKEN"):
        assert any(name in warning for warning in result.warnings)


def test_stack_scan_wrapped_default(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const w=import.meta.env.VITE_WEATHER_API_URL ??\r\n  "https://api.weather.com"\r\n'
        'const h=import.meta.env.VITE_HOST ||\r\n\r\n  // dev\r\n  "http://localhost:8081"\r\n'
    )})

    assert result.build_vars == ["VITE_HOST"]
    assert result.rewrites == []
    assert any("VITE_WEATHER_API_URL" in warning for warning in result.warnings)


def test_stack_scan_runtime_config_is_not_build_var(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const a=window._env_.VITE_API_URL || "http://localhost:8081"\n'
        'const b=globalThis.config?.["VITE_SERVER_URL"] ?? "http://localhost:8081"\n'
        'const c=(window as any).env.VITE_BACKEND || "http://localhost:8081"\n'
        'const { VITE_API_BASE = "http://localhost:8081" } = window.env\n'
    )})

    assert result.build_vars == []
    assert [r.line for r in result.rewrites] == [1, 2, 3, 4]


def test_stack_scan_window_elsewhere_on_line_keeps_build_var(tmp_path):
    result=scan(tmp_path, {"src/api.js": 'window.api = window.base || import.meta.env.VITE_API_URL'})

    assert result.build_vars == ["VITE_API_URL"]


def test_stack_scan_skips_e2e_and_preview_port(tmp_path):
    result=scan(tmp_path, {
        "e2e/a.js": 'f("http://localhost:1111")',
        "cypress/support.js": 'f("http://localhost:2222")',
        "playwright.config.ts": 'f("http://localhost:3333")',
        "cypress.config.js": 'f("http://localhost:4444")',
        "src/api.js": 'f("http://localhost:4173")\nf("http://localhost:8081")',
    })

    assert [(r.path, r.line) for r in result.rewrites] == [("src/api.js", 2)]
    assert result.problem is None

    cra=scan(tmp_path / "cra", {"src/api.js": 'f("http://localhost:4173")'}, CRA_PACKAGE)
    assert [r.before for r in cra.rewrites] == ["http://localhost:4173"]


def test_stack_scan_risky_rewrite_warns(tmp_path):
    result=scan(tmp_path, {"src/api.js": (
        'const s=io("http://localhost:8081")\n'
        'const u=new URL("/a", "http://localhost:8081")\n'
        'radio("http://localhost:8081")\n'
    )})

    assert [r.line for r in result.rewrites] == [1, 2, 3]
    risky=[warning for warning in result.warnings if "/api" in warning]
    assert [warning.split(" ")[0] for warning in risky] == ["src/api.js:1", "src/api.js:2"]


@pytest.mark.parametrize("key", ["dependencies", "devDependencies"])
def test_stack_scan_sveltekit_problem_ranks_with_config(tmp_path, key):
    package={"scripts": {"build": "vite build"}, key: {"@sveltejs/kit": "2", "vite": "5"}}
    result=scan(tmp_path, {"vite.config.js": 'export default { base: "/sub/" }',
                           "src/api.js": 'a("http://localhost:8081");b("http://localhost:9000")'}, package)

    assert "SvelteKit 화면은 아직 함께 배포할 수 없어요" in result.problem
    assert (result.framework, result.out_dir) == ("vite", "dist")
