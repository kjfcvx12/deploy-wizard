import { Routes, Route, Link } from 'react-router-dom'

import LoginPage from '@features/auth/ui/LoginPage.jsx'
import RequireAuth from '@features/auth/ui/RequireAuth.jsx'
import DeployListPage from '@features/deploys/ui/DeployListPage.jsx'
import DeployDetailPage from '@features/deploys/ui/DeployDetailPage.jsx'
import DeploySettingsPage from '@features/deploys/ui/DeploySettingsPage.jsx'
import IncidentDetailPage from '@features/incidents/ui/IncidentDetailPage.jsx'
import BellLink from '@features/notifications/ui/BellLink.jsx'
import TopbarSep from './TopbarSep.jsx'
import NotificationsPage from '@features/notifications/ui/NotificationsPage.jsx'
import NotificationSettingsPage from '@features/notifications/ui/NotificationSettingsPage.jsx'
import AccountsPage from '@features/accounts/ui/AccountsPage.jsx'
import AuthNavLink from '@features/auth/ui/AuthNavLink.jsx'
import MePage from '@features/auth/ui/MePage.jsx'
import MeTokensPage from '@features/auth/ui/MeTokensPage.jsx'
import MeDeletePage from '@features/auth/ui/MeDeletePage.jsx'
import { useAuth } from '@features/auth/ui/AuthProvider.jsx'
import { topbarNavVisible } from '@features/auth/ui/authLogic.js'
import GalleryListPage from '@features/gallery/ui/GalleryListPage.jsx'
import GalleryDetailPage from '@features/gallery/ui/GalleryDetailPage.jsx'
import MyStatsPage from '@features/gallery/ui/MyStatsPage.jsx'
import MeSessionsPage from '@features/auth/ui/MeSessionsPage.jsx'
import ErrorCatalogPage from '@features/explains/ui/ErrorCatalogPage.jsx'
import ConnectGuidePage from '@features/accounts/ui/ConnectGuidePage.jsx'

// 상단 바가 있는 보통 화면들의 틀
function Shell({ children }) {
  const { config, status } = useAuth()
  // 로그인하지 않은 방문자·계정 삭제 뒤 결과 화면에서는 알림을 읽으러 나가지 않는다 (토큰 없이 부르는 일을 막는다)
  const navVisible = topbarNavVisible({ config, status })
  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">
          <img className="brand-mark" src="/favicon.png" alt="" width="22" height="22" /> AWS 자동 배포 마법사
        </Link>
        <nav className="row">
          <Link to="/gallery" className="topbar-link">갤러리</Link>
          {navVisible && <Link to="/errors" className="topbar-link">오류</Link>}
          {navVisible && <TopbarSep />}
          {navVisible && <BellLink />}
          {navVisible && <TopbarSep />}
          {navVisible && <Link to="/accounts" className="topbar-link">계정</Link>}
          <AuthNavLink />
        </nav>
      </header>

      <main className="page">{children}</main>
    </div>
  )
}

// 보통 화면들의 경로
function ShellRoutes() {
  return (
    <Routes>
      <Route path="/" element={<DeployListPage />} />
      <Route path="/deploys/:d_id" element={<DeployDetailPage />} />
      <Route path="/deploys/:d_id/settings" element={<DeploySettingsPage />} />
      <Route path="/incidents/:i_id" element={<IncidentDetailPage />} />
      <Route path="/notifications" element={<NotificationsPage />} />
      <Route path="/notification-settings" element={<NotificationSettingsPage />} />
      <Route path="/accounts" element={<AccountsPage />} />
      <Route path="/errors" element={<ErrorCatalogPage />} />
      <Route path="*" element={<p className="muted">없는 페이지입니다. <Link to="/">배포 목록으로 돌아가기</Link></p>} />
    </Routes>
  )
}

// 화면은 기능 폴더가 가지고 있고, 여기서는 경로만 잇는다
// 로그인(/login)과 안내 창(/guide/...)은 상단 바 없이 보여준다 - 안내 창은 따로 뜨는 작은 창이다
// 로그인이 필요한 서버에서는 두 곳 모두 RequireAuth 가 로그인 화면(/login)으로 보낸다
// 갤러리(/gallery, /gallery/:g_l_id)는 누구나 보는 공개 화면이라 RequireAuth 밖이고, 로그인하지 않은 방문자의 상단 바에는 [갤러리]와 로그인만 보인다
// 내 정보(/me, /me/tokens, /me/delete)는 상단 바는 있지만 RequireAuth 밖이다 - 계정 삭제·로그아웃 실패 뒤 세션이 사라져도 결과 화면이 떠 있어야 해서 각 화면이 MeGuard 로 스스로 로그인 여부를 본다
export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/guide/:kind" element={<RequireAuth><ConnectGuidePage /></RequireAuth>} />
      <Route path="/gallery" element={<Shell><GalleryListPage /></Shell>} />
      <Route path="/gallery/:g_l_id" element={<Shell><GalleryDetailPage /></Shell>} />
      <Route path="/me" element={<Shell><MePage /></Shell>} />
      <Route path="/me/gallery-stats" element={<Shell><MyStatsPage /></Shell>} />
      <Route path="/me/sessions" element={<Shell><MeSessionsPage /></Shell>} />
      <Route path="/me/tokens" element={<Shell><MeTokensPage /></Shell>} />
      <Route path="/me/delete" element={<Shell><MeDeletePage /></Shell>} />
      <Route path="*" element={<RequireAuth><Shell><ShellRoutes /></Shell></RequireAuth>} />
    </Routes>
  )
}
