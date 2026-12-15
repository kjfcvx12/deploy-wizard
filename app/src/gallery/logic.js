import { formatTime } from '../ops/format'
// 웹 features/gallery/ui/{logic,constants}.js 와 같은 의미 (앱은 app/ 밖을 가져오지 않는다) - 한쪽을 고치면 다른 쪽도 같이 고친다
// 글자 수 상한은 서버(features/gallery/scheme.py)와 같다
export const TITLE_MAX = 60
export const DESCRIPTION_MAX = 200
export const FEEDBACK_MAX = 500
export const REPORT_REASON_MAX = 200
export const PAGE_SIZE = 20
export const GALLERY_PATH = '/gallery'

export const FEEDBACK_KINDS = Object.freeze(['comment', 'suggestion'])
export const KIND_LABEL = Object.freeze({ comment: '댓글', suggestion: '개선 제안' })
export const STATE_LABEL = Object.freeze({ running: '운영 중', stopped: '멈춤', unresponsive: '응답 없음' })

// 검색·정렬·화면 다시 찍기 상수 - 웹 constants.js 와 같다 (검색어 상한은 서버와 같은 60자)
export const SEARCH_MAX = 60
export const SEARCH_DEBOUNCE_MS = 400
export const SORTS = Object.freeze([
  { value: 'latest', label: '최신순' },
  { value: 'likes', label: '좋아요순' },
  { value: 'views', label: '접속자순' },
])
export const DEFAULT_SORT = 'latest'

// 목록 탭·필터 - 서버가 받는 값과 같다. 내 글·좋아요한 글은 로그인했을 때만 보인다
export const SCOPES = Object.freeze([
  { value: 'all', label: '전체' },
  { value: 'mine', label: '내 글', needsLogin: true },
  { value: 'liked', label: '좋아요한 글', needsLogin: true },
])
export const DEFAULT_SCOPE = 'all'
export const LANGUAGE_FILTERS = Object.freeze([
  { value: '', label: '모든 언어' },
  { value: 'python', label: 'Python' },
  { value: 'node', label: 'Node.js' },
  { value: 'java', label: 'Java' },
  { value: 'go', label: 'Go' },
  { value: 'php', label: 'PHP' },
  { value: 'ruby', label: 'Ruby' },
  { value: 'rust', label: 'Rust' },
])
export const STATE_FILTERS = Object.freeze([
  { value: '', label: '모든 상태' },
  { value: 'running', label: '운영 중' },
  { value: 'stopped', label: '멈춤' },
  { value: 'unresponsive', label: '응답 없음' },
])
export const RECAPTURE_POLL_MS = 3000
export const RECAPTURE_POLL_MAX = 10

const NETWORK_ERROR_TEXT = '서버에 연결할 수 없습니다'
const FALLBACK_ERROR = '처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요'
const RATE_LIMIT_FALLBACK = '요청이 너무 많습니다. 잠시 뒤에 다시 시도해 주세요'

// 앞뒤 공백을 뗀 글자 수 (서버가 세는 방식과 같게 글자 단위)
const trimmedLength = (value) => (typeof value === 'string' ? [...value.trim()].length : 0)

// 주소의 번호가 서버가 받는 양의 정수(2147483647 이하)인지 본다 - 아니면 요청을 보내지 않는다
export function isValidId(value) {
  if (typeof value !== 'string' || !/^[1-9][0-9]{0,9}$/.test(value)) return false
  return Number(value) <= 2147483647
}

// 카드 상태를 한국어 배지 글로 - 모르는 값은 "확인 중"
export const stateLabel = (state) => STATE_LABEL[state] ?? '확인 중'

// [열기]를 보일지 - 운영 중이고 https 주소가 있을 때만
export function canOpen(card) {
  return card?.state === 'running' && typeof card.url === 'string' && card.url.startsWith('https://')
}

// 의견 종류를 한국어로 - 모르는 값은 "의견"
export const kindLabel = (kind) => KIND_LABEL[kind] ?? '의견'

