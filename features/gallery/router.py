from fastapi import APIRouter, BackgroundTasks, Depends, Query, status

from sqlalchemy.ext.asyncio import AsyncSession

from shared.database import get_db

from features.auth.scheme import Current_User
from features.auth.services import Auth_Service

from features.gallery.scheme import Gallery_Publish, Gallery_Card, Gallery_Detail, Gallery_Mine, Prefill_Draft, Gallery_Feedback_Read, Feedback_Create, Report_Create
from features.gallery.services import Gallery_Service


router=APIRouter(prefix='/api',tags=['Gallery'])


# GET 공개 목록 (로그인 없이, after 보다 오래된 20장, IP당 분당 60회)
@router.get('/gallery', response_model=list[Gallery_Card], dependencies=[Depends(Gallery_Service.services_gallery_public_limit)])
async def router_gallery_list(after:int|None=Query(None, ge=1), db:AsyncSession=Depends(get_db)):
    return await Gallery_Service.services_gallery_list(db, after)


# GET 게시 폼 초안 (주인) - 리드미로 미리 채운 제목·소개
@router.get('/gallery/prefill/{d_id}', response_model=Prefill_Draft)
async def router_gallery_prefill(d_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_prefill(db, d_id, Gallery_Service.services_gallery_owner_id(user))


# GET 공개 상세 (로그인 없이, 로그인했다면 내 의견 표시, 목록과 같은 상한)
@router.get('/gallery/{g_l_id}', response_model=Gallery_Detail, dependencies=[Depends(Gallery_Service.services_gallery_public_limit)])
async def router_gallery_detail(g_l_id:int, viewer_u_id:int|None=Depends(Gallery_Service.services_gallery_viewer), db:AsyncSession=Depends(get_db)):
    return await Gallery_Service.services_gallery_detail(db, g_l_id, viewer_u_id)


# GET 내 배포의 공개 상태 (주인)
@router.get('/deploys/{d_id}/gallery', response_model=Gallery_Mine)
async def router_gallery_mine(d_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_mine(db, d_id, Gallery_Service.services_gallery_owner_id(user))


# PUT 공개 켜기·수정 (주인)
@router.put('/deploys/{d_id}/gallery', response_model=Gallery_Mine)
async def router_gallery_publish(d_id:int, body:Gallery_Publish, background:BackgroundTasks, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    mine=await Gallery_Service.services_gallery_publish(db, d_id, Gallery_Service.services_gallery_owner_id(user), body)
    background.add_task(Gallery_Service.services_gallery_screenshot_auto, d_id)
    return mine


# DELETE 공개 끄기 (주인)
@router.delete('/deploys/{d_id}/gallery')
async def router_gallery_unpublish(d_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_unpublish(db, d_id, Gallery_Service.services_gallery_owner_id(user))


# POST 의견 쓰기 (로그인, parent_id 가 있으면 목록 주인의 답글)
@router.post('/gallery/{g_l_id}/feedbacks', response_model=Gallery_Feedback_Read, status_code=status.HTTP_201_CREATED)
async def router_gallery_feedback_create(g_l_id:int, body:Feedback_Create, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_feedback_create(db, g_l_id, Gallery_Service.services_gallery_writer_id(user), body)


# POST 의견 신고 (로그인, 이유는 없어도 됨)
@router.post('/feedbacks/{f_id}/report')
async def router_gallery_feedback_report(f_id:int, body:Report_Create|None=None, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_feedback_report(db, f_id, Gallery_Service.services_gallery_writer_id(user), body)


# POST 목록 신고 (로그인, 주인은 불가)
@router.post('/gallery/{g_l_id}/report')
async def router_gallery_listing_report(g_l_id:int, body:Report_Create|None=None, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_listing_report(db, g_l_id, Gallery_Service.services_gallery_writer_id(user), body)


# POST 의견 숨기기 (그 목록의 주인)
@router.post('/feedbacks/{f_id}/hide')
async def router_gallery_feedback_hide(f_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_feedback_hide(db, f_id, Gallery_Service.services_gallery_writer_id(user))
