import { useCallback, useEffect, useRef, useState } from 'react'
import { useRouter } from 'expo-router'
import { confirmAction } from '../confirm'
import { useAuth } from './AuthProvider'
import { LOGOUT_FAILED_PARAM, MAIN_SEGMENT, afterLogoutPath } from './logic'
import { resetTo } from './resetTo'

const LOGOUT_CONFIRM_TEXT = '로그아웃할까요? 이 기기의 푸시 알림 등록도 해제됩니다.'
// 서버 로그아웃 실패 안내를 그리는 화면(/me)의 경로 이름 - 이 화면은 세션이 없어도 경로 보호가 그대로 둔다
const FAILED_SEGMENT = 'me'
// /me 를 넘겨받을 때까지 붙들어 두는 시간(ms) - 웹 번들은 /me 화면 조각을 받아 오는 동안 목록이 먼저 사라진다
const HANDOFF_MS = 10000

// 목록 화면의 로그아웃 한 곳 - 확인 창 뒤에 푸시 기기 해제 → 서버 로그아웃 → 세션 → 사용자 저장값 → Google 순서로 하고, 이동은 여기서 한 번만 한다
// 서버 로그아웃을 못 끝냈으면 이 기기는 로그아웃하되 /me 의 실패 안내로 간다 (주소 인자 LOGOUT_FAILED_PARAM). 세션이 지워져도 경로 보호가 로그인 화면으로 먼저 튕기지 않게 목록 화면(→ /me)을 붙들어 둔다
// user: 로그인한 사람(로그아웃하는 동안은 세션이 지워져도 마지막으로 본 사람) - 없으면 이름 줄을 그리지 않는다
export function useLogout() {
  const router = useRouter()
  const { config, status, user, signOut, holdRoute, holdRouteFor } = useAuth()
  // 로그아웃 중 - 세션이 지워져도 이름 줄은 그대로 두고 버튼을 잠근다
  const [busy, setBusy] = useState(false)
  // 진행 중인 로그아웃 하나 - 확인 창 버튼을 여러 번 눌러도 한 번만
  const busyRef = useRef(false)
  const alive = useRef(true)
  // 붙들어 둔 것들의 해제 함수 - 이 화면이 사라질 때(또는 이동이 막혔을 때) 모두 푼다
  const releases = useRef([])
  // 로그아웃으로 사용자가 지워져도 이름 줄은 그대로 두려고 마지막으로 본 사용자를 기억한다
  const lastUser = useRef(user)
  if (user) lastUser.current = user

  // 붙들어 둔 것을 모두 푼다
  const releaseAll = useCallback(() => {
    const list = releases.current
    releases.current = []
    list.forEach((release) => release())
  }, [])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      releaseAll()
    }
  }, [releaseAll])

  const target = afterLogoutPath(config)

  // 로그아웃 - 서버에서 못 끝냈으면 이 기기는 로그아웃하되 /me 의 안내로 알린다
  const logout = useCallback(async () => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    releases.current.push(holdRoute(MAIN_SEGMENT))
    let serverLoggedOut = false
    try {
      serverLoggedOut = (await signOut({ navigate: false }))?.serverLoggedOut === true
    } catch {
      // 순서 안의 오류는 signOut 이 삼킨다 - 여기까지 오면 서버에서 못 끝낸 것으로 본다
    }
    if (!alive.current) return
    // 풀기 - 붙들어 둔 것과 진행 표시를 거둔다 (이동할 수 없으면 경로 보호가 맡는다. 그대로 두면 이 화면에 갇힌다)
    const giveUp = () => {
      releaseAll()
      busyRef.current = false
      setBusy(false)
    }
    try {
      if (serverLoggedOut) {
        // 쌓인 화면(이전 목록)을 걷은 뒤 이동한다
        resetTo(router, target)
        // 끔 모드는 이 화면이 처음 화면이라 그대로 남는다 - 이름 줄이 로그인으로 바뀌도록 풀어 준다. 로그인 화면으로 가면 이 화면이 사라질 때 풀린다
        if (target === '/') giveUp()
        return
      }
      // /me 도 붙든다 - 이 화면이 사라진 뒤 /me 가 그려져 자기 붙들기를 잡을 때까지 (이 화면의 정리가 풀지 않는다. 시간이 지나면 저절로 풀린다). 이동을 부르기 전에 잡는다
      const handoff = holdRouteFor(FAILED_SEGMENT, HANDOFF_MS)
      try {
        resetTo(router, { pathname: '/me', params: LOGOUT_FAILED_PARAM })
      } catch (e) {
        handoff()
        throw e
      }
    } catch {
      giveUp()
    }
  }, [holdRoute, holdRouteFor, signOut, router, target, releaseAll])

  // 로그아웃 버튼 - 확인 창(취소가 먼저)을 거친다
  const askLogout = useCallback(() => {
    if (busyRef.current) return
    confirmAction({ title: '로그아웃', message: LOGOUT_CONFIRM_TEXT, cancelText: '취소', confirmText: '로그아웃', onConfirm: logout })
  }, [logout])

  // 이름 줄에 보일 사용자 - 로그인했거나 로그아웃하는 중일 때만
  const shown = status === 'signed_in' || busy ? (user ?? lastUser.current ?? null) : null
  return { user: shown, busy, askLogout }
}
