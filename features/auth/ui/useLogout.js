import { startTransition, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { getSessionStatus } from '@shared/ui/session.js'
import { useAuth } from './AuthProvider.jsx'
import { authApi } from './api.js'
import { LOGOUT_FAILED_STATE, afterLogoutPath, runLogout, runRetryLogout } from './authLogic.js'

// 로그아웃 한 곳 - 상단 바 [로그아웃]과 /me 의 로그아웃 실패 화면 [다시 로그아웃]이 같이 쓴다
// 서버에서 못 끝냈으면 이 브라우저는 로그아웃하되 /me 의 실패 화면으로 알린다 (주소 상태 LOGOUT_FAILED_STATE)
export function useLogout() {
  const { config, signOut, setLogoutHold } = useAuth()
  const navigate = useNavigate()
  // 실패 화면에서 서버 로그아웃을 다시 시도하는 중 / 다시 시도도 실패함
  const [retrying, setRetrying] = useState(false)
  const [retryFailed, setRetryFailed] = useState(false)

  // 화면이 떠 있는지 - 다시 로그아웃이 끝났을 때 사라진 화면에서 이동하지 않게
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 로그아웃한 뒤 갈 곳으로 (로그인이 필요한 서버는 /login, 끈 서버는 /)
  const leave = () => navigate(afterLogoutPath(config), { replace: true })

  // 로그아웃 - 붙들고 로그아웃한 뒤 떠나거나 실패 화면(/me)으로 간다
  function logout() {
    return runLogout({
      hold: () => setLogoutHold(true),
      signOut,
      leave,
      showFailed: () => navigate('/me', { replace: true, state: LOGOUT_FAILED_STATE }),
      // 라우터는 주소 변경을 startTransition 으로 그린다 - 풀기도 같은 전환에 넣어야 이동과 한 번에 그려진다
      // (급한 업데이트로 풀면 옛 주소가 붙들기 없이 먼저 그려져 RequireAuth 가 /login?next=<옛 화면> 으로 보낸다)
      release: () => startTransition(() => setLogoutHold(false)),
    })
  }

  // 실패 화면에서 서버 로그아웃만 다시 시도 - 되면 떠나고, 또 실패하면 머문다. 다른 탭에서 다시 로그인했으면 하지 않는다
  async function retryLogout() {
    setRetrying(true)
    setRetryFailed(false)
    try {
      await runRetryLogout({
        logout: () => authApi.logout(),
        getStatus: getSessionStatus,
        alive: () => alive.current,
        leave,
        failed: () => setRetryFailed(true),
      })
    } finally {
      if (alive.current) setRetrying(false)
    }
  }

  return { logout, retryLogout, retrying, retryFailed, leave }
}
