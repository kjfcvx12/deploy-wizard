import re

from features.gallery.scheme import Prefill_Draft, GALLERY_TITLE_MAX, GALLERY_DESCRIPTION_MAX


IMAGE_PATTERN=re.compile(r"!\[[^\]]*\]\([^)]*\)")
LINK_PATTERN=re.compile(r"\[([^\]]*)\]\([^)]*\)")


# 마크다운 꾸밈을 벗긴 글 - 이미지는 지우고 링크는 글자만, 강조·코드 표시는 뗀다
def readme_plain(line:str) -> str:
    line=IMAGE_PATTERN.sub("", line)
    line=LINK_PATTERN.sub(r"\1", line)
    line=re.sub(r"[*_`~]+", "", line)
    return re.sub(r"\s+", " ", line).strip()


# 한도 안에서 단어 경계로 자른다 (말줄임 없음, 공백이 없으면 한도에서 그대로)
def readme_cut(text:str, limit:int) -> str:
    if len(text) <= limit:
        return text

    cut=text[:limit]

    if not text[limit].isspace():
        space=cut.rfind(" ")
        if space > 0:
            cut=cut[:space]

    return cut.rstrip()


# 리드미 앞부분으로 제목·설명 초안 만들기 - 규칙만 쓴다. 제목은 첫 H1(없으면 저장소 이름), 설명은 첫 글 문단
def readme_prefill(readme:str | None, repo_name:str) -> Prefill_Draft:
    title=""
    paragraph=[]
    in_code=False

    for raw in (readme or "").splitlines():
        line=raw.strip()

        if line.startswith("```") or line.startswith("~~~"):
            in_code=not in_code
            continue
        if in_code:
            continue

        if line.startswith("# ") and not title:
            title=readme_plain(line[2:])
            continue

        # 빈 줄은 문단을 끝낸다
        if not line:
            if paragraph:
                break
            continue

        # 제목·표·인용·HTML·목록은 글 문단이 아니다
        if line.startswith(("#", "|", ">", "<", "- ", "* ", "+ ", "---", "===")):
            if paragraph:
                break
            continue

        plain=readme_plain(line)

        # 이미지·배지·링크뿐인 줄은 건너뛴다
        if not plain or (line.startswith(("![", "[")) and not paragraph and LINK_PATTERN.sub("", IMAGE_PATTERN.sub("", line)).strip() == ""):
            continue

        paragraph.append(plain)

    title=readme_cut(title or repo_name, GALLERY_TITLE_MAX)
    description=readme_cut(" ".join(paragraph), GALLERY_DESCRIPTION_MAX)
    return Prefill_Draft(title=title, description=description)
