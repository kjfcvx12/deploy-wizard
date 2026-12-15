// 갤러리 화면 상수 - 글자 수 상한은 서버(features/gallery/scheme.py)와 같다
export const TITLE_MAX = 60
export const DESCRIPTION_MAX = 200
export const FEEDBACK_MAX = 500
export const REPORT_REASON_MAX = 200

export const FEEDBACK_KINDS = Object.freeze(['comment', 'suggestion'])
export const KIND_LABEL = Object.freeze({ comment: '댓글', suggestion: '개선 제안' })
export const STATE_LABEL = Object.freeze({ running: '운영 중', stopped: '멈춤', unresponsive: '응답 없음' })

export const GALLERY_PATH = '/gallery'
export const PAGE_SIZE = 20

// 화면 이미지 - 서버(features/gallery)와 같은 종류·크기 상한, 게시 뒤 자동 캡처를 기다리며 다시 받는 간격·횟수(약 30초)
export const SCREENSHOT_TYPES = Object.freeze(['image/png', 'image/jpeg', 'image/webp'])
export const SCREENSHOT_MAX_BYTES = 1024 * 1024
export const SCREENSHOT_POLL_MS = 3000
export const SCREENSHOT_POLL_MAX = 10

// 검색·정렬 - 검색어 상한은 서버와 같고(60자), 입력을 멈추고 이 시간(ms)이 지나면 목록을 다시 받는다
export const SEARCH_MAX = 60
export const SEARCH_DEBOUNCE_MS = 400
export const SORTS = Object.freeze([
  { value: 'latest', label: '최신순' },
  { value: 'likes', label: '좋아요순' },
  { value: 'views', label: '접속자순' },
])
export const DEFAULT_SORT = 'latest'

// 화면 다시 찍기 뒤 새 화면이 오는지 다시 받아 보는 간격·횟수(약 30초)
export const RECAPTURE_POLL_MS = 3000
export const RECAPTURE_POLL_MAX = 10

// 목록 탭·필터 - 서버(features/gallery/router.py)가 받는 값과 같다. 내 글·좋아요한 글은 로그인했을 때만 보인다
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
