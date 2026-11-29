import test from 'node:test'
import assert from 'node:assert/strict'
import { githubCallbackResult } from '../../features/accounts/ui/logic.js'
import {
  GITHUB_CALLBACK_OK, GITHUB_CALLBACK_ERROR, GITHUB_CALLBACK_TAKEN, GITHUB_CALLBACK_UNVERIFIED, GITHUB_CALLBACK_REQUESTED, GITHUB_CALLBACK_ERROR_TEXT,
} from '../../features/accounts/ui/constants.js'

// 서버 GH_CALLBACK_* 주소의 값과 같아야 한다 (features/accounts/services.py)
test('callback result values match the server redirects', () => {
  assert.equal(GITHUB_CALLBACK_OK, 'github')
  assert.equal(GITHUB_CALLBACK_ERROR, 'github_error')
  assert.equal(GITHUB_CALLBACK_TAKEN, 'github_taken')
  assert.equal(GITHUB_CALLBACK_UNVERIFIED, 'github_unverified')
  assert.equal(GITHUB_CALLBACK_REQUESTED, 'github_requested')
})

test('connected=github is success with no error text', () => {
  assert.deepEqual(githubCallbackResult('?connected=github'), { connected: true, error: null, known: true })
})

test('github_error and github_taken map to their Korean notices', () => {
  assert.deepEqual(githubCallbackResult('?connected=github_error'),
    { connected: false, error: 'GitHub 연결에 실패했습니다. 다시 시도해 주세요', known: true })
  assert.deepEqual(githubCallbackResult('?connected=github_taken'),
    { connected: false, error: '이 GitHub 설치는 이미 다른 사용자가 연결했습니다', known: true })
  assert.equal(Object.keys(GITHUB_CALLBACK_ERROR_TEXT).length, 4)
})

test('github_unverified and github_requested map to their Korean notices', () => {
  assert.deepEqual(githubCallbackResult('?connected=github_unverified'),
    { connected: false, error: 'GitHub 계정으로 이 설치에 접근할 수 있는지 확인하지 못했습니다. GitHub 연결을 다시 시작해 주세요', known: true })
  assert.deepEqual(githubCallbackResult('?connected=github_requested'),
    { connected: false, error: '조직 관리자의 승인을 기다리고 있습니다. 승인된 뒤 다시 연결해 주세요', known: true })
})

test('unknown, missing or hostile values show nothing', () => {
  for (const search of ['', '?', '?connected=', '?connected=aws', '?connected=GITHUB', '?other=github_error', '?connected=constructor', '?connected=__proto__', undefined, null]) {
    assert.deepEqual(githubCallbackResult(search), { connected: false, error: null, known: false }, String(search))
  }
})

// 이미 스택이 있을 때 안내가 여는 스택 목록 주소 - 생성 주소와 같은 리전·콘솔, 해시만 목록으로
test('stackListUrl turns the stack-create url into the stack list url of the same region', async () => {
  const { stackListUrl } = await import('../../features/accounts/ui/logic.js')
  assert.equal(
    stackListUrl({ stack_create_url: 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create' }),
    'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks',
  )
  assert.equal(stackListUrl({}), '')
  assert.equal(stackListUrl(null), '')
})
