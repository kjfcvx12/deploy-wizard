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
