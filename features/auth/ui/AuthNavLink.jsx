import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { useAuth } from './AuthProvider.jsx'
import { topbarUserView } from './authLogic.js'
import { useLogout } from './useLogout.js'
import TopbarSep from '@shared/ui/TopbarSep.jsx'

// 상단 바 오른쪽 끝 - 로그인했으면 이름(내 정보 링크)과 [로그아웃], 로그인할 수 있을 때만 로그인, 둘 다 아니면 아무것도 그리지 않는다
// 로그아웃 훅은 늘 붙어 있는 이 컴포넌트가 가진다 (세션이 지워져 이름이 사라져도 이동을 마칠 수 있게)
export default function AuthNavLink() {
  const { config, status, user } = useAuth()
  const location = useLocation()
  const { logout } = useLogout()
  const [busy, setBusy] = useState(false)
  const view = topbarUserView({ config, status, user, path: location.pathname + location.search + location.hash })

  // 상단 바 [로그아웃] - 두 번 누르지 않게 막는다 (끝나면 다른 화면으로 가 있다)
  async function onLogout() {
    setBusy(true)
    try {
      await logout()
    } finally {
      setBusy(false)
    }
  }

  if (!view) return null
  if (view.kind === 'login') return <><TopbarSep /><Link to={view.to} className="topbar-link">{view.label}</Link></>
  return (
    <>
    <TopbarSep />
    <span className="topbar-user">
      <Link to={view.to} className="topbar-link topbar-name" title="내 정보">{view.name}</Link>
      <TopbarSep />
      <button type="button" className="topbar-logout" onClick={onLogout} disabled={busy}>{busy ? '로그아웃하는 중…' : '로그아웃'}</button>
    </span>
    </>
  )
}
