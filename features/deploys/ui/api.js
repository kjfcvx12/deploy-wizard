import { request } from '@shared/ui/api.js'

// features/deploys/router.py 와 1:1
export const deployApi = {
  getAll: () => request('/api/deploys'),
  getOne: (d_id) => request(`/api/deploys/${d_id}`),
  getLogs: (d_id, after = 0) => request(`/api/deploys/${d_id}/logs?after=${after}`),
  getIssues: (d_id) => request(`/api/deploys/${d_id}/issues`),
  getHealth: (d_id) => request(`/api/deploys/${d_id}/health`),
  getRemote: (repo_url, github_installation_id) => request(
    `/api/deploys/remote?repo_url=${encodeURIComponent(repo_url)}` +
    (github_installation_id ? `&github_installation_id=${github_installation_id}` : '')),
  // options 는 고른 것만 담긴 비용 옵션 (cpu, memory, planned_hours, min_tasks ...) - 없으면 본문이 지금까지와 같다
  create: (repo_url, branch, aws_account_id, github_installation_id, options) => request('/api/deploys', {
    method: 'POST',
    body: { repo_url, branch: branch || null, aws_account_id: aws_account_id || null, github_installation_id: github_installation_id || null, ...(options || {}) },
  }),
  redeploy: (d_id) => request(`/api/deploys/${d_id}/redeploy`, { method: 'POST' }),
  stop: (d_id) => request(`/api/deploys/${d_id}/stop`, { method: 'POST' }),
  start: (d_id) => request(`/api/deploys/${d_id}/start`, { method: 'POST' }),
  // query 는 databaseLogic.dbDeleteQuery 가 만든 "?db_policy=...&confirm_drop=true" (지울 DB 가 없으면 빈 글)
  remove: (d_id, query = '') => request(`/api/deploys/${d_id}${query}`, { method: 'DELETE' }),
  // DB 선택 - { mode, delete_policy? } 를 보내고 { deploy, message } 를 받는다
  answerDatabase: (d_id, body) => request(`/api/deploys/${d_id}/database`, { method: 'POST', body }),
  // 멈춘 배포의 DB 멈춤 다시 시도 - { message, snapshot_id }
  stopDatabase: (d_id) => request(`/api/deploys/${d_id}/database/stop`, { method: 'POST' }),
  // 보낸 항목만 바뀐다 ({ auto_redeploy, auto_recover })
  patchSettings: (d_id, body) => request(`/api/deploys/${d_id}/settings`, { method: 'PATCH', body }),
  // 헬스체크 이력 - hours 는 1~168
  getHealthHistory: (d_id, hours = 24) => request(`/api/deploys/${d_id}/health-history?hours=${hours}`),
}
