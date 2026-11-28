import { createContext, createElement, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useRouter, useSegments } from 'expo-router'
import { authApi, onUnauthorized } from '../api'
import { forgetPushDevice, reRegisterIfGranted, unregisterForSignOut } from '../ops/push'
import { useOnForeground } from '../hooks/useOnForeground'
import { googleSignIn, googleSignOut } from './google'
import {
  CONFIG_OFF, UNSUPPORTED_PLATFORM_TEXT, acceptConfig, afterLogoutPath, dataRequestsAllowed, normalizeConfig, reloadClearsConfigError, runBoot, runSignOut,
  shouldTryRefresh,
} from './logic'
import { loginPlatform } from './platform'
import { AuthReadyContext } from './readyContext'
import { resetTo } from './resetTo'
import {
  clearSession, getRefreshToken, getSessionStatus, getSessionUser, markBooted, refreshSession, setRefresher, setSession, settleDiscard, subscribeSession,
} from './session'
import { clearRefreshToken } from './tokenStore'
import { clearUserScopedData, switchUserScope } from './userData'

const LOGIN_FAILED_TEXT = '로그인하지 못했습니다. 잠시 뒤 다시 시도해 주세요'

// 갱신 함수를 세션에 등록한다 - 원문은 getRefreshToken() (보안 저장소 쓰기가 실패했으면 메모리의 것). 웹 번들은 쿠키라 본문이 없다
// 두 번째 인자는 늦게 와서 버린 갱신 응답의 새 리프레시를 서버에서 폐기하는 함수
export function installRefresher() {
  setRefresher(async () => authApi.refresh(await getRefreshToken()), (raw) => authApi.logout(raw))
}

// 화면보다 먼저 한 번 등록한다 - 자식 화면의 effect 가 부모보다 먼저 돌아 첫 401 재시도가 이것을 쓴다
installRefresher()

const AuthContext = createContext(null)

// 서버 설정을 읽는다 - 옛 서버(404)는 "로그인 끔", 그 밖의 실패는 던진다
async function loadConfig() {
  try {
    return normalizeConfig(await authApi.getConfig())
  } catch (e) {
    if (e?.status === 404) return CONFIG_OFF
    throw e
  }
}

