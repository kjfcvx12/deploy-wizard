import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const {
  CONFIG_OFF, userDisplayName, topbarUserView, meViewState, runLogout, LOGOUT_FAILED_STATE, logoutFailedFromState,
} = await import('../../features/auth/ui/authLogic.js')

test('userDisplayName: name first, then the email local part, never empty', () => {
  assert.equal(userDisplayName({ name: '  강민구 ', email: 'a@b.c' }), '강민구')
  assert.equal(userDisplayName({ name: '', email: 'kim.dev@example.com' }), 'kim.dev')
  assert.equal(userDisplayName({ name: '   ', email: ' lee@x.io ' }), 'lee')
  assert.equal(userDisplayName({ name: null, email: '@x.io' }), '내 정보')
  assert.equal(userDisplayName({ name: 42, email: 7 }), '내 정보')
  assert.equal(userDisplayName({ email: 'noatsign' }), 'noatsign')
  assert.equal(userDisplayName(null), '내 정보')
  assert.equal(userDisplayName(undefined), '내 정보')
})

test('topbarUserView: signed in shows the nickname linked to /me, login link only when possible, else nothing', () => {
  const on = { ...CONFIG_OFF, login_available: true }
  assert.deepEqual(topbarUserView({ config: on, status: 'signed_in', path: '/', user: { name: '민구' } }), { kind: 'user', name: '민구', to: '/me' })
  assert.deepEqual(topbarUserView({ config: CONFIG_OFF, status: 'signed_in', path: '/', user: null }), { kind: 'user', name: '내 정보', to: '/me' })
  assert.deepEqual(topbarUserView({ config: on, status: 'signed_out', path: '/accounts?x=1', user: null }), { kind: 'login', label: '로그인', to: '/login?next=' + encodeURIComponent('/accounts?x=1') })
  assert.equal(topbarUserView({ config: CONFIG_OFF, status: 'signed_out', path: '/', user: null }), null)
  assert.equal(topbarUserView({ config: on, status: 'unknown', path: '/', user: null }), null)
})

test('meViewState: the login redirect returns to the sub page that was opened', () => {
  const base = { configError: false, status: 'signed_out', ended: false, hold: false }
  const on = { ...CONFIG_OFF, auth_required: true }
  assert.deepEqual(meViewState({ ...base, config: on, path: '/me/tokens' }), { kind: 'redirect', to: '/login?next=%2Fme%2Ftokens' })
  assert.deepEqual(meViewState({ ...base, config: on }), { kind: 'redirect', to: '/login?next=%2Fme' })
  // 끔 모드에서 로그인할 수 없으면 하위 화면도 처음으로
  assert.deepEqual(meViewState({ ...base, config: CONFIG_OFF, path: '/me/delete' }), { kind: 'redirect', to: '/' })
})

test('runLogout: holds first, leaves then releases when the server logged out', async () => {
  const calls = []
  await runLogout({
    hold: () => calls.push('hold'),
    signOut: async () => { calls.push('signOut'); return { serverLoggedOut: true } },
    leave: () => calls.push('leave'),
    showFailed: () => calls.push('failed'),
    release: () => calls.push('release'),
  })
  assert.deepEqual(calls, ['hold', 'signOut', 'leave', 'release'])
})

test('runLogout: shows the failure screen then releases when the server did not log out', async () => {
  const calls = []
  await runLogout({
    hold: () => calls.push('hold'),
    signOut: async () => ({ serverLoggedOut: false }),
    leave: () => calls.push('leave'),
    showFailed: () => calls.push('failed'),
    release: () => calls.push('release'),
  })
  assert.deepEqual(calls, ['hold', 'failed', 'release'])
})

test('runLogout: releases the hold once when signOut or leave throws', async () => {
  const calls = []
  await assert.rejects(runLogout({
    hold: () => calls.push('hold'),
    signOut: async () => { throw new Error('x') },
    leave: () => calls.push('leave'),
    showFailed: () => calls.push('failed'),
    release: () => calls.push('release'),
  }))
  assert.deepEqual(calls, ['hold', 'release'])
  const second = []
  await assert.rejects(runLogout({
    hold: () => second.push('hold'),
    signOut: async () => ({ serverLoggedOut: true }),
    leave: () => { throw new Error('이동 실패') },
    showFailed: () => second.push('failed'),
    release: () => second.push('release'),
  }))
  assert.deepEqual(second, ['hold', 'release'])
})

test('logoutFailedFromState: only the exact router state marks the logout-failed screen', () => {
  assert.equal(logoutFailedFromState(LOGOUT_FAILED_STATE), true)
  assert.equal(logoutFailedFromState({ ...LOGOUT_FAILED_STATE }), true)
  assert.equal(logoutFailedFromState(null), false)
  assert.equal(logoutFailedFromState(undefined), false)
  assert.equal(logoutFailedFromState({ logoutFailed: 'yes' }), false)
  assert.equal(logoutFailedFromState('logout_failed'), false)
})
