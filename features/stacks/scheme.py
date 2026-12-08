from pydantic import BaseModel


# 빌드용 복사본에서 "/api" 로 바꿀 주소 한 곳 - path 는 화면 폴더 기준
class Stack_Rewrite(BaseModel):
    path: str
    line: int
    before: str


# 개발 서버 중계 규칙 하나 - strip 이면 접두사를 떼고 넘긴다
class Stack_Proxy(BaseModel):
    prefix: str
    strip: bool = False


# 화면 폴더를 읽은 결과
class Stack_Front(BaseModel):
    # vite|cra|next
    framework: str
    out_dir: str = "dist"
    rewrites: list[Stack_Rewrite] = []
    # 빌드 때 "/api" 를 넣을 변수
    build_vars: list[str] = []
    proxy: list[Stack_Proxy] = []
    cra_proxy: bool = False
    warnings: list[str] = []
    # 있으면 함께 배포를 제안하지 않는다 (파일:줄 포함)
    problem: str | None = None
