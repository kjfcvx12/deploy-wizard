from fastapi import APIRouter, Depends, Query

from sqlalchemy.ext.asyncio import AsyncSession

from shared.database import get_db

from features.auth.scheme import Current_User
from features.auth.services import Auth_Service

from features.gallery.scheme import Gallery_Publish, Gallery_Card, Gallery_Detail, Gallery_Mine
from features.gallery.services import Gallery_Service


router=APIRouter(prefix='/api',tags=['Gallery'])


# GET 공개 목록 (로그인 없이, after 보다 오래된 20장)
@router.get('/gallery', response_model=list[Gallery_Card])
async def router_gallery_list(after:int|None=Query(None, ge=1), db:AsyncSession=Depends(get_db)):
    return await Gallery_Service.services_gallery_list(db, after)


# GET 공개 상세 (로그인 없이, 로그인했다면 내 의견 표시)
@router.get('/gallery/{g_l_id}', response_model=Gallery_Detail)
async def router_gallery_detail(g_l_id:int, viewer_u_id:int|None=Depends(Gallery_Service.services_gallery_viewer), db:AsyncSession=Depends(get_db)):
    return await Gallery_Service.services_gallery_detail(db, g_l_id, viewer_u_id)


# GET 내 배포의 공개 상태 (주인)
@router.get('/deploys/{d_id}/gallery', response_model=Gallery_Mine)
async def router_gallery_mine(d_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_mine(db, d_id, Gallery_Service.services_gallery_owner_id(user))


# PUT 공개 켜기·수정 (주인)
@router.put('/deploys/{d_id}/gallery', response_model=Gallery_Mine)
async def router_gallery_publish(d_id:int, body:Gallery_Publish, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_publish(db, d_id, Gallery_Service.services_gallery_owner_id(user), body)


# DELETE 공개 끄기 (주인)
@router.delete('/deploys/{d_id}/gallery')
async def router_gallery_unpublish(d_id:int, db:AsyncSession=Depends(get_db), user:Current_User=Depends(Auth_Service.services_auth_login_user)):
    return await Gallery_Service.services_gallery_unpublish(db, d_id, Gallery_Service.services_gallery_owner_id(user))
