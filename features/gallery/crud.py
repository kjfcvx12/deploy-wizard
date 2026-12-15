from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, func, or_
from sqlalchemy.exc import IntegrityError
from datetime import datetime

from features.gallery.models import Gallery_Listing, Feedback, Feedback_Report, Listing_Report, Gallery_Block, Gallery_Like, Gallery_View


class Gallery_Crud:

    # 배포로 목록 한 줄 찾기
    @staticmethod
    async def crud_listing_get_by_d_id(db:AsyncSession, d_id:int) -> Gallery_Listing | None:
        result=await db.execute(select(Gallery_Listing).where(Gallery_Listing.d_id == d_id))
        return result.scalars().first()


    # 목록 번호로 한 줄 찾기
    @staticmethod
    async def crud_listing_get_by_g_l_id(db:AsyncSession, g_l_id:int) -> Gallery_Listing | None:
        result=await db.execute(select(Gallery_Listing).where(Gallery_Listing.g_l_id == g_l_id))
        return result.scalars().first()


    # 목록 한 줄 만들기
    @staticmethod
    async def crud_listing_create(db:AsyncSession, data:dict) -> Gallery_Listing:
        db_listing=Gallery_Listing(**data)
        db.add(db_listing)
        await db.flush()
        return db_listing


    # 목록 한 줄 고치기 - 넘긴 값만 바꾼다
    @staticmethod
    async def crud_listing_update(db:AsyncSession, db_listing:Gallery_Listing, data:dict) -> Gallery_Listing:
        for key, value in data.items():
            setattr(db_listing, key, value)

        await db.flush()
        return db_listing


    # 목록들의 하위 행(신고·의견)을 지운다 - 지운 의견 수와 신고 수를 돌려준다
    @staticmethod
    async def crud_children_delete(db:AsyncSession, g_l_ids:list[int]) -> tuple[int, int]:
        if not g_l_ids:
            return 0, 0

        await db.execute(delete(Gallery_Like).where(Gallery_Like.g_l_id.in_(g_l_ids)))
        await db.execute(delete(Gallery_View).where(Gallery_View.g_l_id.in_(g_l_ids)))
        f_ids=select(Feedback.f_id).where(Feedback.g_l_id.in_(g_l_ids))
        reports=(await db.execute(delete(Feedback_Report).where(Feedback_Report.f_id.in_(f_ids)))).rowcount or 0
        reports+=(await db.execute(delete(Listing_Report).where(Listing_Report.g_l_id.in_(g_l_ids)))).rowcount or 0
        # 답글이 원 의견을 가리키므로 한 번에 지운다
        feedbacks=(await db.execute(delete(Feedback).where(Feedback.g_l_id.in_(g_l_ids)))).rowcount or 0
        await db.flush()
        return feedbacks, reports


    # 목록 지우기 - 의견·두 신고 표의 하위 행까지 함께 지운다 (공개 끄기)
    @staticmethod
    async def crud_listing_delete(db:AsyncSession, g_l_id:int) -> None:
        await Gallery_Crud.crud_children_delete(db, [g_l_id])
        await db.execute(delete(Gallery_Listing).where(Gallery_Listing.g_l_id == g_l_id))
        await db.flush()


    # 공개 목록 - 숨김 제외(owner_u_id 를 주면 그 사람 글만, 숨김 포함), liked_u_id 를 주면 그 사람이 좋아요 한 글만, q 가 있으면 제목·소개에 들어간 것만(LIKE 기호는 글자 그대로), sort 는 latest|likes|views (동점은 최신순). latest 는 before 보다 작은 번호만, 그 밖은 start 줄부터
    @staticmethod
    async def crud_listing_list(db:AsyncSession, before:int|None, limit:int, q:str|None=None, sort:str="latest", start:int=0,
                                owner_u_id:int|None=None, liked_u_id:int|None=None) -> list[Gallery_Listing]:
        query=select(Gallery_Listing)

        if owner_u_id is not None:
            query=query.where(Gallery_Listing.u_id == owner_u_id)
        else:
            query=query.where(Gallery_Listing.hidden_at.is_(None))

        if liked_u_id is not None:
            query=query.where(Gallery_Listing.g_l_id.in_(select(Gallery_Like.g_l_id).where(Gallery_Like.u_id == liked_u_id)))

        if q:
            query=query.where(or_(Gallery_Listing.title.icontains(q, autoescape=True), Gallery_Listing.description.icontains(q, autoescape=True)))

        if sort == "latest":
            if before is not None:
                query=query.where(Gallery_Listing.g_l_id < before)

            order=[Gallery_Listing.g_l_id.desc()]
        else:
            if sort == "likes":
                counts=select(Gallery_Like.g_l_id.label("g_l_id"), func.count().label("n")).group_by(Gallery_Like.g_l_id).subquery()
            else:
                counts=select(Gallery_View.g_l_id.label("g_l_id"), func.count().label("n")).group_by(Gallery_View.g_l_id).subquery()

            query=query.outerjoin(counts, counts.c.g_l_id == Gallery_Listing.g_l_id)
            order=[func.coalesce(counts.c.n, 0).desc(), Gallery_Listing.g_l_id.desc()]
            query=query.offset(start)

        result=await db.execute(query.order_by(*order).limit(limit))
        return result.scalars().all()


    # 사용자의 목록 전부 - 숨김 포함, 최신순 (내 글 통계용)
    @staticmethod
    async def crud_listing_list_by_owner(db:AsyncSession, u_id:int) -> list[Gallery_Listing]:
        result=await db.execute(select(Gallery_Listing).where(Gallery_Listing.u_id == u_id).order_by(Gallery_Listing.g_l_id.desc()))
        return result.scalars().all()


    # 사용자가 누른 좋아요 줄 전부 - 번호 순 (내 데이터 내려받기용)
    @staticmethod
    async def crud_like_list_by_user(db:AsyncSession, u_id:int) -> list[Gallery_Like]:
        result=await db.execute(select(Gallery_Like).where(Gallery_Like.u_id == u_id).order_by(Gallery_Like.g_k_id.asc()))
        return result.scalars().all()


    # 사용자가 쓴 의견 전부 - 번호 순 (내 데이터 내려받기용)
    @staticmethod
    async def crud_feedback_list_by_user(db:AsyncSession, u_id:int) -> list[Feedback]:
        result=await db.execute(select(Feedback).where(Feedback.u_id == u_id).order_by(Feedback.f_id.asc()))
        return result.scalars().all()


    # 목록들의 좋아요 수 - {g_l_id: 수}, 없으면 0
    @staticmethod
    async def crud_like_counts(db:AsyncSession, g_l_ids:list[int]) -> dict[int, int]:
        counts={g_l_id: 0 for g_l_id in g_l_ids}

        if g_l_ids:
            result=await db.execute(select(Gallery_Like.g_l_id, func.count()).where(Gallery_Like.g_l_id.in_(g_l_ids)).group_by(Gallery_Like.g_l_id))
            counts.update({g_l_id: n for g_l_id, n in result.all()})

        return counts


    # 사용자가 좋아요 한 목록 번호들 (g_l_ids 안에서)
    @staticmethod
    async def crud_like_mine(db:AsyncSession, u_id:int, g_l_ids:list[int]) -> set[int]:
        if not g_l_ids:
            return set()

        result=await db.execute(select(Gallery_Like.g_l_id).where(Gallery_Like.u_id == u_id, Gallery_Like.g_l_id.in_(g_l_ids)))
        return set(result.scalars().all())


    # 좋아요 토글 - 있으면 지우고 False, 없으면 만들고 True (동시에 눌려 unique 에 걸리면 이미 눌린 것으로 True)
    @staticmethod
    async def crud_like_toggle(db:AsyncSession, g_l_id:int, u_id:int) -> bool:
        result=await db.execute(delete(Gallery_Like).where(Gallery_Like.g_l_id == g_l_id, Gallery_Like.u_id == u_id))

        if (result.rowcount or 0) > 0:
            await db.flush()
            return False

        try:
            async with db.begin_nested():
                db.add(Gallery_Like(g_l_id=g_l_id, u_id=u_id))
                await db.flush()
        except IntegrityError:
            pass

        return True


    # 목록들의 접속자 수 - {g_l_id: 수}, 없으면 0
    @staticmethod
    async def crud_view_counts(db:AsyncSession, g_l_ids:list[int]) -> dict[int, int]:
        counts={g_l_id: 0 for g_l_id in g_l_ids}

        if g_l_ids:
            result=await db.execute(select(Gallery_View.g_l_id, func.count()).where(Gallery_View.g_l_id.in_(g_l_ids)).group_by(Gallery_View.g_l_id))
            counts.update({g_l_id: n for g_l_id, n in result.all()})

        return counts


    # 접속 기록 - 같은 해시·같은 날이면 False (이미 셌음), 처음이면 True
    @staticmethod
    async def crud_view_record(db:AsyncSession, g_l_id:int, viewer_hash:str, day:str) -> bool:
        try:
            async with db.begin_nested():
                db.add(Gallery_View(g_l_id=g_l_id, viewer_hash=viewer_hash, day=day))
                await db.flush()
        except IntegrityError:
            return False

        return True


    # 목록의 (목록 번호, 배포 번호) 전부 - 숨김 포함, 번호 순 (죽은 목록 청소용)
    @staticmethod
    async def crud_listing_list_all_d_ids(db:AsyncSession) -> list[tuple[int, int]]:
        result=await db.execute(select(Gallery_Listing.g_l_id, Gallery_Listing.d_id).order_by(Gallery_Listing.g_l_id.asc()))
        return [(g_l_id, d_id) for g_l_id, d_id in result.all()]


    # 의견 한 줄 만들기
    @staticmethod
    async def crud_feedback_create(db:AsyncSession, data:dict) -> Feedback:
        db_feedback=Feedback(**data)
        db.add(db_feedback)
        await db.flush()
        return db_feedback


    # 의견 한 줄 찾기
    @staticmethod
    async def crud_feedback_get(db:AsyncSession, f_id:int) -> Feedback | None:
        result=await db.execute(select(Feedback).where(Feedback.f_id == f_id))
        return result.scalars().first()


    # 목록의 의견 전부 - 오래된 것부터, 숨김도 포함 (보이기 여부는 services 가 정한다)
    @staticmethod
    async def crud_feedback_list_by_listing(db:AsyncSession, g_l_id:int) -> list[Feedback]:
        result=await db.execute(select(Feedback).where(Feedback.g_l_id == g_l_id).order_by(Feedback.f_id.asc()))
        return result.scalars().all()


    # 여러 목록의 의견 전부 - 오래된 것부터, 숨김도 포함 (보이는 수는 services 가 센다)
    @staticmethod
    async def crud_feedback_list_by_listings(db:AsyncSession, g_l_ids:list[int]) -> list[Feedback]:
        if not g_l_ids:
            return []

        result=await db.execute(select(Feedback).where(Feedback.g_l_id.in_(g_l_ids)).order_by(Feedback.f_id.asc()))
        return result.scalars().all()


    # 의견 상태 바꾸기 (visible|hidden)
    @staticmethod
    async def crud_feedback_set_status(db:AsyncSession, db_feedback:Feedback, status:str) -> Feedback:
        db_feedback.status=status
        await db.flush()
        return db_feedback


    # 사용자가 since 이후에 쓴 의견 수 (하루 상한용)
    @staticmethod
    async def crud_feedback_count_since(db:AsyncSession, u_id:int, since:datetime) -> int:
        query=select(func.count(Feedback.f_id)).where(Feedback.u_id == u_id, Feedback.created_at >= since)
        result=await db.execute(query)
        return result.scalar_one()


    # 사용자가 한 목록에 since 이후에 쓴 의견 수 (분당 상한용)
    @staticmethod
    async def crud_feedback_count_recent_in_listing(db:AsyncSession, u_id:int, g_l_id:int, since:datetime) -> int:
        query=select(func.count(Feedback.f_id)).where(Feedback.u_id == u_id, Feedback.g_l_id == g_l_id, Feedback.created_at >= since)
        result=await db.execute(query)
        return result.scalar_one()


    # 사용자가 since 이후에 쓴 가장 오래된 의견의 시각 (g_l_id 를 주면 그 목록만) - 없으면 None (다시 시도까지 남은 초 계산용)
    @staticmethod
    async def crud_feedback_oldest_since(db:AsyncSession, u_id:int, since:datetime, g_l_id:int|None=None) -> datetime | None:
        query=select(func.min(Feedback.created_at)).where(Feedback.u_id == u_id, Feedback.created_at >= since)

        if g_l_id is not None:
            query=query.where(Feedback.g_l_id == g_l_id)

        result=await db.execute(query)
        return result.scalar_one()


    # 의견 신고 - 이미 같은 사용자의 신고가 있으면 False
    @staticmethod
    async def crud_feedback_report_create(db:AsyncSession, f_id:int, u_id:int, reason:str|None) -> bool:
        result=await db.execute(select(Feedback_Report.f_r_id).where(Feedback_Report.f_id == f_id, Feedback_Report.u_id == u_id))

        if result.scalars().first() is not None:
            return False

        try:
            async with db.begin_nested():
                db.add(Feedback_Report(f_id=f_id, u_id=u_id, reason=reason))
                await db.flush()
        except IntegrityError:
            return False

        return True


    # 의견 신고자 수
    @staticmethod
    async def crud_feedback_report_count(db:AsyncSession, f_id:int) -> int:
        result=await db.execute(select(func.count(Feedback_Report.f_r_id)).where(Feedback_Report.f_id == f_id))
        return result.scalar_one()


    # 목록 신고 - 이미 같은 사용자의 신고가 있으면 False
    @staticmethod
    async def crud_listing_report_create(db:AsyncSession, g_l_id:int, u_id:int, reason:str|None) -> bool:
        result=await db.execute(select(Listing_Report.l_r_id).where(Listing_Report.g_l_id == g_l_id, Listing_Report.u_id == u_id))

        if result.scalars().first() is not None:
            return False

        try:
            async with db.begin_nested():
                db.add(Listing_Report(g_l_id=g_l_id, u_id=u_id, reason=reason))
                await db.flush()
        except IntegrityError:
            return False

        return True


    # 목록 신고자 수
    @staticmethod
    async def crud_listing_report_count(db:AsyncSession, g_l_id:int) -> int:
        result=await db.execute(select(func.count(Listing_Report.l_r_id)).where(Listing_Report.g_l_id == g_l_id))
        return result.scalar_one()


    # 차단 줄 찾기
    @staticmethod
    async def crud_block_get(db:AsyncSession, u_id:int) -> Gallery_Block | None:
        result=await db.execute(select(Gallery_Block).where(Gallery_Block.u_id == u_id))
        return result.scalars().first()


    # 차단 줄 만들기 - 이미 있으면 그 줄을 돌려준다
    @staticmethod
    async def crud_block_create(db:AsyncSession, u_id:int, reason:str|None) -> Gallery_Block:
        db_block=await Gallery_Crud.crud_block_get(db, u_id)

        if db_block is None:
            db_block=Gallery_Block(u_id=u_id, reason=reason)
            db.add(db_block)
            await db.flush()

        return db_block


    # 차단 풀기 - 지웠으면 True, 없었으면 False
    @staticmethod
    async def crud_block_delete(db:AsyncSession, u_id:int) -> bool:
        result=await db.execute(delete(Gallery_Block).where(Gallery_Block.u_id == u_id))
        await db.flush()
        return (result.rowcount or 0) > 0


    # 차단 줄 전부 - 오래된 것부터 (운영자 개요용)
    @staticmethod
    async def crud_block_list(db:AsyncSession) -> list[Gallery_Block]:
        result=await db.execute(select(Gallery_Block).order_by(Gallery_Block.g_b_id.asc()))
        return result.scalars().all()


    # 숨긴 목록 전부 - 번호 순 (운영자 개요용)
    @staticmethod
    async def crud_listing_list_hidden(db:AsyncSession) -> list[Gallery_Listing]:
        result=await db.execute(select(Gallery_Listing).where(Gallery_Listing.hidden_at.is_not(None)).order_by(Gallery_Listing.g_l_id.asc()))
        return result.scalars().all()


    # 숨긴 의견 전부 - 번호 순 (운영자 개요용)
    @staticmethod
    async def crud_feedback_list_hidden(db:AsyncSession) -> list[Feedback]:
        result=await db.execute(select(Feedback).where(Feedback.status == 'hidden').order_by(Feedback.f_id.asc()))
        return result.scalars().all()


    # 신고가 많은 목록 상위 - [(g_l_id, 신고 수)] 많은 순, 같으면 번호 순
    @staticmethod
    async def crud_listing_report_top(db:AsyncSession, limit:int) -> list[tuple[int, int]]:
        count=func.count(Listing_Report.l_r_id)
        result=await db.execute(select(Listing_Report.g_l_id, count).group_by(Listing_Report.g_l_id).order_by(count.desc(), Listing_Report.g_l_id.asc()).limit(limit))
        return [(g_l_id, reports) for g_l_id, reports in result.all()]


    # 신고가 많은 의견 상위 - [(f_id, 신고 수)] 많은 순, 같으면 번호 순
    @staticmethod
    async def crud_feedback_report_top(db:AsyncSession, limit:int) -> list[tuple[int, int]]:
        count=func.count(Feedback_Report.f_r_id)
        result=await db.execute(select(Feedback_Report.f_id, count).group_by(Feedback_Report.f_id).order_by(count.desc(), Feedback_Report.f_id.asc()).limit(limit))
        return [(f_id, reports) for f_id, reports in result.all()]


    # 사용자가 남긴 갤러리 기록 전부 지우기 (계정 삭제) - 그 사용자의 목록(하위 포함)·쓴 의견(거기 달린 답글 포함)·신고·차단. 지운 개수를 돌려준다
    @staticmethod
    async def crud_forget_user(db:AsyncSession, u_id:int) -> dict:
        g_l_ids=list((await db.execute(select(Gallery_Listing.g_l_id).where(Gallery_Listing.u_id == u_id))).scalars().all())
        feedbacks, reports=await Gallery_Crud.crud_children_delete(db, g_l_ids)

        if g_l_ids:
            await db.execute(delete(Gallery_Listing).where(Gallery_Listing.g_l_id.in_(g_l_ids)))

        # 남의 목록에 쓴 의견과 거기 달린 답글 - 신고를 먼저 지우고 답글을 의견보다 먼저 지운다
        mine=select(Feedback.f_id).where(Feedback.u_id == u_id)
        doomed=select(Feedback.f_id).where(or_(Feedback.u_id == u_id, Feedback.parent_id.in_(mine)))
        reports+=(await db.execute(delete(Feedback_Report).where(Feedback_Report.f_id.in_(doomed)))).rowcount or 0
        feedbacks+=(await db.execute(delete(Feedback).where(Feedback.parent_id.in_(mine)))).rowcount or 0
        feedbacks+=(await db.execute(delete(Feedback).where(Feedback.u_id == u_id))).rowcount or 0

        # 이 사용자가 한 신고
        reports+=(await db.execute(delete(Feedback_Report).where(Feedback_Report.u_id == u_id))).rowcount or 0
        reports+=(await db.execute(delete(Listing_Report).where(Listing_Report.u_id == u_id))).rowcount or 0

        await db.execute(delete(Gallery_Like).where(Gallery_Like.u_id == u_id))
        blocks=(await db.execute(delete(Gallery_Block).where(Gallery_Block.u_id == u_id))).rowcount or 0
        await db.flush()
        return {"listings": len(g_l_ids), "feedbacks": feedbacks, "reports": reports, "blocks": blocks}
