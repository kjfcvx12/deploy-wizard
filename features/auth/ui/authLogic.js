import { NETWORK_ERROR_TEXT } from '@shared/ui/api.js'
import { toMs } from '@shared/ui/time.js'

const DEFAULT_PAT_DAYS = 30
const DEFAULT_PAT_MAX_DAYS = 90
const LOGIN_FAILED_TEXT = '로그인하지 못했습니다. 잠시 뒤 다시 시도해 주세요'

// 옛 서버(/api/auth/config 가 404)나 로그인을 끈 서버로 보는 설정
export const CONFIG_OFF = Object.freeze({
  auth_required: false,
  login_available: false,
  platforms: Object.freeze([]),
  google_client_id_web: null,
  pat_default_days: DEFAULT_PAT_DAYS,
  pat_max_days: DEFAULT_PAT_MAX_DAYS,
})

// 양의 정수만 받고 아니면 기본값
const positiveInt = (value, fallback) => (Number.isInteger(value) && value > 0 ? value : fallback)

// 서버 설정 응답을 안전하게 다듬는다 - 모르는 키는 버리고 타입이 틀리면 끔 쪽 기본값
export function normalizeConfig(raw) {
  const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
  const clientId = typeof source.google_client_id_web === 'string' ? source.google_client_id_web.trim() : ''
  return {
    auth_required: source.auth_required === true,
    login_available: source.login_available === true,
    platforms: Array.isArray(source.platforms) ? source.platforms.filter((p) => typeof p === 'string') : [],
    google_client_id_web: clientId || null,
    pat_default_days: positiveInt(source.pat_default_days, DEFAULT_PAT_DAYS),
    pat_max_days: positiveInt(source.pat_max_days, DEFAULT_PAT_MAX_DAYS),
  }
}