// 의견 쓰기 폼 검사 - 문제가 없으면 null, 있으면 한국어 안내
export function validateFeedback({ kind, body } = {}) {
  if (!FEEDBACK_KINDS.includes(kind)) return '종류를 골라 주세요'
  const length = trimmedLength(body)
  if (length < 1) return '내용을 적어 주세요'
  if (length > FEEDBACK_MAX) return `내용은 ${FEEDBACK_MAX}자까지 적을 수 있습니다`
  return null
}

// 공개 켜기 폼 검사 - 제목 1~60자, 소개 1~200자 (공백뿐인 글은 비었다고 본다)
export function validatePublish({ title, description } = {}) {
  const titleLength = trimmedLength(title)
  if (titleLength < 1) return '제목을 적어 주세요'
  if (titleLength > TITLE_MAX) return `제목은 ${TITLE_MAX}자까지 적을 수 있습니다`
  const descriptionLength = trimmedLength(description)
  if (descriptionLength < 1) return '소개를 적어 주세요'
  if (descriptionLength > DESCRIPTION_MAX) return `소개는 ${DESCRIPTION_MAX}자까지 적을 수 있습니다`
  return null
}

// 글쓰기·신고를 할 수 있는지 - 로그인한 사람만
export const canWrite = ({ signedIn } = {}) => signedIn === true

// 오류를 사용자 문구로 - 429 는 서버 문구의 남은 초를 살려 안내, 연결 실패는 공통 안내, 서버가 준 한국어 문구는 그대로
export function errorText(error) {
  if (error?.status === 0) return NETWORK_ERROR_TEXT
  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  const fromServer = typeof error?.status === 'number' && message && !/^요청 실패 \(\d+\)$/.test(message)
  if (error?.status === 429) {
    const seconds = /(\d+)\s*초/.exec(message)
    return seconds ? `요청이 너무 많습니다. ${seconds[1]}초 뒤에 다시 시도해 주세요` : RATE_LIMIT_FALLBACK
  }
  return fromServer ? message : FALLBACK_ERROR
}

// 다음 쪽을 받을 기준(after) - 마지막 카드의 g_l_id, 카드가 없으면 null
export function nextCursor(cards) {
  const last = Array.isArray(cards) && cards.length > 0 ? cards[cards.length - 1] : null
  return Number.isInteger(last?.g_l_id) ? last.g_l_id : null
}

// [더 보기]를 보일지 - 한 쪽을 꽉 채워 받았을 때만 (모자라거나 비면 끝)
export const canLoadMore = (page) => Array.isArray(page) && page.length >= PAGE_SIZE

// 받아 둔 카드 뒤에 새 쪽을 붙인다 - 이미 있는 g_l_id 는 건너뛴다
export function mergeCards(existing, page) {
  const base = Array.isArray(existing) ? existing : []
  const seen = new Set(base.map((card) => card.g_l_id))
  return [...base, ...(Array.isArray(page) ? page : []).filter((card) => !seen.has(card.g_l_id))]
}

// 의견 수 글 - 없으면 "의견 없음"
export const feedbackCountText = (count) => (Number.isInteger(count) && count > 0 ? `의견 ${count}개` : '의견 없음')

// 신고 사유 검사 - 비워도 되고(보내지 않음) 적었다면 200자까지
export function validateReportReason(reason) {
  if (trimmedLength(reason) > REPORT_REASON_MAX) return `사유는 ${REPORT_REASON_MAX}자까지 적을 수 있습니다`
  return null
}

// 의견 [신고]를 보일지 - 로그인했고 내 글이 아니며 숨겨지지 않은 의견만 (서버가 다시 막는다)
export const canReportFeedback = (item, signedIn) => signedIn === true && !!item && item.mine !== true && item.hidden !== true

// 서비스 [이 서비스 신고]를 보일지 - 로그인했고 주인이 아닐 때만
export const canReportListing = (detail, signedIn) => signedIn === true && !!detail && detail.is_owner !== true

// 의견 [숨기기]를 보일지 - 로그인한 주인에게, 아직 숨기지 않은 의견만 (로그아웃이면 주인 표시를 믿지 않는다)
export const canHideFeedback = (item, detail, signedIn) => signedIn === true && detail?.is_owner === true && !!item && item.hidden !== true

