from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database import get_db
from shared.masking import mask_text

from features.auth.services import Auth_Service
from features.deploys.services import Deploy_Service

from features.gallery.crud import Gallery_Crud
from features.gallery.labels import gallery_label_build
from features.gallery.models import Gallery_Listing, Feedback
from features.gallery.scheme import (Gallery_Publish, Gallery_Card, Gallery_Detail, Gallery_Feedback_Read, Gallery_Mine,
                                     GALLERY_TITLE_MAX, GALLERY_DESCRIPTION_MAX)


# 한 쪽에 싣는 카드 수와, 걸러져 모자랄 때 한 번에 더 읽는 줄 수
GALLERY_PAGE_SIZE=20
GALLERY_BATCH_SIZE=40

# 공개 목록에서 빼는 배포 상태 - 삭제 중이거나 삭제됨 (읽을 때 배포 상태로 판정한다)
GALLERY_DEAD_STATUSES=("deleting", "deleted")

MESSAGE_NOT_PUBLISHABLE="실행 중인 서비스만 공개할 수 있습니다. 서비스가 실행 중이고 주소가 있을 때 다시 시도해 주세요"
MESSAGE_NOT_FOUND="공개된 서비스가 없습니다"
MESSAGE_NOT_PUBLIC="이 배포는 공개 중이 아닙니다"
MESSAGE_PAT_GALLERY="개인 토큰으로는 갤러리 공개 설정을 바꿀 수 없습니다. 로그인해서 바꿔 주세요"
MESSAGE_UNPUBLISHED="공개를 껐습니다. 이 서비스에 달린 의견도 함께 지워졌습니다"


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
    def services_gallery_card(db_listing:Gallery_Listing, info:dict, state:str, feedback_count:int) -> Gallery_Card:
        return Gallery_Card(g_l_id=db_listing.g_l_id, title=db_listing.title, description=db_listing.description, language=info["language"],
                            url=Gallery_Service.services_gallery_url(info, state), state=state,
                            published_at=db_listing.published_at, feedback_count=feedback_count)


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


    # 공개 목록 - 최신순 최대 20장. 숨김·죽은 배포를 거르고, 모자라면 다음 묶음을 더 읽어 채운다
    @staticmethod
    async def services_gallery_list(db:AsyncSession, after:int | None) -> list[Gallery_Card]:
        picked=[]
        cursor=after

        try:
            while len(picked) < GALLERY_PAGE_SIZE:
                rows=await Gallery_Crud.crud_listing_list(db, cursor, GALLERY_BATCH_SIZE)

                if not rows:
                    break

                infos=await Deploy_Service.services_deploy_gallery_info(db, [row.d_id for row in rows])

                for row in rows:
                    state=Gallery_Service.services_gallery_state(infos.get(row.d_id))

                    if state is not None:
                        picked.append((row, infos[row.d_id], state))

                    if len(picked) == GALLERY_PAGE_SIZE:
                        break

                cursor=rows[-1].g_l_id

                if len(rows) < GALLERY_BATCH_SIZE:
                    break

            counts=await Gallery_Crud.crud_feedback_count_visible(db, [row.g_l_id for row, _info, _state in picked])
            return [Gallery_Service.services_gallery_card(row, info, state, counts[row.g_l_id]) for row, info, state in picked]

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 목록 조회 실패 :{mask_text(str(e))[:200]}")


    # 의견을 보는 사람 기준으로 거르고 답글을 부모 밑에 묶는다 - 숨김(또는 숨긴 부모의 답글)은 작성자·주인에게만 hidden=true 로 보인다
    @staticmethod
    def services_gallery_feedback_tree(feedbacks:list[Feedback], owner_u_id:int, viewer_u_id:int | None) -> list[Gallery_Feedback_Read]:
        labels=gallery_label_build(owner_u_id, [feedback.u_id for feedback in feedbacks])
        by_id={feedback.f_id: feedback for feedback in feedbacks}

        # 이 의견이 숨겨졌는가 - 자기가 숨김이거나 부모가 숨김
        def is_hidden(feedback:Feedback) -> bool:
            parent=by_id.get(feedback.parent_id) if feedback.parent_id is not None else None
            return feedback.status == 'hidden' or (parent is not None and parent.status == 'hidden')

        # 보는 사람에게 보이는가
        def is_shown(feedback:Feedback) -> bool:
            return not is_hidden(feedback) or viewer_u_id is not None and viewer_u_id in (feedback.u_id, owner_u_id)

        # 의견 한 건 읽기 모양
        def item(feedback:Feedback, replies:list[Gallery_Feedback_Read]) -> Gallery_Feedback_Read:
            return Gallery_Feedback_Read(f_id=feedback.f_id, kind=feedback.kind, body=feedback.body, author_label=labels[feedback.u_id],
                                         created_at=feedback.created_at, hidden=is_hidden(feedback),
                                         mine=viewer_u_id is not None and viewer_u_id == feedback.u_id, replies=replies)

        tree=[]

        for feedback in feedbacks:
            if feedback.parent_id is not None or not is_shown(feedback):
                continue

            replies=[item(reply, []) for reply in feedbacks if reply.parent_id == feedback.f_id and is_shown(reply)]
            tree.append(item(feedback, replies))

        return tree


    # 공개 상세 - 숨김·삭제·없음은 404. 의견은 보는 사람 기준으로 거른다
    @staticmethod
    async def services_gallery_detail(db:AsyncSession, g_l_id:int, viewer_u_id:int | None) -> Gallery_Detail:
        try:
            db_listing=await Gallery_Crud.crud_listing_get_by_g_l_id(db, g_l_id)

            if db_listing is None or db_listing.hidden_at is not None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)

            info=(await Deploy_Service.services_deploy_gallery_info(db, [db_listing.d_id])).get(db_listing.d_id)
            state=Gallery_Service.services_gallery_state(info)

            if state is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_FOUND)

            feedbacks=await Gallery_Crud.crud_feedback_list_by_listing(db, g_l_id)
            count=(await Gallery_Crud.crud_feedback_count_visible(db, [g_l_id]))[g_l_id]
            card=Gallery_Service.services_gallery_card(db_listing, info, state, count)
            tree=Gallery_Service.services_gallery_feedback_tree(feedbacks, db_listing.u_id, viewer_u_id)

            return Gallery_Detail(**card.model_dump(), feedbacks=tree, is_owner=viewer_u_id is not None and viewer_u_id == db_listing.u_id)

        except HTTPException:
            raise

        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"갤러리 상세 조회 실패 :{mask_text(str(e))[:200]}")


    # 주인이 보는 내 공개 상태 만들기 (배포 상세용)
    @staticmethod
    async def services_gallery_mine_build(db:AsyncSession, db_listing:Gallery_Listing | None, info:dict) -> Gallery_Mine:
        if db_listing is None:
            return Gallery_Mine(is_public=False)

        count=(await Gallery_Crud.crud_feedback_count_visible(db, [db_listing.g_l_id]))[db_listing.g_l_id]
        return Gallery_Mine(is_public=True, g_l_id=db_listing.g_l_id, title=db_listing.title, description=db_listing.description,
                            state=Gallery_Service.services_gallery_state(info) or 'stopped', feedback_count=count,
                            hidden=db_listing.hidden_at is not None)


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


    # 공개 켜기·수정 - 없으면 만들고(내 배포·running·endpoint 필요), 있으면 제목·소개만 고친다 (멈춘 뒤에도 고칠 수 있다)
    @staticmethod
    async def services_gallery_publish(db:AsyncSession, d_id:int, u_id:int, body:Gallery_Publish) -> Gallery_Mine:
        try:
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


    # 공개 끄기 - 목록 줄과 달린 의견·신고가 함께 지워진다
    @staticmethod
    async def services_gallery_unpublish(db:AsyncSession, d_id:int, u_id:int) -> dict:
        try:
            await Deploy_Service.services_deploy_get_owned(db, d_id, u_id)
            db_listing=await Gallery_Crud.crud_listing_get_by_d_id(db, d_id)

            if db_listing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_NOT_PUBLIC)

            await Gallery_Crud.crud_listing_delete(db, db_listing.g_l_id)
            await db.commit()
            return {"message": MESSAGE_UNPUBLISHED}

        except HTTPException:
            raise

        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=f"공개 끄기 실패 :{mask_text(str(e))[:200]}")
