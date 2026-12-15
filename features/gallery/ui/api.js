import { request } from '@shared/ui/api.js'
import { isValidId } from '@shared/ui/isValidId.js'

import { listQuery } from './logic.js'

// 번호를 검사해 문자열로 돌려준다 - 양의 정수가 아니면 요청을 보내지 않고 던진다
function checkedId(value) {
  const text = typeof value === 'number' ? String(value) : value
  if (!isValidId(text)) throw new Error('잘못된 번호입니다')
  return text
}

// 신고 사유 - 비었거나 없으면 null (서버는 빈 글 ""을 422 로 거절한다)
const reasonOrNull = (reason) => (typeof reason === 'string' && reason.trim() ? reason.trim() : null)

// features/gallery/router.py 와 1:1 (공개 목록·상세는 토큰이 없어도 열린다)
// after = 최신순 커서(g_l_id), opts = { sort, q, offset, scope, language, state } (좋아요·접속자순은 offset 으로 이어 받는다)
export const galleryList = async (after, opts = {}) => {
  const hasAfter = after !== undefined && after !== null
  const query = listQuery({ after: hasAfter ? checkedId(after) : undefined, ...opts })
  return request(query ? `/api/gallery?${query}` : '/api/gallery')
}
export const galleryStats = async () => request('/api/me/gallery/stats')
export const galleryLike = async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}/like`, { method: 'POST' })
export const galleryRecapture = async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}/recapture`, { method: 'POST' })
export const galleryDetail = async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}`)
export const galleryMine = async (d_id) => request(`/api/deploys/${checkedId(d_id)}/gallery`)
export const galleryPublish = async (d_id, { title, description }) => request(`/api/deploys/${checkedId(d_id)}/gallery`, { method: 'PUT', body: { title, description } })
export const galleryPrefill = async (d_id) => request(`/api/gallery/prefill/${checkedId(d_id)}`)
// 화면 직접 올리기 - 원본 바이트 그대로 (Content-Type 은 파일 종류)
export const galleryScreenshotUpload = async (g_l_id, file) => request(`/api/gallery/${checkedId(g_l_id)}/screenshot`, { method: 'PUT', body: file, headers: { 'Content-Type': file.type } })
export const galleryUnpublish = async (d_id) => request(`/api/deploys/${checkedId(d_id)}/gallery`, { method: 'DELETE' })
export const feedbackCreate = async (g_l_id, { kind, body, parent_id }) => request(`/api/gallery/${checkedId(g_l_id)}/feedbacks`, {
  method: 'POST',
  body: { kind, body, parent_id: parent_id ?? null },
})
export const feedbackReport = async (f_id, reason) => request(`/api/feedbacks/${checkedId(f_id)}/report`, { method: 'POST', body: { reason: reasonOrNull(reason) } })
export const listingReport = async (g_l_id, reason) => request(`/api/gallery/${checkedId(g_l_id)}/report`, { method: 'POST', body: { reason: reasonOrNull(reason) } })
export const feedbackHide = async (f_id) => request(`/api/feedbacks/${checkedId(f_id)}/hide`, { method: 'POST' })

// 한데 묶어 쓰는 쪽을 위한 객체
export const galleryApi = {
  list: galleryList,
  stats: galleryStats,
  like: galleryLike,
  recapture: galleryRecapture,
  detail: galleryDetail,
  mine: galleryMine,
  prefill: galleryPrefill,
  screenshotUpload: galleryScreenshotUpload,
  publish: galleryPublish,
  unpublish: galleryUnpublish,
  feedbackCreate,
  feedbackReport,
  listingReport,
  feedbackHide,
}
