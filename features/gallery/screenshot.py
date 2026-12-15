import ipaddress
import shutil
import socket
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from shared.proc import proc_run, Proc_Error
from shared.settings import settings


# 컨테이너 안 출력 폴더와 파일 이름, 제한 시간(초)
CAPTURE_OUT_DIR="/out"
CAPTURE_FILE="shot.png"
CAPTURE_TIMEOUT=30

CAPTURE_SCRIPT=Path(__file__).resolve().parents[2] / "deploy" / "screenshot" / "capture.js"


# 주소 검사 - https, 호스트가 .on.aws 로 끝나고 (사용자 정보·다른 포트 없음), 해석된 IP 가 모두 전역 공인 주소여야 한다. 해석된 IP 목록(IPv4 먼저)을 돌려주고 안 되면 None
def screenshot_target_ips(url:str, resolver=socket.getaddrinfo) -> list[str] | None:
    try:
        parts=urlsplit(url)
        host=(parts.hostname or "").lower()

        if parts.scheme != "https" or parts.username is not None or parts.password is not None or parts.port not in (None, 443):
            return None
        if not host.endswith(".on.aws") or host == ".on.aws":
            return None

        ips=[]
        for info in resolver(host, 443):
            ip=str(info[4][0]).split("%", 1)[0]
            if not ipaddress.ip_address(ip).is_global:
                return None
            ips.append(ip)

        if not ips:
            return None

        return sorted(set(ips), key=lambda ip: ":" in ip)

    except Exception:
        return None


# 열어도 되는 주소인가 (기획: 그 배포의 .on.aws 주소만, 공인 IP 로만 해석)
def screenshot_target_ok(url:str, resolver=socket.getaddrinfo) -> bool:
    return screenshot_target_ips(url, resolver) is not None


# 컨테이너 한 번으로 한 장 찍어 out_path 에 둔다 - 성공이면 True (파일이 있고 비어 있지 않음). 어떤 실패든 False
def screenshot_capture(url:str, out_path:Path, runner=proc_run, resolver=socket.getaddrinfo) -> bool:
    ips=screenshot_target_ips(url, resolver)
    if ips is None:
        return False

    name=f"dw-shot-{uuid.uuid4().hex[:12]}"
    work_dir=Path(tempfile.mkdtemp(prefix="dw-shot-"))

    try:
        # 검사한 IP 로 DNS 를 고정한다 - 컨테이너가 다시 해석하며 사설 주소로 바뀌는 것을 막는다
        args=["docker", "run", "--rm", "-i", "--name", name, "--read-only", "--tmpfs", "/tmp:rw,size=256m",
              "--memory=1g", "--cpus=1", "--pids-limit=256", "--cap-drop=ALL", "--security-opt=no-new-privileges",
              "-v", f"{work_dir}:{CAPTURE_OUT_DIR}", "--add-host", f"{urlsplit(url).hostname}:{ips[0]}",
              settings.screenshot_image, "node", "-", url, f"{CAPTURE_OUT_DIR}/{CAPTURE_FILE}"]

        try:
            runner(args, timeout=CAPTURE_TIMEOUT, stdin_text=CAPTURE_SCRIPT.read_text(encoding="utf-8"))
        except Exception:
            # 시간 초과 등으로 클라이언트만 죽었을 수 있다 - 이름으로 컨테이너를 지운다
            try:
                runner(["docker", "rm", "-f", name], timeout=15)
            except Exception:
                pass
            return False

        shot=work_dir / CAPTURE_FILE
        if not shot.is_file() or shot.stat().st_size <= 0:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(shot), str(out_path))
        return True

    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
