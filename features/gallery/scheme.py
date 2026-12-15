from pydantic import BaseModel, field_validator
from datetime import datetime
from typing import Literal

# 길이 상한 - 제목·소개·의견 본문·신고 이유
GALLERY_TITLE_MAX=60
GALLERY_DESCRIPTION_MAX=200
GALLERY_FEEDBACK_MAX=500
GALLERY_REASON_MAX=200


# 앞뒤 공백을 떼고 비었거나 상한을 넘으면 한국어로 거절한다
def gallery_text_check(value:str, label:str, max_length:int) -> str:
    value=value.strip()

    if not value:
        raise ValueError(f"{label}을(를) 입력해 주세요")
    if len(value) > max_length:
        raise ValueError(f"{label}은(는) {max_length}자까지 쓸 수 있습니다")

    return value


# 공개 켜기·수정 입력 - 제목·한 줄 소개
class Gallery_Publish(BaseModel):
    title: str
    description: str

    @field_validator("title")
    @classmethod
    def title_check(cls, value:str) -> str:
        return gallery_text_check(value, "제목", GALLERY_TITLE_MAX)

    @field_validator("description")
    @classmethod
    def description_check(cls, value:str) -> str:
        return gallery_text_check(value, "소개", GALLERY_DESCRIPTION_MAX)


# 공개 카드 - 공개 허용 목록만 담는다 (레포 주소·오류·계정·이메일·d_id 는 넣지 않는다)
class Gallery_Card(BaseModel):
    g_l_id: int
    title: str
    description: str
    language: str | None = None
    url: str | None = None
    state: Literal['running', 'stopped', 'unresponsive']
    published_at: datetime
    feedback_count: int = 0
    screenshot_url: str | None = None
    author_nick: str = ""
    like_count: int = 0
    view_count: int = 0
    liked_by_me: bool = False
    # 신고로 숨겨진 글 - 내 글 탭(scope=mine)에서만 true 가 나온다
    hidden: bool = False


# 의견 한 건 - 작성자는 표시 이름만, 답글은 replies 로 묶는다
class Gallery_Feedback_Read(BaseModel):
    f_id: int
    kind: str
    body: str
    author_label: str
    author_nick: str = ""
    created_at: datetime
    hidden: bool = False
    mine: bool = False
    replies: list["Gallery_Feedback_Read"] = []


# 공개 상세 - 카드 + 의견 목록
class Gallery_Detail(Gallery_Card):
    feedbacks: list[Gallery_Feedback_Read] = []
    is_owner: bool = False
    # 주인이 볼 때만 채운다 - 상세에서 바로 고칠 때 쓰는 배포 번호
    owner_deploy_id: int | None = None


# 주인이 보는 내 공개 상태 (배포 상세용)
class Gallery_Mine(BaseModel):
    is_public: bool
    g_l_id: int | None = None
    title: str | None = None
    description: str | None = None
    state: Literal['running', 'stopped', 'unresponsive'] | None = None
    feedback_count: int = 0
    hidden: bool = False
    screenshot_url: str | None = None


# 리드미로 미리 채운 제목·소개 초안 (고쳐서 게시한다, 소개는 비어 있을 수 있다)
class Prefill_Draft(BaseModel):
    title: str
    description: str


# 의견 쓰기 입력
class Feedback_Create(BaseModel):
    kind: Literal['comment', 'suggestion']
    body: str
    parent_id: int | None = None

    @field_validator("body")
    @classmethod
    def body_check(cls, value:str) -> str:
        return gallery_text_check(value, "의견", GALLERY_FEEDBACK_MAX)


# 신고 입력 - 이유는 없어도(null) 되지만 적었다면 공백만은 안 된다
class Report_Create(BaseModel):
    reason: str | None = None

    @field_validator("reason")
    @classmethod
    def reason_check(cls, value:str | None) -> str | None:
        if value is None:
            return None

        return gallery_text_check(value, "신고 이유", GALLERY_REASON_MAX)



# 내 글 한 줄의 통계 - 카드의 수와 같은 값
class Gallery_Stat_Item(BaseModel):
    g_l_id: int
    title: str
    like_count: int = 0
    view_count: int = 0
    feedback_count: int = 0
    hidden: bool = False


# 내 글 합계
class Gallery_Stat_Total(BaseModel):
    listings: int = 0
    like_count: int = 0
    view_count: int = 0
    feedback_count: int = 0


# 내 글 통계 - 글별 + 합계
class Gallery_Stats(BaseModel):
    items: list[Gallery_Stat_Item] = []
    total: Gallery_Stat_Total = Gallery_Stat_Total()