// 의견 [답글]을 보일지 - 로그인한 주인에게, 숨기지 않은 맨 위 의견만 (답글에 답글은 없다)
export const canReplyFeedback = (item, detail, isTop, signedIn) => signedIn === true && detail?.is_owner === true && isTop === true && !!item && item.hidden !== true

// 상태 배지 색 이름 - 운영 중은 ok, 응답 없음은 err, 멈춤·모름은 빈 글 (웹 CSS 클래스와 같은 값)
export const stateBadgeClass = (state) => (state === 'running' ? 'ok' : state === 'unresponsive' ? 'err' : '')

// 카드의 상세 화면 경로 - 번호가 이상하면 목록으로
export const listingPath = (card) => (isValidId(String(card?.g_l_id)) ? `${GALLERY_PATH}/${card.g_l_id}` : GALLERY_PATH)

// 신고가 접수됐다는 안내 - 같은 사람의 두 번째 신고는 세지 않는다
export const reportedText = (counted) => (counted ? '신고했습니다. 여러 사람이 신고하면 자동으로 가려집니다.' : '이미 신고한 항목입니다.')

// 글쓰기 자리에 [로그인]을 보일지 - 로그아웃 상태이고 서버가 로그인을 열었을 때만 (웹 authNavLinkView 와 같다)
export const showLoginButton = ({ config, status } = {}) => status === 'signed_out' && config?.login_available === true

// 의견 상자(가운데)의 높이 계산 - 상세 화면은 위 고정 묶음·가운데 의견 상자·아래 고정 묶음을 한 화면에 맞춘다 (인시던트 상세와 같은 방식)
// 상자의 바닥 높이 - 이보다 작아지면 상자를 더 줄이지 않고 바깥 틀이 스크롤을 받는다 (안전망)
export const MIDDLE_MIN = 120
// 묶음 사이 간격 (theme spacing.md)
export const GROUP_GAP = 12

// 의견 상자가 쓸 수 있는 최대 높이 - 측정값(사용 가능 높이·위·아래 묶음)이 하나라도 없으면 제한하지 않는다(undefined)
// 계산 예 (로그인한 비주인, 설명 2줄, 의견 입력칸이 3줄 상한일 때): 위 194 + 아래 234 + 간격 24 = 452
//  - 360x740 (안쪽 676): 676 - 452 = 224 -> 상자 224 (바닥 120 이상, 바깥 스크롤 없음)
//  - 390x844 (안쪽 780): 780 - 452 = 328
//  - 키보드가 올라와 안쪽이 400 으로 줄면: 400 - 452 < 120 -> 120 (이때만 바깥 틀이 스크롤)
export function middleBoxMax({ available, topH, bottomH } = {}) {
  if (![available, topH, bottomH].every((value) => Number.isFinite(value))) return undefined
  return Math.max(MIDDLE_MIN, available - topH - bottomH - GROUP_GAP * 2)
}

const LOGIN_REASON = '로그인하면 공개할 수 있습니다'
const NOT_RUNNING_REASON = '실행 중인 배포만 공개할 수 있습니다'
const HIDDEN_REASON = '신고로 숨겨졌습니다. 공개 설정을 바꿀 수 없습니다'

// 공개 카드가 보일 모습 - { mode, reason, canPublish, canEdit, canUnpublish } (웹 publishCardState 와 같다)
// mode: login(로그인 안 함 - 서버를 부르지 않는다) · loading(내 공개 상태를 받는 중) · cannot(켤 수 없음, reason 이 이유) ·
// form(켜기 폼) · published(공개 중 - 배포가 멈췄어도 수정·끄기 가능) · hidden(신고로 숨겨짐 - 아무것도 못 바꿈, 서버도 409)
export function publishCardState({ deployStatus, mine, signedIn } = {}) {
  const base = { reason: '', canPublish: false, canEdit: false, canUnpublish: false }
  if (signedIn !== true) return { ...base, mode: 'login', reason: LOGIN_REASON }
  if (!mine || typeof mine !== 'object') return { ...base, mode: 'loading' }
  if (mine.hidden === true) return { ...base, mode: 'hidden', reason: HIDDEN_REASON }
  if (mine.is_public === true) return { ...base, mode: 'published', canEdit: true, canUnpublish: true }
  if (deployStatus !== 'running') return { ...base, mode: 'cannot', reason: NOT_RUNNING_REASON }
  return { ...base, mode: 'form', canPublish: true }
}