// 경로가 로그인 화면인지 (쿼리·해시 제외, 대소문자 무시)
const isLoginPath = (path) => {
  const bare = String(path ?? '').split(/[?#]/)[0].toLowerCase()
  return bare === '/login' || bare === '/login/'
}

// 경로가 공개 갤러리(/gallery, /gallery/…)인지 - 로그인·설정 없이 누구나 보는 화면 (쿼리·해시 제외, 대소문자 무시)
const isGalleryPath = (path) => {
  const bare = String(path ?? '').split(/[?#]/)[0].toLowerCase()
  return bare === '/gallery' || bare.startsWith('/gallery/')
}

// 이 경로를 지금 보여줄지 정한다 - loading | error | allow | login
export function routeDecision({ config, configError, status, path }) {
  if (isLoginPath(path) || isGalleryPath(path)) return 'allow'
  if (configError) return 'error'
  if (!config || status === 'unknown') return 'loading'
  if (!config.auth_required) return 'allow'
  return status === 'signed_in' ? 'allow' : 'login'
}

// 로그인 뒤 돌아갈 곳 - 같은 사이트 안의 경로만, 아니면 '/' (열린 리다이렉트 방지)
export function safeNext(raw) {
  if (typeof raw !== 'string' || !raw.startsWith('/')) return '/'
  if (raw.startsWith('//') || raw.startsWith('/\\')) return '/'
  // 역슬래시나 제어 문자(탭·줄바꿈)는 브라우저가 슬래시로 바꿔 읽을 수 있다
  if (/[\\\u0000-\u001f\u007f]/.test(raw)) return '/'
  if (isLoginPath(raw)) return '/'
  return raw
}

// 로그인 실패를 사용자 문구로 - 서버가 준 문구가 있으면 그대로, 연결 실패는 안내, 그 밖은 기본 문구
export function loginErrorText(error) {
  if (error?.status === 0) return NETWORK_ERROR_TEXT
  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  const fromServer = typeof error?.status === 'number' && message && !/^요청 실패 \(\d+\)$/.test(message)
  return fromServer ? message : LOGIN_FAILED_TEXT
}

// 시작 확인의 순서를 정한다 (순수 - 호출은 모두 주입) - 설정 읽기 -> 필요하면 갱신 -> 첫 확인 끝내기. 연결 문제로 정하지 못하면 { error: true }
// 로그인이 필요한 서버에서는 연결 실패·5xx 를 로그아웃으로 보지 않고, 끈 서버에서는 세션이 필요 없어 어떤 갱신 실패든 로그아웃 상태로 끝낸다
export async function runBoot({ getConfig, refresh, getStatus, markBooted, hasHint, clearHint, live = () => true, onConfig = () => {} }) {
  let config
  let missing = false
  try {
    config = normalizeConfig(await getConfig())
  } catch (e) {
    if (e?.status !== 404) return { error: true }
    // 옛 서버 - 로그인 끔으로 보고 갱신도 시도하지 않는다
    config = CONFIG_OFF
    missing = true
  }
  if (!live()) return { error: false }
  onConfig(config)

  // 다른 탭의 로그인 등으로 이미 정해졌으면 더 하지 않는다
  if (getStatus() !== 'unknown') return { error: false }
  // 로그인이 필요 없고 로그인한 적도 없으면(또는 옛 서버면) 갱신하지 않는다
  if (missing || (!config.auth_required && !hasHint())) {
    markBooted('signed_out')
    return { error: false }
  }
  let refreshed
  try {
    refreshed = await refresh()
  } catch (e) {
    if (config.auth_required) return { error: true }
    if (!live()) return { error: false }
    // 끈 서버: 쿠키가 더는 쓸 수 없다는 확실한 답(401·403·404)이면 힌트도 지운다
    if ([401, 403, 404].includes(e?.status)) clearHint()
    markBooted('signed_out')
    return { error: false }
  }
  if (!live()) return { error: false }
  // 끈 서버: 갱신이 확실한 거절(401·403)을 삼키고 false 로 끝났으면 힌트도 지운다
  if (!config.auth_required && refreshed === false) clearHint()
  // 갱신이 성공했거나 서버가 쿠키를 거절한 확실한 결과일 때만 첫 확인을 끝낸다
  markBooted(getStatus())
  return { error: false }
}

// 설정 다시 읽기가 실패했을 때 오류 표시를 켤지 - 가장 새 읽기이고 아직 아는 설정이 없을 때만 (아니면 영영 불러오는 중에 머문다)
export const reloadFailureFlagsError = ({ config, latest }) => latest === true && !config

const DELETE_DONE_TEXT = '계정을 삭제했습니다'
const ME_PATH = '/me'

// 서버 409 문구("먼저 …: #3 my-app, #5 other")를 문구와 서비스 목록으로 나눈다 - 형식이 다르면 항목 없이 원문 그대로
export function parseLiveDeploys(detail) {
  if (typeof detail !== 'string') return { message: '', items: [] }
  const raw = { message: detail, items: [] }
  const at = detail.indexOf(': #')
  if (at < 0) return raw
  const items = []
  for (const piece of detail.slice(at + 2).split(', ')) {
    // 서비스 이름·레포 주소에는 공백과 쉼표가 없다
    const found = /^#(\d+) ([^\s,]+)$/.exec(piece)
    const dId = found ? Number(found[1]) : 0
    if (!found || !Number.isSafeInteger(dId) || dId < 1) return raw
    // 같은 서비스가 두 번 나와도 한 번만 (목록 key 가 겹치지 않게)
    if (!items.some((item) => item.d_id === dId)) items.push({ d_id: dId, label: found[2] })
  }
  return { message: detail.slice(0, at), items }
}

// 계정 삭제 응답을 결과 화면용으로 다듬는다 - 남은 ECR 저장소 이름은 문자열만
export function deleteResultView(response) {
  const message = typeof response?.message === 'string' && response.message.trim() ? response.message : DELETE_DONE_TEXT
  const list = response?.leftover_ecr_repositories
  // 같은 이름은 한 번만 (목록 key 가 겹치지 않게)
  const leftovers = Array.isArray(list) ? [...new Set(list.filter((name) => typeof name === 'string' && name.trim()).map((name) => name.trim()))] : []
  return { message, leftovers }
}

// 사진 주소는 https 만 그린다 (그 밖의 주소·스킴은 사진 없이)
export function safePictureUrl(value) {
  if (typeof value !== 'string' || !value) return null
  try {
    return new URL(value).protocol === 'https:' ? value : null
  } catch {
    return null
  }
}

// 로그인 화면 주소 - 돌아올 경로는 한 번만 인코딩한다
export function loginPathFor(path) {
  return '/login?next=' + encodeURIComponent(path)
}

// 상단 바의 로그인·내 정보 링크 - 로그인했으면 내 정보, 로그인이 가능할 때만 로그인, 아니면 없음 (끔 모드 화면은 그대로)
export function authNavLinkView({ config, status, path }) {
  if (status === 'signed_in') return { label: '내 정보', to: ME_PATH }
  if (status === 'signed_out' && config?.login_available) return { label: '로그인', to: loginPathFor(path) }
  return null
}

const DISPLAY_NAME_FALLBACK = '내 정보'

// 상단 바에 보일 이름 - 이름, 없으면 이메일의 @ 앞부분, 그것도 없으면 '내 정보' (비어 있지 않게)
export function userDisplayName(user) {
  const name = typeof user?.name === 'string' ? user.name.trim() : ''
  if (name) return name
  const email = typeof user?.email === 'string' ? user.email.trim() : ''
  const local = email.split('@')[0].trim()
  return local || DISPLAY_NAME_FALLBACK
}

// 상단 바 오른쪽 끝 - 로그인했으면 이름(내 정보 링크)과 로그아웃, 로그인할 수 있으면 로그인 링크, 아니면 없음
export function topbarUserView({ config, status, path, user }) {
  const link = authNavLinkView({ config, status, path })
  if (!link) return null
  if (status === 'signed_in') return { kind: 'user', name: userDisplayName(user), to: link.to }
  return { kind: 'login', label: link.label, to: link.to }
}

// 내 정보 화면들(/me, /me/tokens, /me/delete)이 무엇을 보일지 - ended(끝난 뒤 결과 화면)는 세션이 없어도 보이고, hold 는 로그아웃 중 이동을 기다린다
export function meViewState({ config, configError, status, ended, hold, path = ME_PATH }) {
  if (ended) return { kind: 'ended' }
  if (hold) return { kind: 'hold' }
  if (configError) return { kind: 'error' }
  if (!config || status === 'unknown') return { kind: 'loading' }
  if (status === 'signed_in') return { kind: 'ready' }
  // 로그인할 수 없는 끄기 모드에서는 내 정보가 없으니 처음 화면으로
  return { kind: 'redirect', to: config.auth_required || config.login_available ? loginPathFor(path) : '/' }
}

// 상단 바 로그아웃이 서버에서 못 끝났을 때 /me 로 넘기는 주소 상태 - /me 가 로그아웃 실패 화면을 보인다
export const LOGOUT_FAILED_STATE = Object.freeze({ logoutFailed: true })

// 주소 상태가 로그아웃 실패 화면을 뜻하는지
export const logoutFailedFromState = (state) => !!state && typeof state === 'object' && state.logoutFailed === true

// 로그아웃한 뒤 갈 곳 - 로그인이 필요한 서버는 로그인 화면, 끈 모드는 처음 화면
export function afterLogoutPath(config) {
  return config?.auth_required ? '/login' : '/'
}

// 상단 바의 알림·계정 연결 링크를 그릴지 - 로그인했거나 로그인이 필요 없는 서버일 때만 (세션 없이 알림을 읽으려 하지 않게)
export const topbarNavVisible = ({ config, status }) => status === 'signed_in' || (!!config && config.auth_required === false)

// 서버 로그아웃만 다시 시도한다 (주입) - 됐으면 true, 또 실패하면 false
export async function retryServerLogout(logout) {
  try {
    await logout()
    return true
  } catch {
    return false
  }
}

// 내 정보의 로그아웃 (주입) - 서버에서 끝냈으면 떠나고 붙들기는 그대로 둔다 (먼저 풀면 /me 의 로그인 화면 이동이 이긴다). 못 끝냈으면 안내, 던지면 붙들기를 푼다
export async function runMeLogout({ signOut, leave, showFailed, release }) {
  let left = false
  try {
    const { serverLoggedOut } = await signOut()
    if (serverLoggedOut) {
      leave()
      left = true
      return
    }
    showFailed()
  } finally {
    if (!left) release()
  }
}

// 어디서든 쓰는 로그아웃 (주입) - 붙들고(보호된 화면이 /login?next= 로 튕기지 않게) 로그아웃한 뒤, 떠나거나 실패 화면을 띄우고 나서야 붙들기를 푼다
export async function runLogout({ hold, signOut, leave, showFailed, release }) {
  hold()
  await runMeLogout({
    signOut,
    // 떠난 뒤 같은 차례에 푼다 - 이동과 풀기가 한 번에 그려진다
    leave: () => { leave(); release() },
    showFailed,
    release,
  })
}

// 로그아웃 실패 화면의 [다시 로그아웃] (주입) - 다시 로그인한 상태면 하지 않고(그 로그인의 쿠키를 지우지 않게), 화면이 사라졌으면 이동하지 않는다. skipped | done | failed
export async function runRetryLogout({ logout, getStatus, alive, leave, failed }) {
  if (getStatus() === 'signed_in') return 'skipped'
  const done = await retryServerLogout(logout)
  if (alive()) {
    if (done) leave()
    else failed()
  }
  return done ? 'done' : 'failed'
}

// [다시 로그아웃] 버튼을 막을지 - 진행 중이거나 (다른 탭에서) 다시 로그인했을 때
export const retryLogoutDisabled = ({ retrying, status }) => retrying === true || status === 'signed_in'

// 읽은 설정을 반영해도 되는지 - 가장 새 읽기이거나, 아직 설정이 하나도 없을 때 (겹친 읽기가 일찍 실패해도 시작의 설정은 받아서 "불러오는 중…" 에 갇히지 않게)
export const acceptConfig = ({ mine, latest, hasConfig }) => mine === latest || !hasConfig

// 설정 다시 읽기가 성공했을 때 연결 오류 표시를 거둘지 - 로그인 여부가 정해졌을 때만 (unknown 이면 거두는 순간 불러오는 중에 갇힌다)
export const reloadClearsConfigError = (status) => status === 'signed_in' || status === 'signed_out'

// 로그아웃 순서 (주입) - 서버 호출이 실패해도 이 브라우저에서는 끝내고, 서버에서 못 끝냈는지 알려 준다
export async function runSignOut({ logout, clearSession, clearStorage }) {
  let serverLoggedOut = true
  try {
    await logout()
  } catch {
    serverLoggedOut = false
  }
  clearSession()
  clearStorage()
  return { serverLoggedOut }
}

const TOKEN_NAME_ERROR = '이름은 1~50자로 적어 주세요'
const DAY_MS = 86400000

// 개인 토큰 만들기 폼 검사 - 이름은 앞뒤 공백을 뗀 1~50자, 기간은 비우면 서버 기본이고 아니면 1~최대 정수
export function validateTokenForm({ name, days }, config) {
  const trimmed = typeof name === 'string' ? name.trim() : ''
  const length = [...trimmed].length
  if (length < 1 || length > 50) return { body: null, error: TOKEN_NAME_ERROR }
  const max = positiveInt(config?.pat_max_days, DEFAULT_PAT_MAX_DAYS)
  const raw = typeof days === 'string' ? days.trim() : ''
  if (!raw) return { body: { name: trimmed }, error: null }
  const value = /^\d{1,6}$/.test(raw) ? Number(raw) : NaN
  if (!(value >= 1 && value <= max)) return { body: null, error: `기간은 1~${max}일입니다` }
  return { body: { name: trimmed, expires_in_days: value }, error: null }
}

// 만료 문구 - 남은 날은 올림(1초라도 남으면 1일), 지났거나 같으면 만료됨, 없으면 만료 없음. 날짜는 브라우저의 현지 날짜
export function tokenExpiryText(expiresAt, now = Date.now()) {
  if (expiresAt === null || expiresAt === undefined) return '만료 없음'
  const at = toMs(expiresAt)
  if (Number.isNaN(at)) return '만료일을 읽을 수 없습니다'
  const current = now instanceof Date ? now.getTime() : now
  if (at <= current) return '만료됨'
  const left = Math.ceil((at - current) / DAY_MS)
  const d = new Date(at)
  return `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일까지 (${left}일 남음)`
}

// 폐기한 토큰이 발급 패널에 원문이 보이는 바로 그 토큰이면 패널을 닫아야 하는지 (원문이 죽은 토큰으로 남지 않게)
export const shouldCloseIssuedPanel = (issued, revokedId) => revokedId !== undefined && revokedId !== null && issued?.a_t_id === revokedId

// MCP 등록에 붙여 넣을 환경변수 한 줄 (원문이 들어 있으니 로그에 남기지 않는다)
export const mcpEnvLine = (token) => `WIZARD_API_TOKEN=${token}`

// 클립보드에 복사 - 됐으면 true, 클립보드가 없거나 거절하면 false (이유와 텍스트는 밖으로 내보내지 않는다)
export async function copyText(text, clipboard) {
  if (typeof clipboard?.writeText !== 'function') return false
  try {
    await clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

// 갤러리 별명 글자 수 - 서버(features/auth)와 같다
export const NICK_MIN = 2
export const NICK_MAX = 20

// 별명 입력 검사 - 비우면 자동 별명으로 되돌리는 것이라 통과, 적었다면 앞뒤 공백을 떼고 2~20자
export function validateNick(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  if (text === '') return null
  const length = [...text].length
  if (length < NICK_MIN || length > NICK_MAX) return `별명은 ${NICK_MIN}~${NICK_MAX}자로 적어 주세요`
  return null
}

// 별명을 서버로 보낼 값 - 비우면 null(자동 별명으로 되돌림)
export const nickToSend = (value) => (typeof value === 'string' && value.trim() ? value.trim() : null)

// 별명 오류 문구 - 서버가 준 한국어 400 문구를 그대로, 연결 실패는 공통 안내, 그 밖은 기본
export function nickErrorText(error) {
  if (error?.status === 0) return NETWORK_ERROR_TEXT
  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  if (error?.status === 400 && message) return message
  return '별명을 저장하지 못했습니다. 잠시 뒤 다시 시도해 주세요'
}

// 내 데이터 내려받기 파일 이름 - deploy-wizard-export-YYYYMMDD.json (이 기기의 오늘 날짜)
export function exportFileName(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0')
  return `deploy-wizard-export-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}.json`
}

// 내려받기 오류 문구 - 429 는 서버가 준 남은 초 문구 그대로(분당 1회), 연결 실패는 공통 안내, 그 밖은 기본
export function exportErrorText(error) {
  if (error?.status === 0) return NETWORK_ERROR_TEXT
  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  if (error?.status === 429) return message && !/^요청 실패 \(\d+\)$/.test(message) ? message : '내려받기는 1분에 한 번만 할 수 있습니다. 잠시 뒤 다시 시도해 주세요'
  return '내 데이터를 내려받지 못했습니다. 잠시 뒤 다시 시도해 주세요'
}

// 로그인 기기 줄 글 - 기기 이름(없으면 "알 수 없는 기기")과 플랫폼·마지막 사용 시각
const PLATFORM_LABEL = Object.freeze({ web: '웹', android: '안드로이드', ios: 'iOS' })
export const sessionTitle = (item) => (typeof item?.device === 'string' && item.device.trim() ? item.device.trim() : '알 수 없는 기기')
export function sessionDetail(item, formatTime) {
  const platform = PLATFORM_LABEL[item?.platform] ?? ''
  const time = typeof formatTime === 'function' ? formatTime(item?.last_used_at) : ''
  return [platform, time ? `마지막 사용 ${time}` : ''].filter(Boolean).join(' · ')
}

// 기기 끊기 오류 - 404(이미 없어짐)는 목록을 새로 받으라는 뜻이라 refresh 로 알린다
export function sessionRevokeResult(error) {
  if (error?.status === 404) return { refresh: true, text: '이미 끊어졌거나 없는 기기입니다. 목록을 새로 불러옵니다.' }
  if (error?.status === 0) return { refresh: false, text: NETWORK_ERROR_TEXT }
  return { refresh: false, text: '기기를 끊지 못했습니다. 잠시 뒤 다시 시도해 주세요' }
}

// 응답을 기기 목록으로 - 번호(문자열)가 없는 줄은 버린다
export const readSessions = (data) => (Array.isArray(data) ? data.filter((item) => typeof item?.id === 'string' && item.id !== '') : [])
