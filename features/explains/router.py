from fastapi import APIRouter, Depends

from features.auth.scheme import Current_User
from features.auth.services import Auth_Service
from features.explains.scheme import Explain_Catalog_Item
from features.explains.services import Explain_Service


router=APIRouter(prefix='/api/explains',tags=['Explains'])


# GET 배포 오류 해설 목록 - 규칙표에서 나온다 (읽기 전용, 패턴·사용자 데이터 없음)
@router.get('/catalog', response_model=list[Explain_Catalog_Item])
async def router_explain_catalog(user:Current_User=Depends(Auth_Service.services_auth_current_user)):
    return Explain_Service.services_explain_catalog()
