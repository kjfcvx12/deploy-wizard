import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const { NEED_AWS_TEXT, serverAwsAllowed, pickerBlocks, blockLabel, deployBlockedText } = await import('../../features/accounts/ui/serverAws.js')

const aws = { status: 'verified', aws_account_id: '123456789012' }
const github = { status: 'active', account_login: 'octo' }

// 응답이 이상하면 허락으로 본다 - 모를 때 선택지를 숨기지 않는다
test('serverAwsAllowed treats only an explicit false as not allowed', () => {
  assert.equal(serverAwsAllowed({ allowed: true }), true)
  assert.equal(serverAwsAllowed({ allowed: false }), false)
  assert.equal(serverAwsAllowed(null), true)
  assert.equal(serverAwsAllowed({}), true)
})

// 허락이 없으면 AWS 가 확인된 블록만 고를 수 있다 (GitHub 만 있는 블록은 서버 계정으로 가므로 거절된다)
test('pickerBlocks drops blocks without a verified AWS account when not allowed', () => {
  const blocks = [{ c_id: 1, aws }, { c_id: 2, github }, { c_id: 3, aws: { status: 'pending' } }]
  assert.deepEqual(pickerBlocks(blocks, true).map((b) => b.c_id), [1, 2])
  assert.deepEqual(pickerBlocks(blocks, false).map((b) => b.c_id), [1])
  assert.deepEqual(pickerBlocks(null, false), [])
})

test('blockLabel names the dev account only for allowed users', () => {
  const block = { label: '운영', github }
  assert.equal(blockLabel(block, true), '운영 — AWS 개발 계정 · GitHub octo')
  assert.equal(blockLabel(block, false), '운영 — AWS 연결 전 · GitHub octo')
  assert.equal(blockLabel({ label: '운영', aws }, false), '운영 — AWS 123456789012 · GitHub 없음 (public만)')
})

test('deployBlockedText blocks only when not allowed and no AWS account is picked', () => {
  assert.equal(deployBlockedText(false, ''), NEED_AWS_TEXT)
  assert.equal(deployBlockedText(false, '7'), '')
  assert.equal(deployBlockedText(true, ''), '')
})
