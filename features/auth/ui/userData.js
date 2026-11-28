import { PICKED_BLOCK_KEY } from '@features/accounts/ui/pickedBlock.js'

// 이 브라우저가 로그인한 적 있다는 표시 - 값은 '1' 뿐이고 비밀이 아니다 (시작할 때 갱신을 시도할지 정하는 힌트)
export const HAD_SESSION_KEY = 'dw-had-session'

// 사용자마다 달라지는 브라우저 저장값 - 로그아웃·계정 삭제 때 지운다
const USER_SCOPED_KEYS = [PICKED_BLOCK_KEY, HAD_SESSION_KEY]

// localStorage 를 꺼낸다 - 막힌 브라우저면 null
const defaultStorage = () => {
  try {
    return window.localStorage ?? null
  } catch {
    return null
  }
}

// 사용자별 저장값을 지운다 - 저장소가 없거나 막혀도 던지지 않는다
export function clearUserScopedStorage(storage) {
  const target = storage === undefined ? defaultStorage() : storage
  if (!target || typeof target.removeItem !== 'function') return
  for (const key of USER_SCOPED_KEYS) {
    try {
      target.removeItem(key)
    } catch {
      // 저장이 막힌 브라우저 - 지울 것이 없다
    }
  }
}

// 마지막으로 로그인한 사용자 번호 - 숫자만 적고 비밀이 아니다 (사용자가 바뀌었는지 보려고)
export const LAST_USER_KEY = 'dw-last-user'

// 로그인한 사용자가 지난번과 다르면 사용자별 저장값(고른 블록)을 먼저 지우고 지금 번호를 적는다 - 저장소가 막혀도 던지지 않는다
export function switchUserScope(uId, storage) {
  const target = storage === undefined ? defaultStorage() : storage
  if (!target || !Number.isInteger(uId) || uId < 1) return
  const mine = String(uId)
  try {
    const last = target.getItem(LAST_USER_KEY)
    if (last === mine) return
    if (last !== null) target.removeItem(PICKED_BLOCK_KEY)
    target.setItem(LAST_USER_KEY, mine)
  } catch {
    // 저장이 막힌 브라우저 - 고를 블록을 기억하지도 못한다
  }
}

// 로그인한 적이 있다고 표시했는지
export function hadSessionHint() {
  try {
    return window.localStorage.getItem(HAD_SESSION_KEY) === '1'
  } catch {
    return false
  }
}

// 로그인했다고 표시한다
export function rememberSessionHint() {
  try {
    window.localStorage.setItem(HAD_SESSION_KEY, '1')
  } catch {
    // 저장이 막힌 브라우저 - 새로고침하면 로그인 화면으로 갈 수 있다
  }
}

// 로그인 표시를 지운다 (쿠키가 더는 쓸 수 없을 때)
export function forgetSessionHint() {
  try {
    window.localStorage.removeItem(HAD_SESSION_KEY)
  } catch {
    // 저장이 막힌 브라우저 - 지울 것이 없다
  }
}
