from pydantic import BaseModel

from features.repos.scheme import Repo_App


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


# 함께 배포 판정
class Stack_Plan(BaseModel):
    available: bool
    reason: str | None = None
    # 화면 1 + 백엔드 1 로 갈라졌으면 available 과 상관없이 채운다
    back: Repo_App | None = None
    front: Repo_App | None = None
    read: Stack_Front | None = None


# 분석 화면에 보여 줄 요약
class Stack_Summary(BaseModel):
    available: bool
    reason: str | None = None
    back_dir: str | None = None
    back_language: str | None = None
    front_dir: str | None = None
    framework: str | None = None
    # path 는 레포 기준 ("frontend/src/api.js")
    rewrites: list[Stack_Rewrite] = []
    build_vars: list[str] = []
    proxy: list[str] = []
    warnings: list[str] = []
