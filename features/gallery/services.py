import asyncio
import hashlib
import math
import re
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database import get_db, AsyncSessionLocal
from shared.masking import mask_text
from shared.settings import settings

from features.auth.scheme import Current_User
from features.auth.services import Auth_Service
from features.deploys.services import Deploy_Service

from features.gallery.crud import Gallery_Crud
from features.gallery.labels import gallery_label_build
from features.gallery.limiter import GALLERY_PUBLIC_LIMITER
from features.gallery.models import Gallery_Listing, Feedback
from features.gallery import screenshot
from features.gallery.prefill import readme_prefill
from features.gallery.scheme import (Gallery_Publish, Gallery_Card, Gallery_Detail, Gallery_Feedback_Read, Gallery_Mine, Prefill_Draft, Feedback_Create, Report_Create,
                                     Gallery_Stats, Gallery_Stat_Item, Gallery_Stat_Total,
                                     GALLERY_TITLE_MAX, GALLERY_DESCRIPTION_MAX, GALLERY_FEEDBACK_MAX, GALLERY_REASON_MAX)


# 서버가 정하는 화면 파일 이름 (경로를 섞을 수 없게)
SCREENSHOT_NAME_PATTERN=re.compile(r"^\d+\.(png|webp)$")

# 한 쪽에 싣는 카드 수와, 걸러져 모자랄 때 한 번에 더 읽는 줄 수
GALLERY_PAGE_SIZE=20
GALLERY_BATCH_SIZE=40

# 공개 목록에서 빼는 배포 상태 - 삭제 중이거나 삭제됨 (읽을 때 배포 상태로 판정한다)
GALLERY_DEAD_STATUSES=("deleting", "deleted")

MESSAGE_NOT_PUBLISHABLE="실행 중인 서비스만 공개할 수 있습니다. 서비스가 실행 중이고 주소가 있을 때 다시 시도해 주세요"
MESSAGE_LIKE_OWN="내 서비스에는 좋아요를 누를 수 없습니다"
MESSAGE_SORT_INVALID="정렬은 latest, likes, views 중 하나여야 합니다"
MESSAGE_SCOPE_INVALID="탭은 all, mine, liked 중 하나여야 합니다"
MESSAGE_LANGUAGE_INVALID="언어는 python, node, java, go, php, ruby, rust 중 하나여야 합니다"
MESSAGE_STATE_INVALID="상태는 running, stopped, unresponsive 중 하나여야 합니다"
MESSAGE_SCOPE_LOGIN="내 글과 좋아요한 글은 로그인한 뒤에 볼 수 있습니다"
MESSAGE_RECAPTURE_OFF="이 서버는 자동 화면 찍기가 꺼져 있습니다. 화면을 직접 올려 주세요"
MESSAGE_RECAPTURE_NOT_RUNNING="서비스가 실행 중일 때만 화면을 다시 찍을 수 있습니다. 실행 중이 된 뒤에 다시 시도해 주세요"
MESSAGE_RECAPTURE_STARTED="화면을 다시 찍고 있습니다. 잠시 뒤 새로고침해 주세요"
MESSAGE_RECAPTURE_WAIT="화면 다시 찍기는 1분에 한 번만 할 수 있습니다. {seconds}초 뒤에 다시 시도해 주세요"
MESSAGE_NOT_FOUND="공개된 서비스가 없습니다"
MESSAGE_SCREENSHOT_OWNER_ONLY="서비스 주인만 화면을 올릴 수 있습니다"
MESSAGE_SCREENSHOT_NONE="올라온 화면이 없습니다"
MESSAGE_NOT_PUBLIC="이 배포는 공개 중이 아닙니다"
MESSAGE_PAT_GALLERY="개인 토큰으로는 갤러리 공개 설정을 바꿀 수 없습니다. 로그인해서 바꿔 주세요"
MESSAGE_UNPUBLISHED="공개를 껐습니다. 이 서비스에 달린 의견도 함께 지워졌습니다"
MESSAGE_PAT_WRITE="개인 토큰으로는 갤러리에 쓸 수 없습니다. 로그인해서 써 주세요"
MESSAGE_BLOCKED="차단된 계정이라 의견을 쓰거나 신고할 수 없습니다. 문의가 필요하면 운영자에게 알려 주세요"
MESSAGE_HIDDEN_LOCKED="신고로 숨겨진 서비스는 공개를 끄거나 고칠 수 없습니다. 운영자가 확인할 때까지 기다려 주세요"
MESSAGE_REPLY_OWNER_ONLY="답글은 이 서비스의 주인만 달 수 있습니다"
MESSAGE_REPLY_DEPTH="답글에는 답글을 달 수 없습니다. 원래 의견에 답글을 달아 주세요"
MESSAGE_PARENT_NOT_FOUND="답글을 달 의견이 없습니다"
MESSAGE_PARENT_OTHER="다른 서비스의 의견에는 답글을 달 수 없습니다"
MESSAGE_FEEDBACK_NOT_FOUND="의견이 없습니다"
MESSAGE_OWN_LISTING_REPORT="내 서비스는 신고할 수 없습니다"
MESSAGE_HIDE_OWNER_ONLY="서비스 주인만 의견을 숨길 수 있습니다"
MESSAGE_HIDDEN_DONE="의견을 숨겼습니다"
MESSAGE_TOO_MANY_REQUESTS="요청이 너무 많습니다. {seconds}초 뒤에 다시 시도해 주세요"
MESSAGE_ADMIN_USER_NOT_FOUND="그 번호의 사용자가 없습니다"
MESSAGE_ADMIN_LISTING_NOT_FOUND="그 번호의 서비스(목록)가 없습니다"

# 전달 헤더에서 꺼낸 클라이언트 키의 최대 길이 - 한도 기록의 메모리를 묶는다
GALLERY_CLIENT_KEY_MAX=64

# 운영자 개요에서 신고 많은 순으로 보여 주는 개수
GALLERY_ADMIN_TOP=10

# 정렬 허용 목록 - 최신·좋아요·접속자
GALLERY_SORTS=("latest", "likes", "views")

# 목록 탭 - 전체·내 글·좋아요한 글 (내 글·좋아요한 글은 로그인 필요)
GALLERY_SCOPES=("all", "mine", "liked")

# 언어·상태 필터 허용 값 - 레포 판별이 내는 언어와 카드 상태
GALLERY_LANGUAGES=("python", "node", "java", "go", "php", "ruby", "rust")
GALLERY_STATES=("running", "stopped", "unresponsive")

# 검색어 최대 길이
GALLERY_QUERY_MAX=60

