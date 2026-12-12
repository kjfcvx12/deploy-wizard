import { NETWORK_ERROR_TEXT } from '@shared/ui/api.js'
import { DESCRIPTION_MAX, FEEDBACK_KINDS, FEEDBACK_MAX, KIND_LABEL, STATE_LABEL, TITLE_MAX } from './constants.js'

const FALLBACK_ERROR = '처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요'
const RATE_LIMIT_FALLBACK = '요청이 너무 많습니다. 잠시 뒤에 다시 시도해 주세요'

// 앞뒤 공백을 뗀 글자 수 (서버가 세는 방식과 같게 글자 단위)
const trimmedLength = (value) => (typeof value === 'string' ? [...value.trim()].length : 0)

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