// [공개 끄기] 확인 창 문구 - 숨긴 의견까지 함께 지워진다고 항상 알린다 (숫자는 공개 화면이 보여 주는 수라서 "보이는 의견"으로만)
export function unpublishConfirmText(feedbackCount) {
  const tail = '지워집니다. 다시 켜면 처음부터 시작합니다.'
  const feedback = Number.isInteger(feedbackCount) && feedbackCount > 0 ? `달린 의견(보이는 의견 ${feedbackCount}개, 숨긴 의견 포함)과` : '달린 의견(숨긴 의견 포함)과'
  return `공개를 끄면 갤러리 목록에서 사라지고, ${feedback} 신고도 함께 ${tail}`
}

// [숨기기] 확인 창 - 제목과 문구 (숨김은 주인이 되돌릴 수 없다)
export const HIDE_CONFIRM_TITLE = '이 의견을 숨길까요?'
export const hideConfirmText = () => '숨긴 의견은 다른 방문자에게 보이지 않고, 직접 되돌릴 수 없습니다. 작성자와 서비스 주인에게만 "숨겨진 의견"으로 남습니다.'

// 수정 폼이 공개 중인 값과 달라졌는지 - 앞뒤 공백은 무시 (같으면 [저장]을 막는다)
export const publishFormChanged = (mine, { title, description } = {}) => (
  (mine?.title ?? '') !== String(title ?? '').trim() || (mine?.description ?? '') !== String(description ?? '').trim()
)

// 갤러리 공개 카드를 보이는 상태 - 진행 중·삭제 중에는 숨긴다 (공개 중이던 배포도 다시 배포하는 동안만 가려진다)
const PUBLISH_CARD_STATUSES = ['running', 'stopped', 'failed', 'needs_input']

export const showsPublishCard = (status) => PUBLISH_CARD_STATUSES.includes(status)

// 게시 뒤 자동 캡처를 기다리며 다시 받는 간격·횟수(약 30초) - 웹 constants.js 와 같다
export const SCREENSHOT_POLL_MS = 3000
export const SCREENSHOT_POLL_MAX = 10

// 서버가 준 초안을 폼 값으로 - 글이 아니면 빈 글, 앞뒤 공백을 떼고 상한까지만
export function prefillToForm(draft) {
  const clip = (value, max) => (typeof value === 'string' ? [...value.trim()].slice(0, max).join('') : '')
  return { title: clip(draft?.title, TITLE_MAX), description: clip(draft?.description, DESCRIPTION_MAX) }
}

// 폼에 초안을 채울지 - 사용자가 아직 아무것도 쓰지 않았을 때만
export const shouldApplyPrefill = ({ title, description } = {}) => trimmedLength(title) === 0 && trimmedLength(description) === 0

// 화면 이미지의 전체 주소 - 서버가 준 같은 서버의 /api/gallery/<번호>/screenshot[?v=…] 만 base 에 붙인다. 그 밖은 null
export function screenshotUri(url, base) {
  const ok = typeof url === 'string' && /^\/api\/gallery\/\d+\/screenshot(\?v=\d+)?$/.test(url)
  return ok ? `${String(base ?? '').replace(/\/+$/, '')}${url}` : null
}

// 게시 뒤 자동 캡처가 끝났는지 다시 받아 볼지 - 공개 중이고 화면이 아직 없고 횟수가 남았을 때
export const shouldPollScreenshot = (mine, tries) => mine?.is_public === true && mine.hidden !== true && screenshotUri(mine.screenshot_url, '') === null && tries < SCREENSHOT_POLL_MAX

// 정렬 값이 허용 목록 안인지 - 아니면 기본(최신순)
export const normalizeSort = (sort) => (SORTS.some((item) => item.value === sort) ? sort : DEFAULT_SORT)

// 검색어를 상한(60자)까지만 자른다 - 글자 수는 글자 단위
export const clipSearch = (value) => (typeof value === 'string' ? [...value].slice(0, SEARCH_MAX).join('') : '')

