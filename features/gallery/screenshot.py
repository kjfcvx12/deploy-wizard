import io
import ipaddress
import os
import shutil
import socket
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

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
    # 컨테이너 안 비특권 사용자가 쓸 수 있게 - 이 임시 폴더에는 찍은 파일 하나만 들어간다
    os.chmod(work_dir, 0o777)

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


# 올린 이미지 한도 - 1MB, 한 변 4096px, 앞부분 바이트로 종류를 가른다 (확장자는 믿지 않는다)
UPLOAD_MAX_BYTES=1024 * 1024
UPLOAD_MAX_SIDE=4096
UPLOAD_KINDS=("PNG", "JPEG", "WEBP")


# 앞부분 바이트로 본 이미지 종류 - PNG·JPEG·WEBP 가 아니면 None
def screenshot_upload_kind(data:bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"

    return None


# 올린 이미지 검사 - 허용 종류·크기를 보고 새 이미지에 픽셀만 옮겨 WebP 로 다시 인코딩한다 (EXIF 등 메타데이터 제거). 안 되면 ValueError(한국어)
def screenshot_validate_upload(data:bytes) -> bytes:
    if len(data) > UPLOAD_MAX_BYTES:
        raise ValueError("이미지는 1MB 이하만 올릴 수 있습니다")
    if screenshot_upload_kind(data) is None:
        raise ValueError("PNG, JPEG, WebP 이미지만 올릴 수 있습니다")

    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in UPLOAD_KINDS:
                raise ValueError("PNG, JPEG, WebP 이미지만 올릴 수 있습니다")
            if max(source.size) > UPLOAD_MAX_SIDE:
                raise ValueError(f"이미지는 한 변이 {UPLOAD_MAX_SIDE}px 이하여야 합니다")

            source.load()
            has_alpha=source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info
            pixels=source.convert("RGBA" if has_alpha else "RGB")

        clean=Image.new(pixels.mode, pixels.size)
        clean.paste(pixels)
        out=io.BytesIO()
        clean.save(out, "WEBP", quality=85)
        return out.getvalue()

    except ValueError:
        raise

    except Exception:
        raise ValueError("이미지를 읽을 수 없습니다. 다른 파일로 다시 올려 주세요")
