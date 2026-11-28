import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { useAuth } from './AuthProvider.jsx'
import MeGuard from './MeGuard.jsx'
import { logoutFailedFromState, retryLogoutDisabled, safePictureUrl } from './authLogic.js'
import { useLogout } from './useLogout.js'

const LOGOUT_FAILED_TEXT = '서버에서 로그아웃하지 못했습니다. 연결되면 다시 로그아웃해 주세요.'
const LOGOUT_RETRY_FAILED_TEXT = '다시 로그아웃하지 못했습니다. 연결을 확인한 뒤 다시 시도해 주세요.'

// 내 정보의 메뉴 - 누르면 그 화면으로 간다
const ME_MENU = [
  { to: '/notification-settings', label: '알림 설정' },
  { to: '/me/tokens', label: '개인 토큰 (MCP)' },
  { to: '/me/delete', label: '계정 삭제' },
]

// 내 정보 (S-15) - 프로필과 메뉴(알림 설정·개인 토큰·계정 삭제). 상단 바 로그아웃이 서버에서 못 끝났으면 실패 화면을 세션 없이도 보인다
export default function MePage() {
  const { config, status, user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const { retryLogout, retrying, retryFailed, leave } = useLogout()
  // 상단 바 로그아웃이 넘긴 주소 상태 - 받은 즉시 이 화면의 상태로 옮기고 주소에서는 지운다 (새로고침하면 다시 뜨지 않게)
  const failedFromState = logoutFailedFromState(location.state)
  const [logoutFailed, setLogoutFailed] = useState(failedFromState)
  const ended = logoutFailed || failedFromState

  // 주소 상태를 화면 상태로 옮긴다 - 같은 차례에 바뀌어 그 사이 로그인 화면으로 튕기지 않는다
  useEffect(() => {
    if (!failedFromState) return
    setLogoutFailed(true)
    navigate(location.pathname, { replace: true, state: null })
  }, [failedFromState, location.pathname, navigate])

  return (
    <MeGuard path="/me" ended={ended}>
      {ended ? (
        <section className="card me-result">
          <h1 className="page-title">이 브라우저에서 로그아웃했습니다</h1>
          <div className="notice warn" role="alert">{LOGOUT_FAILED_TEXT}</div>
          {retryFailed && <div className="notice err" role="alert">{LOGOUT_RETRY_FAILED_TEXT}</div>}
          <div className="row" style={{ marginTop: 16 }}>
            <button onClick={retryLogout} disabled={retryLogoutDisabled({ retrying, status })}>{retrying ? '로그아웃하는 중…' : '다시 로그아웃'}</button>
            <button className="primary" onClick={leave} disabled={retrying}>
              {config?.auth_required ? '로그인 화면으로' : '처음으로'}
            </button>
          </div>
        </section>
      ) : (
        <MeMenu user={user} />
      )}
    </MeGuard>
  )
}

// 프로필 + 메뉴 줄들 - 긴 이름·이메일은 줄을 바꿔 다 보인다
function MeMenu({ user }) {
  const picture = safePictureUrl(user?.picture_url)
  return (
    <>
      <h1 className="page-title">내 정보</h1>

      <section className="card me-profile">
        <div className="me-who">
          {picture && <img className="me-photo" src={picture} alt="" width="48" height="48" referrerPolicy="no-referrer" />}
          <div className="me-id">
            {user?.name && <div className="me-name">{user.name}</div>}
            {user?.email && <div className="me-email muted">{user.email}</div>}
          </div>
        </div>
      </section>

      <nav className="card me-menu" aria-label="내 정보 메뉴">
        {ME_MENU.map((item) => (
          <Link key={item.to} className="me-menu-item" to={item.to}>
            <span>{item.label}</span>
            <span className="me-menu-arrow" aria-hidden="true">›</span>
          </Link>
        ))}
      </nav>
    </>
  )
}