// 탭 값이 허용 목록 안인지 - 아니면 전체. 로그인하지 않았으면 내 글·좋아요한 글은 전체로 돌린다
export const normalizeScope = (scope, signedIn = true) => (SCOPES.some((item) => item.value === scope && (signedIn === true || !item.needsLogin)) ? scope : DEFAULT_SCOPE)

// 언어·상태 필터 값 - 허용 목록 밖이면 빈 글(필터 없음)
export const normalizeLanguage = (language) => (LANGUAGE_FILTERS.some((item) => item.value === language) ? language : '')
export const normalizeState = (state) => (STATE_FILTERS.some((item) => item.value === state) ? state : '')

// 목록 요청의 쿼리 문자열 - 최신순·전체·필터 없음은 생략하고, 빈 검색어는 보내지 않는다 (앞에 ? 없이)
export function listQuery({ after, offset, sort, q, scope, language, state } = {}) {
  const params = new URLSearchParams()
  if (after !== undefined && after !== null) params.set('after', String(after))
  const useSort = normalizeSort(sort)
  if (useSort !== DEFAULT_SORT) params.set('sort', useSort)
  const useScope = normalizeScope(scope)
  if (useScope !== DEFAULT_SCOPE) params.set('scope', useScope)
  const useLanguage = normalizeLanguage(language)
  if (useLanguage) params.set('language', useLanguage)
  const useStateValue = normalizeState(state)
  if (useStateValue) params.set('state', useStateValue)
  const text = clipSearch(q).trim()
  if (text) params.set('q', text)
  if (Number.isInteger(offset) && offset > 0) params.set('offset', String(offset))
  return params.toString()
}

// 다음 쪽 요청 값 - 최신순은 마지막 카드 번호(after), 좋아요·접속자순은 이미 받은 카드 수(offset). 카드가 없으면 null
export function nextPage(cards, sort) {
  if (!Array.isArray(cards) || cards.length === 0) return null
  if (normalizeSort(sort) === DEFAULT_SORT) {
    const after = nextCursor(cards)
    return after === null ? null : { after }
  }
  return { offset: cards.length }
}

// 빈 목록 안내 - 검색·필터 중이면 조건에 맞는 글이 없다고, 탭마다 다른 빈 상태 문구 (오류가 아니다)
export function emptyListText(q, { scope, language, state } = {}) {
  if (typeof q === 'string' && q.trim()) return '검색 결과가 없습니다.'
  if (normalizeLanguage(language) || normalizeState(state)) return '조건에 맞는 서비스가 없습니다.'
  if (scope === 'mine') return '아직 공개한 서비스가 없습니다. 배포 상세에서 공개할 수 있습니다.'
  if (scope === 'liked') return '아직 좋아요한 서비스가 없습니다.'
  return '아직 공개된 서비스가 없습니다.'
}

// 내 글 탭에서 숨김 처리된 카드인지 - 숨김됨 배지를 보인다
export const isHiddenCard = (card, scope) => scope === 'mine' && card?.hidden === true

