import re

# 보관 원칙 (기획서 03장) - 토큰이 로그·예외 메시지에 섞여 나가지 않게
# 로그를 DB에 넣기 전, LLM에 보내기 전에 반드시 거친다

MASK="****"

MASK_PATTERNS=[
    # GitHub 토큰
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    # AWS 액세스 키 id
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    # Anthropic 키
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    # Google API 키 (Gemini 등) - AIza 로 시작하는 39자
    re.compile(r"AIza[A-Za-z0-9_\-]{35}"),
    # url 안의 user:password@
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
    # JWT
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    # 로그인 리프레시 토큰(dwr_)·개인 토큰(dwp_)
    re.compile(r"dw[rp]_[A-Za-z0-9_\-]{20,}"),
    # Fernet 암호문 (gAAAAA 로 시작하는 긴 base64url)
    re.compile(r"gAAAAA[A-Za-z0-9_\-]{80,}={0,2}"),
]

# KEY=value 형태 (secret, token, password, key 가 이름에 들어간 것)
MASK_ASSIGN=re.compile(
    r"(?i)\b([A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|ACCESS_KEY)[A-Z0-9_]*)(\s*[=:]\s*)(\S+)"
)


def mask_text(text:str|None) -> str:
    if not text:
        return ""

    for pattern in MASK_PATTERNS:
        text=pattern.sub(MASK, text)

    text=MASK_ASSIGN.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)

    return text
