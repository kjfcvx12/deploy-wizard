import { Link, Navigate } from 'react-router-dom'

import { useAuth } from './AuthProvider.jsx'
import { meViewState } from './authLogic.js'

// 내 정보 화면들(/me, /me/tokens, /me/delete)의 문지기 - RequireAuth 밖이라 스스로 본다. 끝난 뒤 결과 화면(ended)은 세션이 없어도 보인다
export default function MeGuard({ path, ended = false, children }) {
  const { config, configError, status, retryConfig, logoutHold } = useAuth()
  const view = meViewState({ config, configError, status, ended, hold: logoutHold, path })

  if (view.kind === 'loading') return <p className="muted">불러오는 중…</p>
  if (view.kind === 'hold') return <p className="muted">로그아웃하는 중…</p>
  if (view.kind === 'redirect') return <Navigate to={view.to} replace />

  if (view.kind === 'error') {
    return (
      <>
        <div className="notice err" style={{ marginTop: 0 }}>서버에 연결할 수 없습니다</div>
        <div className="row" style={{ marginTop: 16 }}>
          <button onClick={retryConfig}>다시 시도</button>
        </div>
      </>
    )
  }

  return children
}

// 내 정보 하위 화면 맨 위의 되돌아가기 링크
export function MeBackLink() {
  return <p className="small back-link"><Link to="/me">← 내 정보</Link></p>
}