# 화면 다시 찍기 간격 (목록마다) 과 마지막으로 시작한 시각 - 프로세스 메모리에만 둔다
GALLERY_RECAPTURE_INTERVAL=timedelta(minutes=1)
GALLERY_RECAPTURE_LAST:dict[int, datetime]={}

# 의견 쓰기 상한의 창 - 하루, 한 목록에서 1분에 3개
GALLERY_DAILY_WINDOW=timedelta(days=1)
GALLERY_BURST_WINDOW=timedelta(minutes=1)
GALLERY_BURST_MAX=3


class Gallery_Service:

    # 지금 시각 (UTC, DB 에 맞춰 시간대 없이) - 시험이 바꿔 끼울 수 있게 한 곳에 둔다
    @staticmethod
    def services_gallery_now() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)


    # 배포 정보로 카드 상태 정하기 - 삭제 중·삭제됨·없음 None, running 이면 응답 없음(unhealthy)은 unresponsive, 나머지 running 은 running, 그 밖은 stopped
    @staticmethod
    def services_gallery_state(info:dict | None) -> str | None:
        if info is None or info["status"] in GALLERY_DEAD_STATUSES:
            return None

        if info["status"] == "running":
            return "unresponsive" if info["health_state"] == "unhealthy" else "running"

        return "stopped"


    # [열기] 주소 - 사용자가 적은 값이 아니라 배포의 endpoint 만, state 가 running 일 때만 (저장 형태가 https 면 그대로)
    @staticmethod
    def services_gallery_url(info:dict, state:str) -> str | None:
        endpoint=info["endpoint"]

        if state != "running" or not endpoint:
            return None

        return endpoint if endpoint.startswith("http") else f"https://{endpoint}"


    # 카드 한 장 만들기 - 공개 허용 필드만 담는다
    @staticmethod
    def services_gallery_card(db_listing:Gallery_Listing, info:dict, state:str, feedback_count:int, social:dict | None=None) -> Gallery_Card:
        return Gallery_Card(**(social or {}), g_l_id=db_listing.g_l_id, title=db_listing.title, description=db_listing.description, language=info["language"],
                            url=Gallery_Service.services_gallery_url(info, state), state=state,
                            published_at=db_listing.published_at, feedback_count=feedback_count, hidden=db_listing.hidden_at is not None,
                            screenshot_url=Gallery_Service.services_gallery_screenshot_url(db_listing))


    # 화면 파일 경로 - 서버가 정한 "<번호>.png|webp" 이름만 받아 gallery_dir 안으로 한정한다 (아니면 None)
    @staticmethod
    def services_gallery_screenshot_file(db_listing:Gallery_Listing) -> Path | None:
        name=db_listing.screenshot_path

        if not name or not SCREENSHOT_NAME_PATTERN.match(name):
            return None

        return settings.gallery_path / name


    # 화면 읽기 주소 - 파일이 있을 때만 (고친 시각을 ?v= 로 붙여 새 이미지를 바로 받게 한다)
    @staticmethod
    def services_gallery_screenshot_url(db_listing:Gallery_Listing) -> str | None:
        path=Gallery_Service.services_gallery_screenshot_file(db_listing)

        try:
            if path is None or not path.is_file():
                return None

            return f"/api/gallery/{db_listing.g_l_id}/screenshot?v={int(path.stat().st_mtime)}"
        except OSError:
            return None


    # 화면 올리기 (주인) - 검사·재인코딩한 WebP 를 저장하고 이전 화면 파일은 지운다. 숨김 목록은 409
    @staticmethod
    async def services_gallery_screenshot_put(db:AsyncSession, g_l_id:int, u_id:int, data:bytes) -> Gallery_Mine:
        try:
            await Gallery_Service.services_gallery_block_check(db, u_id)
            db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)
            if db_listing.u_id != u_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_SCREENSHOT_OWNER_ONLY)
            if db_listing.hidden_at is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_HIDDEN_LOCKED)

            try:
                webp=await asyncio.to_thread(screenshot.screenshot_validate_upload, data)
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

            old=Gallery_Service.services_gallery_screenshot_file(db_listing)
            file_name=f"{g_l_id}.webp"
            settings.gallery_path.mkdir(parents=True, exist_ok=True)
            (settings.gallery_path / file_name).write_bytes(webp)

            await Gallery_Crud.crud_listing_update(db, db_listing, {"screenshot_path": file_name})
            await db.commit()

            if old is not None and old.name != file_name:
                old.unlink(missing_ok=True)

            info=(await Deploy_Service.services_deploy_gallery_info(db, [db_listing.d_id]))[db_listing.d_id]
            return await Gallery_Service.services_gallery_mine_build(db, db_listing, info)

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"화면 올리기 실패 :{mask_text(str(e))[:200]}")


    # 화면 읽기 (공개) - 숨김·삭제·화면 없음은 404. (파일 경로, 이미지 종류)를 돌려준다
    @staticmethod
    async def services_gallery_screenshot_get(db:AsyncSession, g_l_id:int) -> tuple[Path, str]:
        try:
            db_listing, _info, _state=await Gallery_Service.services_gallery_listing_visible(db, g_l_id)
            path=Gallery_Service.services_gallery_screenshot_file(db_listing)

            if path is None or not path.is_file():
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_SCREENSHOT_NONE)

            return path, "image/webp" if path.suffix == ".webp" else "image/png"

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"화면 조회 실패 :{mask_text(str(e))[:200]}")


    # 요청한 쪽의 키 - 기본은 직접 연결 주소. TRUSTED_PROXY_HEADER 를 켠 때만 그 헤더의 첫 쉼표 앞 값 (헤더가 없거나 비면 직접 주소, 그것도 없으면 "unknown")
    @staticmethod
    def services_gallery_client_key(request:Request) -> str:
        direct=request.client.host if request.client is not None and request.client.host else "unknown"
        header=settings.trusted_proxy_header.strip()

        if not header:
            return direct

        first=(request.headers.get(header) or "").split(",")[0].strip()[:GALLERY_CLIENT_KEY_MAX]
        return first or direct


    # 공개 GET 상한 검사 - 넘으면 429 와 Retry-After (공개 목록·상세 라우트의 의존성). await 가 없어도 async 로 둔다: 동기 def 면 FastAPI 가 스레드풀에서 돌려 공유 기록(OrderedDict·deque)을 잠금 없이 동시에 바꾸게 된다
    @staticmethod
    async def services_gallery_public_limit(request:Request) -> None:
        wait=GALLERY_PUBLIC_LIMITER.limiter_allow(Gallery_Service.services_gallery_client_key(request))

        if wait:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=MESSAGE_TOO_MANY_REQUESTS.format(seconds=wait),
                                headers={"Retry-After": str(wait)})


    # 선택 로그인 - Authorization 이 유효하면 u_id, 아니면 None. 예외를 던지지 않는다 (공개 라우트의 의존성)
    @staticmethod
    async def services_gallery_viewer(request:Request, db:AsyncSession=Depends(get_db)) -> int | None:
        if not request.headers.get("authorization"):
            return None

        try:
            user=await Auth_Service.services_auth_bearer_user(request, db)
        except HTTPException:
            return None

        return user.u_id


    # 로그인한(액세스 토큰) 주인의 u_id - 개인 토큰은 403, 토큰이 없으면 401
    @staticmethod
    def services_gallery_owner_id(user) -> int:
        return Auth_Service.services_auth_require_access(user, MESSAGE_PAT_GALLERY)


    # 로그인한(액세스 토큰) 쓴 사람의 u_id - 개인 토큰은 403, 토큰이 없으면 401 (의견·신고·숨김 공용)
    @staticmethod
    def services_gallery_writer_id(user:Current_User) -> int:
        return Auth_Service.services_auth_require_access(user, MESSAGE_PAT_WRITE)


    # 이 의견이 숨겨졌는가 - 자기가 숨김이거나 부모가 숨김 (읽기·의견 수·신고가 모두 이 규칙을 쓴다)
    @staticmethod
    def services_gallery_feedback_hidden(feedback:Feedback, by_id:dict[int, Feedback]) -> bool:
        parent=by_id.get(feedback.parent_id) if feedback.parent_id is not None else None
        return feedback.status == 'hidden' or (parent is not None and parent.status == 'hidden')


    # 목록마다 공개 화면이 보여 주는 의견 수 - 숨기지 않은 의견과, 부모도 숨기지 않은 답글
    @staticmethod
    def services_gallery_feedback_counts(feedbacks:list[Feedback], g_l_ids:list[int]) -> dict[int, int]:
        counts={g_l_id: 0 for g_l_id in g_l_ids}
        by_id={feedback.f_id: feedback for feedback in feedbacks}

        for feedback in feedbacks:
            if feedback.g_l_id in counts and not Gallery_Service.services_gallery_feedback_hidden(feedback, by_id):
                counts[feedback.g_l_id]+=1

        return counts


    # 목록들의 의견 수를 DB 에서 읽어 센다
    @staticmethod
    async def services_gallery_counts(db:AsyncSession, g_l_ids:list[int]) -> dict[int, int]:
        feedbacks=await Gallery_Crud.crud_feedback_list_by_listings(db, g_l_ids)
        return Gallery_Service.services_gallery_feedback_counts(feedbacks, g_l_ids)


    # 공개 중인 목록 찾기 - 없음·숨김·삭제된 배포는 404. (목록 줄, 배포 정보, 카드 상태)를 돌려준다
    @staticmethod
    async def services_gallery_listing_visible(db:AsyncSession, g_l_id:int) -> tuple[Gallery_Listing, dict, str]:
        db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

        if db_listing is None or db_listing.hidden_at is not None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)

        info=(await Deploy_Service.services_deploy_gallery_info(db, [db_listing.d_id])).get(db_listing.d_id)
        state=Gallery_Service.services_gallery_state(info)

        if state is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)

        return db_listing, info, state


    # 접속자 해시 - sha256(비밀 + (사용자 번호 또는 IP+브라우저) + 날짜). 원본 IP 는 어디에도 저장하지 않는다
    @staticmethod
    def services_gallery_viewer_hash(viewer_u_id:int | None, client_key:str, user_agent:str, day:str) -> str:
        who=f"u:{viewer_u_id}" if viewer_u_id is not None else f"a:{client_key}|{user_agent}"
        return hashlib.sha256(f"{settings.secret_key or ''}|{who}|{day}".encode("utf-8")).hexdigest()


    # 카드에 붙는 게시자 별명·좋아요·접속자 값 - {g_l_id: {...}}. 별명은 auth services 로만 읽는다
    @staticmethod
    async def services_gallery_social(db:AsyncSession, listings:list[Gallery_Listing], viewer_u_id:int | None) -> dict[int, dict]:
        g_l_ids=[row.g_l_id for row in listings]
        nicks=await Auth_Service.services_auth_nick_map(db, [row.u_id for row in listings])
        likes=await Gallery_Crud.crud_like_counts(db, g_l_ids)
        views=await Gallery_Crud.crud_view_counts(db, g_l_ids)
        mine=await Gallery_Crud.crud_like_mine(db, viewer_u_id, g_l_ids) if viewer_u_id is not None else set()
        return {row.g_l_id: {"author_nick": nicks[row.u_id], "like_count": likes[row.g_l_id], "view_count": views[row.g_l_id], "liked_by_me": row.g_l_id in mine} for row in listings}


    # 공개 목록 - 최대 20장. 숨김·죽은 배포를 거르고, 모자라면 다음 묶음을 더 읽어 채운다. latest 는 after 커서, likes·views 는 이미 받은 카드 수(offset)만큼 건너뛴다
    # scope=mine 은 내 글(숨김 포함, 카드 hidden=true), liked 는 내가 좋아요 한 글(숨김·내려간 글은 빠진다). language·state 는 거른 뒤의 카드만 센다
    @staticmethod
    async def services_gallery_list(db:AsyncSession, after:int | None, viewer_u_id:int | None=None, sort:str="latest", q:str | None=None, offset:int=0,
                                    scope:str="all", language:str | None=None, state_filter:str | None=None) -> list[Gallery_Card]:
        if sort not in GALLERY_SORTS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_SORT_INVALID)
        if scope not in GALLERY_SCOPES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_SCOPE_INVALID)
        if language is not None and language not in GALLERY_LANGUAGES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_LANGUAGE_INVALID)
        if state_filter is not None and state_filter not in GALLERY_STATES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_STATE_INVALID)
        if scope != "all" and viewer_u_id is None:
            raise Auth_Service.services_auth_unauthorized()

        owner_u_id=viewer_u_id if scope == "mine" else None
        liked_u_id=viewer_u_id if scope == "liked" else None

        q=(q or "").strip()[:GALLERY_QUERY_MAX] or None
        picked=[]
        cursor=after
        scanned=0
        skip=offset if sort != "latest" else 0
        skipped=0

        try:
            while len(picked) < GALLERY_PAGE_SIZE:
                rows=await Gallery_Crud.crud_listing_list(db, cursor, GALLERY_BATCH_SIZE, q, sort, scanned, owner_u_id, liked_u_id)

                if not rows:
                    break

                infos=await Deploy_Service.services_deploy_gallery_info(db, [row.d_id for row in rows])

                for row in rows:
                    state=Gallery_Service.services_gallery_state(infos.get(row.d_id))

                    if state is None:
                        continue
                    if language is not None and infos[row.d_id]["language"] != language:
                        continue
                    if state_filter is not None and state != state_filter:
                        continue
                    if skipped < skip:
                        skipped+=1
                        continue

                    picked.append((row, infos[row.d_id], state))

                    if len(picked) == GALLERY_PAGE_SIZE:
                        break

                cursor=rows[-1].g_l_id
                scanned+=len(rows)

                if len(rows) < GALLERY_BATCH_SIZE:
                    break

            counts=await Gallery_Service.services_gallery_counts(db, [row.g_l_id for row, _info, _state in picked])
            social=await Gallery_Service.services_gallery_social(db, [row for row, _info, _state in picked], viewer_u_id)
            return [Gallery_Service.services_gallery_card(row, info, state, counts[row.g_l_id], social[row.g_l_id]) for row, info, state in picked]

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 목록 조회 실패 :{mask_text(str(e))[:200]}")


    # 의견을 보는 사람 기준으로 거르고 답글을 부모 밑에 묶는다 - 숨김(또는 숨긴 부모의 답글)은 작성자·주인에게만 hidden=true 로 보인다
    @staticmethod
    def services_gallery_feedback_tree(feedbacks:list[Feedback], owner_u_id:int, viewer_u_id:int | None, nicks:dict[int, str] | None=None) -> list[Gallery_Feedback_Read]:
        nicks=nicks or {}
        labels=gallery_label_build(owner_u_id, [feedback.u_id for feedback in feedbacks])
        by_id={feedback.f_id: feedback for feedback in feedbacks}

        # 이 의견이 숨겨졌는가
        def is_hidden(feedback:Feedback) -> bool:
            return Gallery_Service.services_gallery_feedback_hidden(feedback, by_id)

        # 보는 사람에게 보이는가
        def is_shown(feedback:Feedback) -> bool:
            return not is_hidden(feedback) or viewer_u_id is not None and viewer_u_id in (feedback.u_id, owner_u_id)

        # 의견 한 건 읽기 모양
        def item(feedback:Feedback, replies:list[Gallery_Feedback_Read]) -> Gallery_Feedback_Read:
            return Gallery_Feedback_Read(f_id=feedback.f_id, kind=feedback.kind, body=feedback.body, author_label=labels[feedback.u_id],
                                         author_nick=nicks.get(feedback.u_id, ""), created_at=feedback.created_at, hidden=is_hidden(feedback),
                                         mine=viewer_u_id is not None and viewer_u_id == feedback.u_id, replies=replies)

        tree=[]

        for feedback in feedbacks:
            if feedback.parent_id is not None or not is_shown(feedback):
                continue

            replies=[item(reply, []) for reply in feedbacks if reply.parent_id == feedback.f_id and is_shown(reply)]
            tree.append(item(feedback, replies))

        return tree


    # 공개 상세 - 숨김·삭제·없음은 404. 의견은 보는 사람 기준으로 거른다. request 가 있으면 접속을 센다 (사람당 하루 1회, 주인 본인은 안 센다)
    @staticmethod
    async def services_gallery_detail(db:AsyncSession, g_l_id:int, viewer_u_id:int | None, request:Request | None=None) -> Gallery_Detail:
        try:
            db_listing, info, state=await Gallery_Service.services_gallery_listing_visible(db, g_l_id)

            if request is not None and viewer_u_id != db_listing.u_id:
                day=Gallery_Service.services_gallery_now().strftime("%Y-%m-%d")
                user_agent=(request.headers.get("user-agent") or "")[:200]
                viewer_hash=Gallery_Service.services_gallery_viewer_hash(viewer_u_id, Gallery_Service.services_gallery_client_key(request), user_agent, day)

                if await Gallery_Crud.crud_view_record(db, g_l_id, viewer_hash, day):
                    await db.commit()

            feedbacks=await Gallery_Crud.crud_feedback_list_by_listing(db, g_l_id)
            count=Gallery_Service.services_gallery_feedback_counts(feedbacks, [g_l_id])[g_l_id]
            social=await Gallery_Service.services_gallery_social(db, [db_listing], viewer_u_id)
            card=Gallery_Service.services_gallery_card(db_listing, info, state, count, social[g_l_id])
            nicks=await Auth_Service.services_auth_nick_map(db, [feedback.u_id for feedback in feedbacks])
            tree=Gallery_Service.services_gallery_feedback_tree(feedbacks, db_listing.u_id, viewer_u_id, nicks)
            is_owner=viewer_u_id is not None and viewer_u_id == db_listing.u_id

            return Gallery_Detail(**card.model_dump(), feedbacks=tree, is_owner=is_owner, owner_deploy_id=db_listing.d_id if is_owner else None)

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 상세 조회 실패 :{mask_text(str(e))[:200]}")


    # 좋아요 토글 (로그인) - 숨김·삭제·없음은 404, 내 서비스는 409. {liked, like_count}
    @staticmethod
    async def services_gallery_like_toggle(db:AsyncSession, g_l_id:int, u_id:int) -> dict:
        try:
            db_listing, _info, _state=await Gallery_Service.services_gallery_listing_visible(db, g_l_id)

            if db_listing.u_id == u_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_LIKE_OWN)

            liked=await Gallery_Crud.crud_like_toggle(db, g_l_id, u_id)
            await db.commit()
            return {"liked": liked, "like_count": (await Gallery_Crud.crud_like_counts(db, [g_l_id]))[g_l_id]}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"좋아요 실패 :{mask_text(str(e))[:200]}")


    # 주인이 보는 내 공개 상태 만들기 (배포 상세용)
    @staticmethod
    async def services_gallery_mine_build(db:AsyncSession, db_listing:Gallery_Listing | None, info:dict) -> Gallery_Mine:
        if db_listing is None:
            return Gallery_Mine(is_public=False)

        count=(await Gallery_Service.services_gallery_counts(db, [db_listing.g_l_id]))[db_listing.g_l_id]
        return Gallery_Mine(is_public=True, g_l_id=db_listing.g_l_id, title=db_listing.title, description=db_listing.description,
                            state=Gallery_Service.services_gallery_state(info) or 'stopped', feedback_count=count,
                            hidden=db_listing.hidden_at is not None, screenshot_url=Gallery_Service.services_gallery_screenshot_url(db_listing))


    # 내 공개 상태 - 내 배포가 아니면 404
    @staticmethod
    async def services_gallery_mine(db:AsyncSession, d_id:int, u_id:int) -> Gallery_Mine:
        try:
            await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
            info=(await Deploy_Service.services_deploy_gallery_info(db, [d_id]))[d_id]
            db_listing=await Gallery_Crud.crud_listing_get_by_d_id(db, d_id)
            return await Gallery_Service.services_gallery_mine_build(db, db_listing, info)

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"공개 상태 조회 실패 :{mask_text(str(e))[:200]}")


    # 내 글 통계 - 글별 좋아요·접속자·의견 수와 합계 (카드와 같은 값, 숨김 포함, 내려간 배포의 글은 목록처럼 뺀다)
    @staticmethod
    async def services_gallery_stats(db:AsyncSession, u_id:int) -> Gallery_Stats:
        try:
            rows=await Gallery_Crud.crud_listing_list_by_owner(db, u_id)
            infos=await Deploy_Service.services_deploy_gallery_info(db, [row.d_id for row in rows])
            rows=[row for row in rows if Gallery_Service.services_gallery_state(infos.get(row.d_id)) is not None]
            g_l_ids=[row.g_l_id for row in rows]
            likes=await Gallery_Crud.crud_like_counts(db, g_l_ids)
            views=await Gallery_Crud.crud_view_counts(db, g_l_ids)
            feedbacks=await Gallery_Service.services_gallery_counts(db, g_l_ids)
            items=[Gallery_Stat_Item(g_l_id=row.g_l_id, title=row.title, like_count=likes[row.g_l_id], view_count=views[row.g_l_id],
                                     feedback_count=feedbacks[row.g_l_id], hidden=row.hidden_at is not None) for row in rows]
            total=Gallery_Stat_Total(listings=len(items), like_count=sum(i.like_count for i in items), view_count=sum(i.view_count for i in items),
                                     feedback_count=sum(i.feedback_count for i in items))
            return Gallery_Stats(items=items, total=total)

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"내 글 통계 조회 실패 :{mask_text(str(e))[:200]}")


    # 내 데이터 내려받기용 갤러리 기록 - 내 글(좋아요·접속자 수 포함)·내가 쓴 의견·내가 누른 좋아요. 남의 글에는 번호만 남기고 남의 별명·이메일은 넣지 않는다
    @staticmethod
    async def services_gallery_export(db:AsyncSession, u_id:int) -> dict:
        listings=await Gallery_Crud.crud_listing_list_by_owner(db, u_id)
        g_l_ids=[row.g_l_id for row in listings]
        likes=await Gallery_Crud.crud_like_counts(db, g_l_ids)
        views=await Gallery_Crud.crud_view_counts(db, g_l_ids)
        feedbacks=await Gallery_Crud.crud_feedback_list_by_user(db, u_id)
        liked=await Gallery_Crud.crud_like_list_by_user(db, u_id)
        return {"listings": [{"g_l_id": row.g_l_id, "d_id": row.d_id, "title": row.title, "description": row.description, "hidden": row.hidden_at is not None,
                              "like_count": likes[row.g_l_id], "view_count": views[row.g_l_id],
                              "published_at": row.published_at.isoformat() if row.published_at else None} for row in listings],
                "feedbacks": [{"f_id": row.f_id, "g_l_id": row.g_l_id, "kind": row.kind, "body": row.body, "status": row.status,
                               "created_at": row.created_at.isoformat() if row.created_at else None} for row in feedbacks],
                "likes": [{"g_l_id": row.g_l_id, "created_at": row.created_at.isoformat() if row.created_at else None} for row in liked]}


    # 게시 폼 초안 - 리드미가 있으면 제목=앱 이름, 설명=첫 글 문단, 없으면 저장소 이름. 내 배포가 아니면 404
    @staticmethod
    async def services_gallery_prefill(db:AsyncSession, d_id:int, u_id:int) -> Prefill_Draft:
        try:
            db_deploy=await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
            repo_name=db_deploy.repo_url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
            return readme_prefill(db_deploy.readme_excerpt, repo_name)

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"초안 만들기 실패 :{mask_text(str(e))[:200]}")


    # 공개 켜기·수정 - 없으면 만들고(내 배포·running·endpoint 필요), 있으면 제목·소개만 고친다 (멈춘 뒤에도 고칠 수 있다)
    @staticmethod
    async def services_gallery_publish(db:AsyncSession, d_id:int, u_id:int, body:Gallery_Publish) -> Gallery_Mine:
        try:
            # 차단된 사용자는 새로 공개하거나 고칠 수 없다 (공개 끄기는 스스로 내리는 일이라 막지 않는다)
            await Gallery_Service.services_gallery_block_check(db, u_id)
            await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
            info=(await Deploy_Service.services_deploy_gallery_info(db, [d_id]))[d_id]
            # 제목·소개는 믿지 않는 입력 - 비밀처럼 생긴 값은 가리고 길이 상한에 맞춘다 (하드 룰 6)
            data={"title": mask_text(body.title)[:GALLERY_TITLE_MAX], "description": mask_text(body.description)[:GALLERY_DESCRIPTION_MAX]}
            db_listing=await Gallery_Crud.crud_listing_get_by_d_id(db, d_id)

            if db_listing is None:
                if info["status"] != "running" or not info["endpoint"]:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_NOT_PUBLISHABLE)

                db_listing=await Gallery_Crud.crud_listing_create(db, {"d_id": d_id, "u_id": u_id, "published_at": Gallery_Service.services_gallery_now(), **data})
            else:
                if db_listing.hidden_at is not None:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_HIDDEN_LOCKED)

                await Gallery_Crud.crud_listing_update(db, db_listing, data)

            await db.commit()
            await db.refresh(db_listing)
            return await Gallery_Service.services_gallery_mine_build(db, db_listing, info)

        except HTTPException:
            raise

        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 공개 중입니다. 화면을 새로 고친 뒤 다시 시도해 주세요")

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"공개 켜기 실패 :{mask_text(str(e))[:200]}")


    # 게시 뒤 자동 캡처 (백그라운드) - 꺼져 있거나 목록·화면이 이미 있거나 주소가 안 맞으면 아무것도 하지 않는다. 어떤 실패도 밖으로 내지 않는다 (게시는 이미 성공했다)
    @staticmethod
    async def services_gallery_screenshot_auto(d_id:int) -> None:
        if not settings.screenshot_enabled:
            return None

        try:
            async with AsyncSessionLocal() as db:
                db_listing=await Gallery_Crud.crud_listing_get_by_d_id(db, d_id)
                info=(await Deploy_Service.services_deploy_gallery_info(db, [d_id])).get(d_id)

                if db_listing is None or db_listing.screenshot_path or db_listing.hidden_at is not None or info is None:
                    return None

                url=Gallery_Service.services_gallery_url(info, "running") if info["status"] == "running" else None
                if url is None:
                    return None

                file_name=f"{db_listing.g_l_id}.png"
                out_path=settings.gallery_path / file_name
                ok=await asyncio.to_thread(screenshot.screenshot_capture, url, out_path)

                if ok:
                    await Gallery_Crud.crud_listing_update(db, db_listing, {"screenshot_path": file_name})
                    await db.commit()

        except Exception:
            return None


    # 화면 다시 찍기 시작 (주인) - 주인 아님 403·없음 404·숨김 409·캡처 꺼짐 409·실행 중 아님 409·1분 안 재시도 429. 통과하면 시작 시각을 적고 메시지를 돌려준다 (실제 캡처는 백그라운드)
    @staticmethod
    async def services_gallery_recapture_start(db:AsyncSession, g_l_id:int, u_id:int) -> dict:
        try:
            await Gallery_Service.services_gallery_block_check(db, u_id)
            db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)
            if db_listing.u_id != u_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_SCREENSHOT_OWNER_ONLY)
            if db_listing.hidden_at is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_HIDDEN_LOCKED)
            if not settings.screenshot_enabled:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_RECAPTURE_OFF)

            info=(await Deploy_Service.services_deploy_gallery_info(db, [db_listing.d_id])).get(db_listing.d_id)

            if info is None or info["status"] != "running" or Gallery_Service.services_gallery_url(info, "running") is None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_RECAPTURE_NOT_RUNNING)

            now=Gallery_Service.services_gallery_now()
            last=GALLERY_RECAPTURE_LAST.get(g_l_id)

            if last is not None and now - last < GALLERY_RECAPTURE_INTERVAL:
                wait=max(1, math.ceil((last + GALLERY_RECAPTURE_INTERVAL - now).total_seconds()))
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=MESSAGE_RECAPTURE_WAIT.format(seconds=wait),
                                    headers={"Retry-After": str(wait)})

            GALLERY_RECAPTURE_LAST[g_l_id]=now
            return {"message": MESSAGE_RECAPTURE_STARTED}

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"화면 다시 찍기 실패 :{mask_text(str(e))[:200]}")


    # 화면 다시 찍기 본작업 (백그라운드) - 새로 찍는 데 성공했을 때만 화면 파일을 바꾸고 이전 파일을 지운다. 어떤 실패도 밖으로 내지 않는다
    @staticmethod
    async def services_gallery_screenshot_redo(g_l_id:int) -> None:
        if not settings.screenshot_enabled:
            return None

        try:
            async with AsyncSessionLocal() as db:
                db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

                if db_listing is None or db_listing.hidden_at is not None:
                    return None

                info=(await Deploy_Service.services_deploy_gallery_info(db, [db_listing.d_id])).get(db_listing.d_id)
                url=Gallery_Service.services_gallery_url(info, "running") if info is not None and info["status"] == "running" else None

                if url is None:
                    return None

                old=Gallery_Service.services_gallery_screenshot_file(db_listing)
                file_name=f"{g_l_id}.png"
                settings.gallery_path.mkdir(parents=True, exist_ok=True)
                ok=await asyncio.to_thread(screenshot.screenshot_capture, url, settings.gallery_path / file_name)

                if ok:
                    await Gallery_Crud.crud_listing_update(db, db_listing, {"screenshot_path": file_name})
                    await db.commit()

                    if old is not None and old.name != file_name:
                        old.unlink(missing_ok=True)

        except Exception:
            return None


    # 공개 끄기 - 목록 줄과 달린 의견·신고가 함께 지워진다
    @staticmethod
    async def services_gallery_unpublish(db:AsyncSession, d_id:int, u_id:int) -> dict:
        try:
            await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
            db_listing=await Gallery_Crud.crud_listing_get_by_d_id(db, d_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_PUBLIC)

            if db_listing.hidden_at is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MESSAGE_HIDDEN_LOCKED)

            old=Gallery_Service.services_gallery_screenshot_file(db_listing)
            await Gallery_Crud.crud_listing_delete(db, db_listing.g_l_id)
            await db.commit()

            if old is not None:
                old.unlink(missing_ok=True)

            return {"message": MESSAGE_UNPUBLISHED}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"공개 끄기 실패 :{mask_text(str(e))[:200]}")


    # 차단된 사용자면 403
    @staticmethod
    async def services_gallery_block_check(db:AsyncSession, u_id:int) -> None:
        if await Gallery_Crud.crud_block_get(db, u_id) is not None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_BLOCKED)


    # 쓰기 상한 한 가지 검사 - 창 안에 limit 개 이상 썼으면 429 와 다시 시도까지 남은 초 (Retry-After 헤더 포함)
    @staticmethod
    def services_gallery_limit_check(count:int, limit:int, oldest:datetime | None, window:timedelta, now:datetime, label:str) -> None:
        if count < limit:
            return None

        wait=window if oldest is None else oldest + window - now
        seconds=max(1, math.ceil(wait.total_seconds()))
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=f"{label} {seconds}초 뒤에 다시 시도해 주세요",
                            headers={"Retry-After": str(seconds)})


    # 의견 쓰기 - 차단 403 → 목록 404 → 답글 규칙 → 하루·1분 상한 429 → 저장. 본문은 마스킹해서 저장하고 읽기 모양으로 돌려준다
    @staticmethod
    async def services_gallery_feedback_create(db:AsyncSession, g_l_id:int, u_id:int, body:Feedback_Create) -> Gallery_Feedback_Read:
        try:
            await Gallery_Service.services_gallery_block_check(db, u_id)
            db_listing, _info, _state=await Gallery_Service.services_gallery_listing_visible(db, g_l_id)

            # 답글은 이 목록의 주인만, 같은 목록의 최상위 의견에만 (한 단계)
            if body.parent_id is not None:
                if u_id != db_listing.u_id:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_REPLY_OWNER_ONLY)

                parent=await Gallery_Crud.crud_feedback_get(db, body.parent_id)

                if parent is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_PARENT_NOT_FOUND)
                if parent.g_l_id != g_l_id:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_PARENT_OTHER)
                if parent.parent_id is not None:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_REPLY_DEPTH)

            now=Gallery_Service.services_gallery_now()
            day_since=now - GALLERY_DAILY_WINDOW
            Gallery_Service.services_gallery_limit_check(await Gallery_Crud.crud_feedback_count_since(db, u_id, day_since), settings.gallery_feedback_daily_max,
                                                         await Gallery_Crud.crud_feedback_oldest_since(db, u_id, day_since), GALLERY_DAILY_WINDOW, now,
                                                         "하루에 쓸 수 있는 의견 수를 넘었습니다.")
            burst_since=now - GALLERY_BURST_WINDOW
            Gallery_Service.services_gallery_limit_check(await Gallery_Crud.crud_feedback_count_recent_in_listing(db, u_id, g_l_id, burst_since), GALLERY_BURST_MAX,
                                                         await Gallery_Crud.crud_feedback_oldest_since(db, u_id, burst_since, g_l_id), GALLERY_BURST_WINDOW, now,
                                                         "너무 빨리 쓰고 있습니다.")

            # 본문은 믿지 않는 입력 - 비밀처럼 생긴 값은 가리고 길이 상한에 맞춘다 (하드 룰 6)
            new_feedback=await Gallery_Crud.crud_feedback_create(db, {"g_l_id": g_l_id, "u_id": u_id, "kind": body.kind, "body": mask_text(body.body)[:GALLERY_FEEDBACK_MAX],
                                                                      "parent_id": body.parent_id, "created_at": now})
            feedbacks=await Gallery_Crud.crud_feedback_list_by_listing(db, g_l_id)
            labels=gallery_label_build(db_listing.u_id, [feedback.u_id for feedback in feedbacks])
            nicks=await Auth_Service.services_auth_nick_map(db, [u_id])
            result=Gallery_Feedback_Read(f_id=new_feedback.f_id, kind=new_feedback.kind, body=new_feedback.body, author_label=labels[u_id], author_nick=nicks[u_id],
                                         created_at=new_feedback.created_at, hidden=False, mine=True, replies=[])
            await db.commit()
            return result

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"의견 쓰기 실패 :{mask_text(str(e))[:200]}")


    # 신고 이유 정리 - 없으면 None, 있으면 마스킹하고 길이 상한에 맞춘다
    @staticmethod
    def services_gallery_reason(body:Report_Create | None) -> str | None:
        if body is None or body.reason is None:
            return None

        return mask_text(body.reason)[:GALLERY_REASON_MAX]


    # 의견 신고 - 서로 다른 신고자가 기준 수가 되면 의견이 숨겨진다. 같은 사용자의 두 번째는 200 이지만 세지 않는다
    @staticmethod
    async def services_gallery_feedback_report(db:AsyncSession, f_id:int, u_id:int, body:Report_Create | None) -> dict:
        try:
            await Gallery_Service.services_gallery_block_check(db, u_id)
            db_feedback=await Gallery_Crud.crud_feedback_get(db, f_id)

            if db_feedback is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_FEEDBACK_NOT_FOUND)

            await Gallery_Service.services_gallery_listing_visible(db, db_feedback.g_l_id)
            feedbacks=await Gallery_Crud.crud_feedback_list_by_listing(db, db_feedback.g_l_id)

            # 이미 숨겨진(또는 숨긴 부모의 답글) 의견은 공개 화면에 없으니 신고할 수 없다
            if Gallery_Service.services_gallery_feedback_hidden(db_feedback, {feedback.f_id: feedback for feedback in feedbacks}):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_FEEDBACK_NOT_FOUND)

            counted=await Gallery_Crud.crud_feedback_report_create(db, f_id, u_id, Gallery_Service.services_gallery_reason(body))

            if counted and await Gallery_Crud.crud_feedback_report_count(db, f_id) >= settings.gallery_auto_hide_reports:
                await Gallery_Crud.crud_feedback_set_status(db, db_feedback, 'hidden')

            await db.commit()
            return {"counted": counted}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"의견 신고 실패 :{mask_text(str(e))[:200]}")


    # 목록 신고(피싱 방어) - 주인은 400, 서로 다른 신고자가 기준 수가 되면 목록이 숨겨진다 (hidden_at)
    @staticmethod
    async def services_gallery_listing_report(db:AsyncSession, g_l_id:int, u_id:int, body:Report_Create | None) -> dict:
        try:
            await Gallery_Service.services_gallery_block_check(db, u_id)
            db_listing, _info, _state=await Gallery_Service.services_gallery_listing_visible(db, g_l_id)

            if db_listing.u_id == u_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=MESSAGE_OWN_LISTING_REPORT)

            counted=await Gallery_Crud.crud_listing_report_create(db, g_l_id, u_id, Gallery_Service.services_gallery_reason(body))

            if counted and await Gallery_Crud.crud_listing_report_count(db, g_l_id) >= settings.gallery_auto_hide_reports:
                await Gallery_Crud.crud_listing_update(db, db_listing, {"hidden_at": Gallery_Service.services_gallery_now()})

            await db.commit()
            return {"counted": counted}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"서비스 신고 실패 :{mask_text(str(e))[:200]}")


    # 의견 숨기기 - 그 목록의 주인만 (남의 목록은 403). 이미 숨겼으면 그대로 200, 부모를 숨기면 답글은 읽을 때 같이 가려진다
    @staticmethod
    async def services_gallery_feedback_hide(db:AsyncSession, f_id:int, u_id:int) -> dict:
        try:
            db_feedback=await Gallery_Crud.crud_feedback_get(db, f_id)

            if db_feedback is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_FEEDBACK_NOT_FOUND)

            db_listing, _info, _state=await Gallery_Service.services_gallery_listing_visible(db, db_feedback.g_l_id)

            if db_listing.u_id != u_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_HIDE_OWNER_ONLY)

            await Gallery_Crud.crud_feedback_set_status(db, db_feedback, 'hidden')
            await db.commit()
            return {"message": MESSAGE_HIDDEN_DONE}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"의견 숨기기 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 사용자 차단 (의견 쓰기·신고 금지). 이미 차단됐으면 바뀐 것 없음, 없는(탈퇴한) 사용자는 404
    @staticmethod
    async def services_gallery_admin_block(db:AsyncSession, u_id:int, reason:str | None) -> dict:
        try:
            if not await Auth_Service.services_auth_user_active(db, u_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_ADMIN_USER_NOT_FOUND)

            if await Gallery_Crud.crud_block_get(db, u_id) is not None:
                return {"changed": False, "message": f"이미 차단된 사용자입니다 (u_id={u_id})"}

            await Gallery_Crud.crud_block_create(db, u_id, mask_text(reason)[:GALLERY_REASON_MAX] if reason else None)
            await db.commit()
            return {"changed": True, "message": f"차단했습니다 (u_id={u_id})"}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"차단 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 차단 풀기. 차단이 없었으면 바뀐 것 없음
    @staticmethod
    async def services_gallery_admin_unblock(db:AsyncSession, u_id:int) -> dict:
        try:
            if not await Gallery_Crud.crud_block_delete(db, u_id):
                return {"changed": False, "message": f"차단된 사용자가 아닙니다 (u_id={u_id})"}

            await db.commit()
            return {"changed": True, "message": f"차단을 풀었습니다 (u_id={u_id})"}

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"차단 풀기 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 숨긴 의견을 다시 보이게 (신고는 남긴다). 이미 보이면 바뀐 것 없음, 없는 의견은 404
    @staticmethod
    async def services_gallery_admin_unhide_feedback(db:AsyncSession, f_id:int) -> dict:
        try:
            db_feedback=await Gallery_Crud.crud_feedback_get(db, f_id)

            if db_feedback is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_FEEDBACK_NOT_FOUND)

            if db_feedback.status != 'hidden':
                return {"changed": False, "message": f"이미 보이는 의견입니다 (f_id={f_id})"}

            await Gallery_Crud.crud_feedback_set_status(db, db_feedback, 'visible')
            await db.commit()
            return {"changed": True, "message": f"의견을 다시 보이게 했습니다 (f_id={f_id})"}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"의견 숨김 풀기 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 숨긴 목록을 다시 공개 (hidden_at 만 비우고 신고는 남긴다). 이미 공개면 바뀐 것 없음, 없으면 404
    @staticmethod
    async def services_gallery_admin_unhide_listing(db:AsyncSession, g_l_id:int) -> dict:
        try:
            db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_ADMIN_LISTING_NOT_FOUND)

            if db_listing.hidden_at is None:
                return {"changed": False, "message": f"이미 공개 중인 서비스입니다 (g_l_id={g_l_id})"}

            await Gallery_Crud.crud_listing_update(db, db_listing, {"hidden_at": None})
            await db.commit()
            return {"changed": True, "message": f"서비스를 다시 공개했습니다 (g_l_id={g_l_id})"}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"서비스 숨김 풀기 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 목록을 숨긴다 (공개 목록·상세에서 빠지고 주인은 고칠 수 없다). 이미 숨겼으면 바뀐 것 없음, 없으면 404
    @staticmethod
    async def services_gallery_admin_hide_listing(db:AsyncSession, g_l_id:int) -> dict:
        try:
            db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_ADMIN_LISTING_NOT_FOUND)

            if db_listing.hidden_at is not None:
                return {"changed": False, "message": f"이미 숨긴 서비스입니다 (g_l_id={g_l_id})"}

            await Gallery_Crud.crud_listing_update(db, db_listing, {"hidden_at": Gallery_Service.services_gallery_now()})
            await db.commit()
            return {"changed": True, "message": f"서비스를 숨겼습니다 (g_l_id={g_l_id})"}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"서비스 숨기기 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 바꾸기 전에 대상의 지금 상태를 한 줄로 (보기만 할 때 쓴다). kind 는 user|feedback|listing, 없는 대상은 404
    @staticmethod
    async def services_gallery_admin_preview(db:AsyncSession, kind:str, target_id:int) -> str:
        if kind == "user":
            if not await Auth_Service.services_auth_user_active(db, target_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_ADMIN_USER_NOT_FOUND)

            blocked=await Gallery_Crud.crud_block_get(db, target_id) is not None
            return f"사용자 u_id={target_id}: 지금 {'차단됨' if blocked else '차단 안 됨'}"

        if kind == "feedback":
            db_feedback=await Gallery_Crud.crud_feedback_get(db, target_id)

            if db_feedback is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_FEEDBACK_NOT_FOUND)

            return f"의견 f_id={target_id}: 지금 {'숨김' if db_feedback.status == 'hidden' else '보임'} (신고 {await Gallery_Crud.crud_feedback_report_count(db, target_id)}명)"

        db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, target_id)

        if db_listing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_ADMIN_LISTING_NOT_FOUND)

        return f"서비스 g_l_id={target_id} ({db_listing.title}): 지금 {'숨김' if db_listing.hidden_at is not None else '공개'} (신고 {await Gallery_Crud.crud_listing_report_count(db, target_id)}명)"


    # 사용자의 갤러리 기록 지우기 (계정 삭제) - flush 만, 커밋은 호출 쪽. 지운 목록 수 + 의견 수를 돌려준다
    @staticmethod
    async def services_gallery_forget_user(db:AsyncSession, u_id:int) -> int:
        removed=await Gallery_Crud.crud_forget_user(db, u_id)
        return removed["listings"] + removed["feedbacks"]


    # 죽은 목록 청소 - 배포가 없거나 deleting|deleted 인 목록을 하위 행과 함께 지운다 (멈춤·실패 배포의 목록은 둔다). 지운 목록 수를 돌려준다
    @staticmethod
    async def services_gallery_sweep(db:AsyncSession) -> int:
        try:
            rows=await Gallery_Crud.crud_listing_list_all_d_ids(db)
            infos=await Deploy_Service.services_deploy_gallery_info(db, [d_id for _g_l_id, d_id in rows])
            dead=[g_l_id for g_l_id, d_id in rows if infos.get(d_id) is None or infos[d_id]["status"] in GALLERY_DEAD_STATUSES]

            for g_l_id in dead:
                await Gallery_Crud.crud_listing_delete(db, g_l_id)

            await db.commit()
            return len(dead)

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 청소 실패 :{mask_text(str(e))[:200]}")


    # 운영자 - 개요: 차단 목록, 숨긴 목록·의견, 신고 많은 순 상위 (읽기만)
    @staticmethod
    async def services_gallery_admin_overview(db:AsyncSession) -> dict:
        try:
            blocks=[{"u_id": block.u_id, "reason": block.reason, "created_at": block.created_at} for block in await Gallery_Crud.crud_block_list(db)]
            hidden_listings=[{"g_l_id": listing.g_l_id, "title": listing.title, "hidden_at": listing.hidden_at} for listing in await Gallery_Crud.crud_listing_list_hidden(db)]
            hidden_feedbacks=[{"f_id": feedback.f_id, "g_l_id": feedback.g_l_id, "body": feedback.body[:80]} for feedback in await Gallery_Crud.crud_feedback_list_hidden(db)]

            top_listings=[]
            for g_l_id, reports in await Gallery_Crud.crud_listing_report_top(db, GALLERY_ADMIN_TOP):
                db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)
                top_listings.append({"g_l_id": g_l_id, "title": db_listing.title if db_listing else None, "reports": reports,
                                     "hidden": db_listing is not None and db_listing.hidden_at is not None})

            top_feedbacks=[]
            for f_id, reports in await Gallery_Crud.crud_feedback_report_top(db, GALLERY_ADMIN_TOP):
                db_feedback=await Gallery_Crud.crud_feedback_get(db, f_id)
                top_feedbacks.append({"f_id": f_id, "g_l_id": db_feedback.g_l_id if db_feedback else None, "body": db_feedback.body[:80] if db_feedback else None,
                                      "reports": reports, "hidden": db_feedback is not None and db_feedback.status == 'hidden'})

            return {"blocks": blocks, "hidden_listings": hidden_listings, "hidden_feedbacks": hidden_feedbacks,
                    "top_listings": top_listings, "top_feedbacks": top_feedbacks}

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 개요 조회 실패 :{mask_text(str(e))[:200]}")
