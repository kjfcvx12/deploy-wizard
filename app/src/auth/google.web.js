import { Google_Sign_In_Error, GENERIC_SIGN_IN_TEXT } from './googleError'

export { Google_Sign_In_Error }

export const GIS_SRC = 'https://accounts.google.com/gsi/client'
export const GIS_LOAD_ERROR_TEXT = 'Google 로그인 버튼을 불러오지 못했습니다. 새로고침해 주세요'

// 문서마다 진행 중인 불러오기 (같은 문서에서 스크립트가 둘이 되지 않게)
const pending = new WeakMap()

// 이미 불러온 Google 로그인 객체 (없으면 null)
const readGis = (doc) => (doc.defaultView ?? globalThis).google?.accounts?.id ?? null

// Google 로그인 스크립트를 한 번만 불러와 google.accounts.id 를 돌려준다 - 실패·시간 초과는 한국어 오류, 다시 부르면 새로 시도 (웹 features/auth/ui/googleIdentity.js 와 같은 논리)
export function loadGoogleIdentity(doc = document, timeoutMs = 10000) {
  const loaded = readGis(doc)
  if (loaded) return Promise.resolve(loaded)
  const shared = pending.get(doc)
  if (shared) return shared

  const promise = new Promise((resolve, reject) => {
    const script = doc.createElement('script')
    let timer = null

    // 끝낸 뒤에는 시간 제한·이벤트를 걷어 낸다
    const finish = () => {
      clearTimeout(timer)
      script.onload = null
      script.onerror = null
    }
    // 실패하면 스크립트를 치워 다시 시도할 수 있게 한다
    const fail = () => {
      finish()
      pending.delete(doc)
      script.remove?.()
      reject(new Google_Sign_In_Error(GIS_LOAD_ERROR_TEXT))
    }

    script.src = GIS_SRC
    script.async = true
    script.onerror = fail
    script.onload = () => {
      const gisId = readGis(doc)
      if (!gisId) return fail()
      finish()
      resolve(gisId)
    }
    timer = setTimeout(fail, timeoutMs)
    doc.head.appendChild(script)
  })
  pending.set(doc, promise)
  return promise
}

// 이 페이지에서 이미 initialize 한 Google 로그인 객체별 상태 - 같은 클라이언트 ID 로 다시 initialize 하면 경고가 나서 한 번만 한다
const initialized = new WeakMap()

// Google 로그인 버튼을 그린다 - 콜백의 credential(id_token)만 onCredential 에 넘기고, One Tap 은 띄우지 않는다
export function renderGoogleButton(gisId, element, { client_id, onCredential }) {
  const state = initialized.get(gisId)
  if (state && state.clientId === client_id) {
    // 콜백은 처음 initialize 때 정해지므로, 가장 새 처리기를 가리키게만 바꾼다 (크기를 바꿔 다시 그릴 때 initialize 를 되풀이하지 않는다)
    state.onCredential = onCredential
  } else {
    const next = { clientId: client_id, onCredential }
    gisId.initialize({
      client_id,
      auto_select: false,
      callback: (response) => {
        const credential = response?.credential
        if (typeof credential === 'string' && credential) next.onCredential(credential)
      },
    })
    // initialize 가 끝난 뒤에만 기억한다 (던졌으면 다음 그리기에서 다시 한다)
    initialized.set(gisId, next)
  }
  // 다시 그려도 버튼이 겹치지 않게 비운다
  element.replaceChildren?.()
  gisId.renderButton(element, gisButtonOptions(element))
}

// GIS 버튼의 최대 너비 (GIS 가 받는 가장 큰 값)
const GIS_MAX_WIDTH = 400

// 어두운 화면이면 검은 버튼, 아니면 흰 버튼 (웹 googleIdentity.js 의 gisButtonTheme 과 같다)
const gisButtonTheme = (matchMedia) => {
  try {
    return typeof matchMedia === 'function' && matchMedia.call(globalThis, '(prefers-color-scheme: dark)')?.matches ? 'filled_black' : 'outline'
  } catch {
    return 'outline'
  }
}

// renderButton 옵션 - 좁은 화면에서 잘리지 않게 상자 너비(최대 400)를 넘긴다. 너비를 모르면(0·없음) GIS 기본 너비
export function gisButtonOptions(element, matchMedia = globalThis.matchMedia) {
  const options = { type: 'standard', theme: gisButtonTheme(matchMedia), size: 'large', text: 'signin_with', locale: 'ko' }
  const box = Math.floor(Number(element?.clientWidth))
  if (Number.isFinite(box) && box > 0) options.width = Math.min(GIS_MAX_WIDTH, box)
  return options
}

// 지금 상자 너비로 그릴 버튼 너비 - 상자가 숨겨져 있거나 너비를 모르면 0
const buttonWidth = (element) => gisButtonOptions(element).width ?? 0

// 상자 너비가 바뀌면(창 크기 조절·화면 회전) 잠깐 기다렸다가 redraw 를 부른다 - 숨겨진 동안(너비 0)과 같은 너비는 건너뛴다. 해제 함수를 돌려준다 (웹 googleIdentity.js 와 같다)
export function watchGoogleButtonWidth(element, redraw, { delay = 150, ResizeObserverClass = globalThis.ResizeObserver, win = globalThis } = {}) {
  let lastWidth = buttonWidth(element)
  let timer = null

  const check = () => {
    const width = buttonWidth(element)
    if (width === 0 || width === lastWidth) return
    lastWidth = width
    redraw()
  }
  const schedule = () => {
    clearTimeout(timer)
    timer = setTimeout(check, delay)
  }

  let observer = null
  if (typeof ResizeObserverClass === 'function') {
    observer = new ResizeObserverClass(schedule)
    observer.observe(element)
  } else {
    win.addEventListener?.('resize', schedule)
  }

  return () => {
    clearTimeout(timer)
    observer?.disconnect()
    win.removeEventListener?.('resize', schedule)
  }
}

// 웹 번들은 GIS 가 버튼을 직접 그리므로 함수로 로그인하지 않는다 - GoogleWebButton 을 쓴다 (잘못 부르면 한국어 오류)
export async function googleSignIn() {
  throw new Google_Sign_In_Error(GENERIC_SIGN_IN_TEXT)
}

// 다음 로그인에 계정을 자동으로 고르지 않게 한다 (GIS 가 있을 때만) - 던지지 않는다
export async function googleSignOut() {
  try {
    const gisId = readGis(document)
    gisId?.disableAutoSelect?.()
  } catch {
    // 로그아웃은 실패해도 앱 로그아웃을 막지 않는다
  }
}