// 상세의 공유용 절대 주소 - base 는 서버 주소(BASE_URL, 같은 서버가 웹 화면도 낸다). 번호가 이상하거나 base 가 http(s)가 아니면 null
export function listingUrl(base, g_l_id) {
  const id = String(g_l_id)
  if (typeof base !== 'string' || !/^https?:\/\//.test(base) || !isValidId(id)) return null
  return `${base.replace(/\/+$/, '')}${GALLERY_PATH}/${id}`
}

// 통계 줄 글 - 숫자가 이상하면 0
export const statsTotalText = (total) => [
  `공개 글 ${safeCount(total?.listings)}개`,
  `좋아요 ${safeCount(total?.like_count)}`,
  `접속 ${safeCount(total?.view_count)}`,
  `의견 ${safeCount(total?.feedback_count)}`,
].join(' · ')
export const statsRowText = (item) => `좋아요 ${safeCount(item?.like_count)} · 접속 ${safeCount(item?.view_count)} · 의견 ${safeCount(item?.feedback_count)}`

// 통계 응답을 화면 값으로 - 모양이 다르면 빈 목록과 0
export function readStats(data) {
  const items = Array.isArray(data?.items) ? data.items.filter((item) => isValidId(String(item?.g_l_id))) : []
  return { items, total: data?.total && typeof data.total === 'object' ? data.total : {} }
}

// 게시일 글 - "12월 12일" (읽을 수 없으면 빈 글자)
export function publishedText(iso) {
  const full = formatTime(iso)
  const day = full.split(' ').slice(0, 2).join(' ')
  return day ? `${day} 게시` : ''
}

// 좋아요·접속자 수를 보이는 글로 - 정수가 아니면 0
const safeCount = (n) => (Number.isInteger(n) && n > 0 ? n : 0)
export const likeCountText = (n) => `좋아요 ${safeCount(n)}`
export const viewCountText = (n) => `접속 ${safeCount(n)}`

// 게시자 별명 글 - 비었으면 "익명"
export const authorText = (nick) => (typeof nick === 'string' && nick.trim() ? nick.trim() : '익명')

// 좋아요 버튼을 누를 수 있는지 - 로그인했고 내 글이 아닐 때만 (목록 카드는 주인 여부를 모르므로 서버 409 가 다시 막는다)
export const canLike = (card, signedIn) => signedIn === true && !!card && card.is_owner !== true

// 좋아요를 누른 직후 화면에 먼저 보일 카드 - 눌렀다면 취소, 아니면 1 올린다 (서버 답이 오면 그 값으로 바꾼다)
export function optimisticLike(card) {
  const liked = card?.liked_by_me === true
  const count = safeCount(card?.like_count)
  return { ...card, liked_by_me: !liked, like_count: liked ? Math.max(0, count - 1) : count + 1 }
}

// 서버 답({liked, like_count})을 카드에 반영한다 - 형식이 다르면 카드를 그대로 둔다
export function applyLikeResult(card, result) {
  if (typeof result?.liked !== 'boolean' || !Number.isInteger(result.like_count)) return card
  return { ...card, liked_by_me: result.liked, like_count: result.like_count }
}

// 목록에서 한 카드만 바꾼다
export const replaceCard = (cards, next) => (Array.isArray(cards) ? cards.map((card) => (card.g_l_id === next.g_l_id ? next : card)) : cards)

// 좋아요 오류 문구 - 409 내 서비스 · 404 내려간 서비스 · 401/403 로그인 필요, 그 밖은 공통 안내
export function likeErrorText(error) {
  switch (error?.status) {
    case 409: return '내 서비스에는 좋아요를 누를 수 없습니다'
    case 404: return '공개가 꺼졌거나 가려진 서비스입니다'
    case 401:
    case 403: return '로그인해야 좋아요를 누를 수 있습니다'
    default: return errorText(error)
  }
}

// 화면 다시 찍기 오류 문구 - 429 는 남은 초, 409·403·404 는 서버가 준 한국어 문구(없으면 기본)
export function recaptureErrorText(error) {
  if (error?.status === 429) return errorText(error)
  if (error?.status === 403) return '서비스 주인만 화면을 다시 찍을 수 있습니다'
  if (error?.status === 404) return '공개된 서비스가 없습니다'
  if (error?.status === 409) {
    const message = typeof error.message === 'string' ? error.message.trim() : ''
    return message && !/^요청 실패 \(\d+\)$/.test(message) ? message : '지금은 화면을 다시 찍을 수 없습니다. 화면을 직접 올려 주세요'
  }
  return errorText(error)
}

// 다시 찍은 화면이 왔는지 - 처음 화면 주소(?v=…)와 달라졌을 때
export const screenshotChanged = (before, after) => screenshotUri(after, '') !== null && after !== before

// 다시 찍은 뒤 상세를 더 받아 볼지 - 화면이 안 바뀌었고 횟수가 남았을 때
export const shouldPollRecapture = (before, current, tries) => !screenshotChanged(before, current) && tries < RECAPTURE_POLL_MAX

// 상세에서 주인이 고칠 수 있는지 - 서버가 owner_deploy_id 를 줬을 때(주인에게만 온다)
export const canOwnerEdit = (detail, signedIn) => signedIn === true && Number.isInteger(detail?.owner_deploy_id) && detail.owner_deploy_id > 0
