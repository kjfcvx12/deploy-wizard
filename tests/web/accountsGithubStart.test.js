import test from 'node:test'
import assert from 'node:assert/strict'
import { githubInstallTarget, GITHUB_START_PATH } from '../../features/accounts/ui/logic.js'

// 서버 GH_START_PATH 와 같아야 한다 (features/accounts/services.py) - 서버가 /api/accounts/github/start?t=<티켓> 상대 주소를 준다 (D7)
test('start path matches the server route', () => {
  assert.equal(GITHUB_START_PATH, '/api/accounts/github/start')
})

test('the server start URL (relative, with ticket) is allowed as is', () => {
  const url = '/api/accounts/github/start?t=eyJhbGciOiJIUzI1NiJ9.eyJ0eXAiOiJnaF90aWNrZXQifQ.sig-_'
  assert.equal(githubInstallTarget(url), url)
})

test('an https GitHub URL from an older server is still allowed', () => {
  const url = 'https://github.com/apps/deploy-wizard/installations/new?state=abc'
  assert.equal(githubInstallTarget(url), url)
})

test('anything else is refused', () => {
  const bad = [
    undefined, null, '', 5, {}, [], 'http://github.com/apps/x/installations/new',
    '//evil.example.com/api/accounts/github/start?t=x', '/api/accounts/github/start', '/api/accounts/github/start?x=1',
    '/api/accounts/github/start?t=a b', '/api/accounts/github/start?t=a\\b', '/api/accounts/github/start?t=a\nb',
    '/api/accounts/github/callback?t=x', '/api/accounts/github/start/../x?t=x'.replace('start/../x', 'startx'),
    'javascript:alert(1)', 'data:text/html,x', 'ftp://x', 'start?t=x', 'http://localhost:5173/api/accounts/github/start?t=x',
  ]
  for (const value of bad) assert.equal(githubInstallTarget(value), null, String(value))
})