// 로그인 상태를 앱 전체에 알린다 - 시작할 때 설정을 읽고 필요하면 저장된 리프레시로 조용히 세션을 되살린다
export function AuthProvider({ children }) {
  const router = useRouter()
  const segments = useSegments()
  const [config, setConfig] = useState(null)
  // 설정을 못 읽었거나 시작 갱신이 연결 문제로 끝나 로그인 여부를 정하지 못한 상태
  const [configError, setConfigError] = useState(false)
  const [status, setStatus] = useState(getSessionStatus())
  const [user, setUser] = useState(getSessionUser())
  // 가장 최근 시작 번호 - 늦게 끝난 옛 시작이 상태를 덮어쓰지 않게
  const bootSeq = useRef(0)
  // 가장 최근 설정 읽기 번호 - 시작과 다시 읽기가 겹쳐도 가장 새 것만 반영한다
  const configSeq = useRef(0)
  // 진행 중인 로그인 하나 - 연타해도 Google 창과 서버 호출은 한 번
  const signingIn = useRef(null)
  // 경로 보호가 그대로 두는 화면들 - 계정 삭제 결과·로그아웃 실패 안내처럼 세션이 지워진 뒤에도 보여야 하는 화면 (붙들기마다 표 하나, 같은 화면을 여럿이 붙들어도 된다)
  const [holds, setHolds] = useState([])
  // 콜백 안에서 쓰는 최신 값
  const latest = useRef({})
  latest.current = { config, router, segments }
  // 지금 반영된 설정 - 상태보다 먼저 바뀌어 겹친 읽기가 "아직 없다" 를 바로 알 수 있다
  const configRef = useRef(null)
  const applyConfig = useCallback((loaded) => {
    configRef.current = loaded
    setConfig(loaded)
  }, [])
  // 설정 읽기 → (필요하면) 갱신 → 첫 확인 끝내기. 다시 시도도 이 함수
  const boot = useCallback(async () => {
    bootSeq.current += 1
    const seq = bootSeq.current
    const live = () => seq === bootSeq.current
    configSeq.current += 1
    const configAt = configSeq.current
    setConfigError(false)

    const result = await runBoot({
      getConfig: () => authApi.getConfig(),
      canRefresh: async (loaded) => shouldTryRefresh({ platform: loginPlatform(), config: loaded, hasStoredRefresh: Boolean(await getRefreshToken()) }),
      refresh: refreshSession,
      getStatus: getSessionStatus,
      markBooted,
      clearStored: clearRefreshToken,
      live,
      // 더 새로 읽은 설정이 있으면 덮어쓰지 않는다 - 단 아직 설정이 없으면 받는다 (겹친 다시 읽기가 실패해도 시작의 설정은 살린다)
      onConfig: (loaded) => {
        if (!acceptConfig({ mine: configAt, latest: configSeq.current, hasConfig: Boolean(configRef.current) })) return
        applyConfig(loaded)
        // 겹친 다시 읽기가 실패해 띄운 연결 오류는 설정이 들어왔으니 거둔다
        setConfigError(false)
      },
    })
    if (result.error && live()) setConfigError(true)
  }, [applyConfig])

  // 설정을 다시 읽는다 (서버가 도중에 켜졌거나 꺼졌을 수 있다) - 실패하면 지금 설정을 둔다
  const reloadConfig = useCallback(async () => {
    configSeq.current += 1
    const configAt = configSeq.current
    try {
      const loaded = await loadConfig()
      if (acceptConfig({ mine: configAt, latest: configSeq.current, hasConfig: Boolean(configRef.current) })) {
        applyConfig(loaded)
        // 설정을 읽었으니 연결 오류 덮개를 거둔다 - 단 로그인 여부가 정해졌을 때만 (unknown 이면 거두는 순간 불러오는 중에 갇힌다)
        if (reloadClearsConfigError(getSessionStatus())) setConfigError(false)
      }
    } catch {
      // 연결이 안 되면 지금 알고 있는 설정으로 계속한다 - 아직 아는 설정이 없으면 불러오는 중에 갇히지 않게 연결 오류(다시 시도)로 알린다
      if (!configRef.current && configAt === configSeq.current) setConfigError(true)
    }
  }, [applyConfig])

  useEffect(() => {
    const unsubscribe = subscribeSession((state) => {
      setStatus(state.status)
      setUser(state.user ?? null)
      if (state.status === 'signed_in') {
        // 사용자가 바뀌었으면(만료 뒤 다른 사람이 로그인) 이전 사용자의 저장값을 먼저 지운다
        switchUserScope(state.user?.u_id).catch(() => {})
        // 로그인이 되면 이전의 연결 오류 표시는 더 이상 맞지 않는다 - 단 설정을 알 때만 (모르면 불러오는 중에 갇힌다)
        if (configRef.current) setConfigError(false)
      }
      // 로그인 만료를 받으면 설정을 다시 읽는다
      if (state.status === 'signed_out' && state.reason === 'expired') reloadConfig()
    })
    // 로그인한 적 없는 상태에서 401 을 받으면(서버가 로그인 필수로 바뀐 듯) 설정을 다시 읽는다 - 약속을 돌려줘 끝날 때까지 다시 부르지 않게 한다
    const unsubscribeUnauthorized = onUnauthorized(() => reloadConfig())
    // 구독하기 전에 바뀐 상태를 따라잡는다
    setStatus(getSessionStatus())
    setUser(getSessionUser())
    boot()
    return () => {
      unsubscribe()
      unsubscribeUnauthorized()
      // 이 시작·설정 읽기가 끝나도 상태를 건드리지 않게 한다
      bootSeq.current += 1
      configSeq.current += 1
    }
  }, [boot, reloadConfig])

  // 앱이 다시 앞으로 오면 - 로그인 상태면 아무것도 하지 않고(401 은 요청이 알아서 갱신한다), 연결 오류로 멈춰 있으면 다시 시도한다
  useOnForeground(() => {
    if (getSessionStatus() === 'signed_in') return
    if (configError) boot()
  })

  // 실제 로그인 - id_token 을 받아(네이티브는 Google 창, 웹 번들은 GIS 버튼이 준 것) 서버에 보내고 세션을 둔다. 'signed_in' | 'cancelled', 실패는 던진다
  const runSignIn = useCallback(async (webIdToken) => {
    const platform = loginPlatform()
    if (!platform) throw new Error(UNSUPPORTED_PLATFORM_TEXT)
    let idToken = typeof webIdToken === 'string' && webIdToken ? webIdToken : null
    if (!idToken) {
      const picked = await googleSignIn({ webClientId: latest.current.config?.google_client_id_web ?? null })
      if (picked?.cancelled) return 'cancelled'
      idToken = picked?.idToken
    }
    // 늦은 갱신을 폐기하는 로그아웃이 진행 중이면 먼저 끝낸다 (웹 번들: 그 응답이 새 로그인의 쿠키를 지우지 않게)
    await settleDiscard()
    const token = await authApi.loginGoogle(idToken, platform)
    await setSession(token)
    if (getSessionStatus() !== 'signed_in') throw new Error(LOGIN_FAILED_TEXT)
    // 이 기기가 알림을 받고 있었으면 새 사용자로 다시 등록한다 - 실패해도 로그인은 성공이다 (권한 창은 띄우지 않는다)
    reRegisterIfGranted().catch(() => {})
    return 'signed_in'
  }, [])

  // 로그인 - 진행 중이면 같은 약속을 돌려준다 (두 번째 누름은 새 로그인을 만들지 않는다)
  const signIn = useCallback((webIdToken) => {
    if (!signingIn.current) signingIn.current = runSignIn(webIdToken).finally(() => { signingIn.current = null })
    return signingIn.current
  }, [runSignIn])

  // 이 경로 화면을 경로 보호에서 빼 둔다(세션이 없어도 그 화면에 머문다) - 해제 함수를 돌려준다. 그 화면이 사라질 때 꼭 부른다
  // 붙들기는 여럿이 겹칠 수 있다 (목록 화면에서 로그아웃하면 이동이 끝날 때까지 목록과 /me 를 함께 붙든다)
  const holdRoute = useCallback((segment) => {
    const ticket = { segment }
    setHolds((list) => [...list, ticket])
    return () => setHolds((list) => (list.includes(ticket) ? list.filter((t) => t !== ticket) : list))
  }, [])
  const holdSegments = useMemo(() => holds.map((t) => t.segment), [holds])
  // 정해진 시간 동안만 붙든다 - 다른 화면으로 넘기는 사이(웹 번들은 다음 화면 조각을 받아 오는 동안 앞 화면이 먼저 사라진다)를 잇고, 그 화면이 자기 붙들기를 잡으면 의미가 없어진다. 해제 함수도 돌려준다
  const holdRouteFor = useCallback((segment, ms) => {
    const release = holdRoute(segment)
    const timer = setTimeout(release, ms)
    return () => { clearTimeout(timer); release() }
  }, [holdRoute])

  // 로그아웃 - 기기 해제(토큰이 살아 있을 때) → 서버 로그아웃 → 세션 → 사용자 저장값 → Google → 로그인(끔 모드는 처음) 화면. { serverLoggedOut }
  // navigate:false 면 화면 이동은 부른 화면이 한다 (서버 로그아웃 실패 안내를 보인 뒤에 보내려고)
  const signOut = useCallback(async ({ navigate = true } = {}) => {
    const result = await runSignOut({
      // 서버에서 못 지웠으면 기기 번호를 남겨 다음 로그인이 새 사용자로 옮긴다
      unregisterPush: unregisterForSignOut,
      // 세션을 지우기 전에 읽는다 (clearSession 은 메모리의 원문도 바로 지운다)
      readRefresh: getRefreshToken,
      logout: (refresh) => authApi.logout(refresh),
      clearSession: () => clearSession('logout'),
      clearUserData: clearUserScopedData,
      googleSignOut,
    })
    if (!navigate) return result
    const { config: current, router: nav, segments: here } = latest.current
    const target = afterLogoutPath(current)
    // 경로 보호가 이미 로그인 화면으로 보냈으면 한 번 더 보내지 않는다
    const already = target === '/login' ? here?.[0] === 'login' : !here?.length
    if (!already) {
      try {
        // 쌓인 화면(이전 사용자의 목록)을 걷은 뒤 이동한다
        resetTo(nav, target)
      } catch {
        // 아직 화면 이동을 받을 수 없는 순간 - 경로 보호가 처리한다
      }
    }
    return result
  }, [])

  // 계정 삭제가 끝난 뒤 이 기기에 남은 것을 지운다 - 서버가 기기 행을 이미 지웠으니 기기 번호는 저장값만 지운다
  const forgetAfterDelete = useCallback(async () => {
    // 한 단계가 실패해도 나머지는 한다
    for (const step of [() => clearSession('deleted'), forgetPushDevice, clearUserScopedData, googleSignOut]) {
      try {
        await step()
      } catch {
        // 이 기기에서 지우지 못한 것은 둔다 - 다음 단계는 계속한다
      }
    }
  }, [])

  const value = useMemo(() => ({
    config, configError, status, user, holdSegments, retryConfig: boot, signIn, signOut, forgetAfterDelete, holdRoute, holdRouteFor,
  }), [config, configError, status, user, holdSegments, boot, signIn, signOut, forgetAfterDelete, holdRoute, holdRouteFor])

  // 화면의 폴링이 로그인 여부가 정해진 뒤에만 돌게 한다 (덮개 뒤 화면·로그인 화면 아래 목록이 토큰 없이 요청하지 않게)
  const ready = dataRequestsAllowed({ config, configError, status })
  return createElement(AuthContext.Provider, { value }, createElement(AuthReadyContext.Provider, { value: ready }, children))
}

// 로그인 상태를 읽는다
export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth 는 AuthProvider 안에서만 쓸 수 있습니다')
  return value
}
