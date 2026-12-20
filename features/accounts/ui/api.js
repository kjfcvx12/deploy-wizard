import { request } from '@shared/ui/api.js'

// features/accounts/router.py 와 1:1
export const accountsApi = {
  // 연결 블록 - AWS 계정 하나 + GitHub 설치 하나
  listConnections: () => request('/api/accounts/connections'),
  createConnection: (label) => request('/api/accounts/connections', { method: 'POST', body: { label } }),
  createConnectionAws: (c_id) => request(`/api/accounts/connections/${c_id}/aws`, { method: 'POST' }),
  setConnectionAws: (c_id, aws_account_id) => request(`/api/accounts/connections/${c_id}`, { method: 'PATCH', body: { aws_account_id } }),
  setConnectionGithub: (c_id, github_installation_id) => request(`/api/accounts/connections/${c_id}`, { method: 'PATCH', body: { github_installation_id } }),
  deleteConnection: (c_id) => request(`/api/accounts/connections/${c_id}`, { method: 'DELETE' }),

  // 서버의 AWS 계정으로 연결 없이 배포해도 되는가 - { allowed: bool } (끔 모드는 항상 true)
  getServerAws: () => request('/api/accounts/server-aws'),

  listAws: () => request('/api/accounts/aws'),
  createAws: (label, region) => request('/api/accounts/aws', { method: 'POST', body: { label, region: region || null } }),
  attachRole: (a_id, role_arn) => request(`/api/accounts/aws/${a_id}/role-arn`, { method: 'PATCH', body: { role_arn } }),
  // 퀵 생성 뒤 계정 번호로 연결 확인 - 스택이 아직 없으면 pending 행이 그대로 온다 (화면이 다시 부른다)
  connectAws: (a_id, aws_account_id) => request(`/api/accounts/aws/${a_id}/connect`, { method: 'POST', body: { aws_account_id } }),
  // 같은 AWS 계정 번호로 이미 연결한 내 계정이 있는지 - { existing: null | { a_id, label, status } }. 번호·ARN·ExternalId 는 오지 않는다
  lookupAws: (aws_account_id) => request('/api/accounts/aws/lookup', { method: 'POST', body: { aws_account_id } }),
  reverifyAws: (a_id) => request(`/api/accounts/aws/${a_id}/reverify`, { method: 'POST' }),
  getTemplateStatus: (a_id) => request(`/api/accounts/aws/${a_id}/template-status`),
  deleteTemplateFiles: (a_id) => request(`/api/accounts/aws/${a_id}/template-files`, { method: 'DELETE' }),
  deleteAws: (a_id) => request(`/api/accounts/aws/${a_id}`, { method: 'DELETE' }),

  listGithub: () => request('/api/accounts/github'),
  getGithubInstallUrl: (c_id) => request('/api/accounts/github/install-url' + (c_id ? `?c_id=${c_id}` : '')),
  listGithubRepositories: (g_id) => request(`/api/accounts/github/${g_id}/repositories`),
  checkGithub: (g_id) => request(`/api/accounts/github/${g_id}/check`),
  deleteGithub: (g_id) => request(`/api/accounts/github/${g_id}`, { method: 'DELETE' }),
}
