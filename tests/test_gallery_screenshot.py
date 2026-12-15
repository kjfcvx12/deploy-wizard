import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from shared.settings import settings
from shared.proc import Proc_Error

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, users_make, publish, listing_row

from features.gallery import screenshot
from features.gallery.screenshot import screenshot_target_ok, screenshot_capture


# M11 자동 캡처 - 주소 검사와 잠긴 Docker 인자 (실제 Docker 는 쓰지 않는다)

PUBLIC_IP="93.184.216.34"
URL="https://abc123.ecs.ap-northeast-2.on.aws/"


# 가짜 DNS - 주어진 IP 들로 해석한다
def resolver_of(*ips:str):
    def resolve(host, port, *args, **kwargs):
        return [(2, 1, 6, "", (ip, 443)) for ip in ips]

    return resolve


@pytest.mark.parametrize("url", ["http://abc.on.aws/", "ftp://abc.on.aws/", "abc.on.aws", ""])
def test_target_rejects_http(url):
    assert screenshot_target_ok(url, resolver_of(PUBLIC_IP)) is False


@pytest.mark.parametrize("url", ["https://example.com/", "https://evil.com/.on.aws", "https://on.aws.evil.com/", "https://x.notaws.com/",
                                 "https://user@abc.on.aws/", "https://abc.on.aws:8443/"])
def test_target_rejects_non_on_aws_host(url):
    assert screenshot_target_ok(url, resolver_of(PUBLIC_IP)) is False


@pytest.mark.parametrize("ip", ["169.254.169.254", "10.0.0.5", "127.0.0.1", "192.168.1.1", "172.16.0.1", "::1", "fd00::1", "fe80::1"])
def test_target_rejects_private_and_link_local_ip(ip):
    assert screenshot_target_ok(URL, resolver_of(ip)) is False
    # 하나라도 사설이면 거절한다
    assert screenshot_target_ok(URL, resolver_of(PUBLIC_IP, ip)) is False


def test_target_rejects_unresolvable_or_empty():
    def boom(*args, **kwargs):
        raise OSError("no dns")

    assert screenshot_target_ok(URL, boom) is False
    assert screenshot_target_ok(URL, resolver_of()) is False


def test_target_accepts_public_on_aws():
    assert screenshot_target_ok(URL, resolver_of(PUBLIC_IP)) is True
    assert screenshot_target_ok("https://abc.on.aws", resolver_of(PUBLIC_IP, "2606:4700::1")) is True


# 가짜 runner - 받은 인자를 기록하고 출력 폴더에 파일을 쓴 척한다
def runner_writing(calls:list, content:bytes=b"png"):
    def run(args, **kwargs):
        calls.append((args, kwargs))
        if args[:2] == ["docker", "run"]:
            mount=args[args.index("-v") + 1]
            host_dir=mount.rsplit(":/out", 1)[0]
            if content:
                from pathlib import Path
                (Path(host_dir) / "shot.png").write_bytes(content)
        return ""

    return run


# 컨테이너 인자가 잠겨 있다
def test_capture_builds_locked_down_docker_args(tmp_path):
    calls=[]
    out=tmp_path / "1.png"

    assert screenshot_capture(URL, out, runner_writing(calls), resolver_of(PUBLIC_IP)) is True
    assert out.read_bytes() == b"png"

    args, kwargs=calls[0]
    assert args[:3] == ["docker", "run", "--rm"]
    assert "--read-only" in args
    assert any(a.startswith("--memory=") for a in args)
    assert any(a.startswith("--cpus=") for a in args)
    assert "--cap-drop=ALL" in args
    assert "--security-opt=no-new-privileges" in args
    assert "--privileged" not in args
    assert not any(a.startswith("--network") or a == "--net" for a in args)
    assert "--pid=host" not in args
    # 마운트는 출력 폴더 하나뿐이고 호스트 루트가 아니다
    assert args.count("-v") == 1
    mount=args[args.index("-v") + 1]
    assert mount.endswith(":/out") and not mount.startswith("/:")
    assert not any(a.startswith("--mount") for a in args)
    # 주소가 그대로 마지막 인자로, DNS 는 검사한 IP 로 고정
    assert URL in args
    assert f"abc123.ecs.ap-northeast-2.on.aws:{PUBLIC_IP}" in args[args.index("--add-host") + 1]
    assert kwargs["timeout"] <= 30


# 검사에 걸린 주소는 컨테이너를 띄우지 않는다
def test_capture_skips_container_for_bad_target(tmp_path):
    calls=[]
    assert screenshot_capture(URL, tmp_path / "1.png", runner_writing(calls), resolver_of("10.0.0.1")) is False
    assert calls == []


# 실패·시간 초과·빈 파일은 False (컨테이너는 이름으로 지운다)
def test_capture_failure_returns_false(tmp_path):
    def failing(args, **kwargs):
        if args[:2] == ["docker", "run"]:
            raise Proc_Error("시간 초과")
        return ""

    assert screenshot_capture(URL, tmp_path / "1.png", failing, resolver_of(PUBLIC_IP)) is False
    assert screenshot_capture(URL, tmp_path / "2.png", runner_writing([], b""), resolver_of(PUBLIC_IP)) is False
    assert not (tmp_path / "1.png").exists()


@pytest_asyncio.fixture
async def client(monkeypatch, tmp_path):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "gallery_dir", str(tmp_path / "gallery"))
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 캡처가 켜져 있고 성공하면 경로가 저장된다
@pytest.mark.asyncio
async def test_publish_triggers_capture_and_saves_path(client, monkeypatch):
    monkeypatch.setattr(settings, "screenshot_enabled", True)
    seen=[]

    def fake_capture(url, out_path, *args, **kwargs):
        seen.append(url)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"png")
        return True

    monkeypatch.setattr(screenshot, "screenshot_capture", fake_capture)
    a, _=await users_make()
    d_id=await deploy_make(a, endpoint="https://abc.ecs.ap-northeast-2.on.aws")

    response=await publish(client, d_id, a)
    assert response.status_code == 200
    g_l_id=response.json()["g_l_id"]
    assert seen == ["https://abc.ecs.ap-northeast-2.on.aws"]
    assert (await listing_row(g_l_id)).screenshot_path == f"{g_l_id}.png"


# 캡처가 실패하거나 터져도 게시는 성공하고 화면만 없다
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["false", "raise"])
async def test_capture_failure_returns_false_and_publish_still_succeeds(client, monkeypatch, mode):
    monkeypatch.setattr(settings, "screenshot_enabled", True)

    def fake_capture(url, out_path, *args, **kwargs):
        if mode == "raise":
            raise RuntimeError("docker 없음")
        return False

    monkeypatch.setattr(screenshot, "screenshot_capture", fake_capture)
    a, _=await users_make()
    d_id=await deploy_make(a, endpoint="https://abc.ecs.ap-northeast-2.on.aws")

    response=await publish(client, d_id, a)
    assert response.status_code == 200
    assert (await listing_row(response.json()["g_l_id"])).screenshot_path is None


# 꺼져 있으면 캡처를 시도하지 않는다 (기본값)
@pytest.mark.asyncio
async def test_capture_off_by_default(client, monkeypatch):
    assert settings.screenshot_enabled is False
    monkeypatch.setattr(screenshot, "screenshot_capture", lambda *a, **k: pytest.fail("호출되면 안 됨"))
    a, _=await users_make()
    d_id=await deploy_make(a, endpoint="https://abc.ecs.ap-northeast-2.on.aws")

    assert (await publish(client, d_id, a)).status_code == 200
