import { request } from '../api'
import { isValidId, listQuery } from './logic'

// 번호를 검사해 문자열로 돌려준다 - 양의 정수가 아니면 요청을 보내지 않고 던진다
function checkedId(value) {
  const text = typeof value === 'number' ? String(value) : value
  if (!isValidId(text)) throw new Error('잘못된 번호입니다')
  return text
}

// 신고 사유 - 비었거나 없으면 null (서버는 빈 글 ""을 422 로 거절한다)
const reasonOrNull = (reason) => (typeof reason === 'string' && reason.trim() ? reason.trim() : null)

// features/gallery/router.py 와 1:1 (웹 features/gallery/ui/api.js 와 같은 주소·메서드·본문, 공개 목록·상세는 토큰이 없어도 열린다)
export const galleryApi = {
  // after = 최신순 커서(g_l_id), opts = { sort, q, offset, scope, language, state } (좋아요·접속자순은 offset 으로 이어 받는다)
  list: async (after, opts = {}) => {
    const hasAfter = after !== undefined && after !== null
    const query = listQuery({ after: hasAfter ? checkedId(after) : undefined, ...opts })
    return request(query ? `/api/gallery?${query}` : '/api/gallery')
  },
  stats: async () => request('/api/me/gallery/stats'),
  like: async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}/like`, { method: 'POST' }),
  recapture: async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}/recapture`, { method: 'POST' }),
  detail: async (g_l_id) => request(`/api/gallery/${checkedId(g_l_id)}`),
  mine: async (d_id) => request(`/api/deploys/${checkedId(d_id)}/gallery`),
  publish: async (d_id, { title, description }) => request(`/api/deploys/${checkedId(d_id)}/gallery`, { method: 'PUT', body: { title, description } }),
  prefill: async (d_id) => request(`/api/gallery/prefill/${checkedId(d_id)}`),
  unpublish: async (d_id) => request(`/api/deploys/${checkedId(d_id)}/gallery`, { method: 'DELETE' }),
  feedbackCreate: async (g_l_id, { kind, body, parent_id }) => request(`/api/gallery/${checkedId(g_l_id)}/feedbacks`, {
    method: 'POST',
    body: { kind, body, parent_id: parent_id ?? null },
  }),
  feedbackReport: async (f_id, reason) => request(`/api/feedbacks/${checkedId(f_id)}/report`, { method: 'POST', body: { reason: reasonOrNull(reason) } }),
  listingReport: async (g_l_id, reason) => request(`/api/gallery/${checkedId(g_l_id)}/report`, { method: 'POST', body: { reason: reasonOrNull(reason) } }),
  feedbackHide: async (f_id) => request(`/api/feedbacks/${checkedId(f_id)}/hide`, { method: 'POST' }),
}

// 내 갤러리 별명 - 비우면(null) 자동 별명으로 되돌린다 (웹 features/auth/ui/api.js 의 getNick·putNick)
export const nickApi = {
  get: async () => request('/api/me/nick'),
  put: async (nick) => request('/api/me/nick', { method: 'PUT', body: { nick } }),
}

// 내 데이터 내려받기·로그인 기기 (웹 features/auth/ui/api.js 의 exportMe·listSessions·deleteSession) - 앱은 JSON 을 받아 공유 시트로 넘긴다
export const meDataApi = {
  exportData: async () => request('/api/me/export'),
  listSessions: async () => request('/api/me/sessions'),
  deleteSession: async (id) => request(`/api/me/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' }),
}
