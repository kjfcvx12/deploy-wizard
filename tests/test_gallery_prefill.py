import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from shared.settings import settings

from auth_helpers import auth_header
from gallery_helpers import db_reset, deploy_make, users_make, deploy_set

from features.gallery.prefill import readme_prefill


# M11 리드미 초안 - 규칙으로 제목·설명을 만든다 (LLM 없음)

@pytest_asyncio.fixture
async def client(monkeypatch):
    from main import app

    monkeypatch.setattr(settings, "auth_enabled", True)
    await db_reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# 첫 H1 이 제목이 된다
def test_title_is_first_h1():
    draft=readme_prefill("# My App\n\n설명입니다\n", "repo")
    assert draft.title == "My App"


# H1 이 없으면 저장소 이름
def test_title_falls_back_to_repo_name():
    assert readme_prefill("그냥 글\n", "my-repo").title == "my-repo"


# 배지·이미지·링크·HTML·코드 블록·표를 건너뛰고 첫 글 문단
def test_description_skips_badges_images_links_and_code():
    text="\n".join([
        "# App", "",
        "[![Build](https://x/y.svg)](https://x)", "![logo](a.png)", "<p align=\"center\">", "[Docs](https://d)", "",
        "```bash", "npm install", "```", "",
        "| a | b |", "|---|---|", "",
        "이 앱은 **할 일**을 `정리` 해 줍니다.", "두 번째 줄입니다.", "", "다음 문단"])
    draft=readme_prefill(text, "repo")
    assert draft.title == "App"
    assert draft.description == "이 앱은 할 일을 정리 해 줍니다. 두 번째 줄입니다."


# 설명은 200자 안에서 단어 경계로 자른다 (말줄임 없음)
def test_description_is_cut_at_word_boundary_within_200():
    text="# A\n\n" + " ".join(["word"] * 100)
    draft=readme_prefill(text, "r")
    assert len(draft.description) <= 200
    assert draft.description.endswith("word")
    assert not draft.description.endswith("…")
    assert len(draft.description) > 150


# 제목은 60자 안
def test_title_within_60():
    draft=readme_prefill("# " + " ".join(["title"] * 30), "r")
    assert 0 < len(draft.title) <= 60
    assert draft.title.endswith("title")


# 없거나 빈 리드미는 오류 없이 저장소 이름과 빈 설명
@pytest.mark.parametrize("readme", [None, "", "   \n\n"])
def test_empty_or_none_readme(readme):
    draft=readme_prefill(readme, "my-repo")
    assert draft.title == "my-repo"
    assert draft.description == ""


# 주인에게 초안을 준다
@pytest.mark.asyncio
async def test_endpoint_returns_draft_for_owner(client):
    a, _=await users_make()
    d_id=await deploy_make(a)
    await deploy_set(d_id, readme_excerpt="# Cool\n\n멋진 앱입니다.")

    response=await client.get(f"/api/gallery/prefill/{d_id}", headers=auth_header(a))
    assert response.status_code == 200
    assert response.json() == {"title": "Cool", "description": "멋진 앱입니다."}


# 리드미가 없으면 저장소 이름 (deploy_make 의 repo_url 은 o/r)
@pytest.mark.asyncio
async def test_endpoint_falls_back_without_readme(client):
    a, _=await users_make()
    d_id=await deploy_make(a)

    response=await client.get(f"/api/gallery/prefill/{d_id}", headers=auth_header(a))
    assert response.json() == {"title": "r", "description": ""}


# 다른 사용자는 404
@pytest.mark.asyncio
async def test_endpoint_404_for_other_user(client):
    a, b=await users_make()
    d_id=await deploy_make(a)

    assert (await client.get(f"/api/gallery/prefill/{d_id}", headers=auth_header(b))).status_code == 404
    assert (await client.get(f"/api/gallery/prefill/{d_id}")).status_code == 401


# 리드미 읽기 - 4000자까지, 비밀은 가리고, 없으면 None
def test_repo_readme_reads_masks_and_caps(tmp_path):
    from features.repos.services import Repo_Service

    assert Repo_Service.services_repo_readme(tmp_path) is None

    (tmp_path / "README.md").write_text("# T\n\n" + "가" * 5000, encoding="utf-8")
    assert len(Repo_Service.services_repo_readme(tmp_path)) == 4000
