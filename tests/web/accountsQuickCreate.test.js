import test from 'node:test'
import assert from 'node:assert/strict'
import {
  normalizeAccountNumber, isValidAccountNumber, accountNumberHint, safeHttpsUrl, decideConnectPoll, startConnectPolling,
  CONNECT_POLL_INTERVAL_MS, CONNECT_POLL_TIMEOUT_MS, CONNECT_REQUEST_TIMEOUT_MS, CONNECT_WAITING_TEXT, CONNECT_TIMEOUT_TEXT,
} from '../../features/accounts/ui/logic.js'

const failure = (status, message) => Object.assign(new Error(message), { status })

test('account number: spaces and hyphens are stripped, must be exactly 12 digits', () => {
  assert.equal(normalizeAccountNumber('123 4567-89012'), '123456789012')
  assert.equal(normalizeAccountNumber(' 1234-5678-9012 '), '123456789012')
  assert.equal(normalizeAccountNumber(null), '')
  assert.equal(isValidAccountNumber('123 4567-89012'), true)
  assert.equal(isValidAccountNumber('12345678901'), false)
  assert.equal(isValidAccountNumber('1234567890123'), false)
  assert.equal(isValidAccountNumber('12345678901a'), false)
  assert.equal(isValidAccountNumber('1234567890a2'), false)
  assert.equal(isValidAccountNumber(''), false)
  assert.equal(isValidAccountNumber(undefined), false)
})

test('account number hint: empty or valid shows nothing, otherwise a Korean message', () => {
  assert.equal(accountNumberHint(''), '')
  assert.equal(accountNumberHint('1234-5678-9012'), '')
  assert.match(accountNumberHint('1234'), /12자리/)
  assert.match(accountNumberHint('1234'), /4자리/)
  assert.match(accountNumberHint('arn:aws'), /숫자/)
})

test('safeHttpsUrl accepts https only', () => {
  assert.equal(safeHttpsUrl('https://ap-northeast-2.console.aws.amazon.com/cloudformation/home#/x'), 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home#/x')
  for (const bad of ['http://example.com', 'javascript:alert(1)', 'data:text/html,x', '//example.com', 'not a url', '', null, undefined, 5]) {
    assert.equal(safeHttpsUrl(bad), null, String(bad))
  }
})

test('poll decision: verified is done, pending keeps waiting', () => {
  assert.deepEqual(decideConnectPoll({ account: { status: 'verified' }, elapsedMs: 1000 }), { action: 'done', message: '' })
  assert.deepEqual(decideConnectPoll({ account: { status: 'pending' }, elapsedMs: 1000 }), { action: 'continue', message: CONNECT_WAITING_TEXT })
})

test('poll decision: 4xx stops with the server message, 503 and network errors keep polling', () => {
  assert.deepEqual(decideConnectPoll({ error: failure(400, '역할 확인에 실패했습니다'), elapsedMs: 1000 }), { action: 'stop', message: '역할 확인에 실패했습니다' })
  assert.equal(decideConnectPoll({ error: failure(404, '없는 계정입니다') }).action, 'stop')
  assert.equal(decideConnectPoll({ error: failure(422, '12자리') }).action, 'stop')
  assert.equal(decideConnectPoll({ error: failure(500, '서버 오류') }).action, 'stop')

  const transient = decideConnectPoll({ error: failure(503, 'AWS가 잠시 응답하지 않습니다'), elapsedMs: 1000 })
  assert.equal(transient.action, 'continue')
  assert.match(transient.message, /AWS가 잠시 응답하지 않습니다/)
  assert.equal(decideConnectPoll({ error: failure(0, '서버에 연결할 수 없습니다') }).action, 'continue')
})

test('poll decision: an invalid row on a 200 is only the stale row, so keep waiting; timeout after 5 minutes only while still waiting', () => {
  assert.deepEqual(decideConnectPoll({ account: { status: 'invalid', last_error: '거절됨' } }), { action: 'continue', message: CONNECT_WAITING_TEXT })
  assert.equal(decideConnectPoll({ account: { status: 'invalid' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS }).action, 'timeout')
  assert.equal(decideConnectPoll({ account: { status: 'pending' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS - 1 }).action, 'continue')
  assert.deepEqual(decideConnectPoll({ account: { status: 'pending' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS }), { action: 'timeout', message: CONNECT_TIMEOUT_TEXT })
  assert.equal(decideConnectPoll({ error: failure(503, 'x'), elapsedMs: CONNECT_POLL_TIMEOUT_MS }).action, 'timeout')
  // 시간이 지나도 이미 연결됐거나 확정 오류면 그대로 알린다
  assert.equal(decideConnectPoll({ account: { status: 'verified' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS * 2 }).action, 'done')
  assert.equal(decideConnectPoll({ error: failure(400, 'x'), elapsedMs: CONNECT_POLL_TIMEOUT_MS * 2 }).action, 'stop')
})

test('timeout constants are 5 s ticks up to 5 minutes, one request gets 15 s', () => {
  assert.equal(CONNECT_POLL_INTERVAL_MS, 5000)
  assert.equal(CONNECT_POLL_TIMEOUT_MS, 300000)
  assert.equal(CONNECT_REQUEST_TIMEOUT_MS, 15000)
  assert.match(CONNECT_TIMEOUT_TEXT, /직접 하기.*ExternalId/)
})

// 가짜 시계 - 시간을 직접 흘려 보낸다
function fakeClock() {
  let time = 0
  let next = 1
  const timers = new Map()
  return {
    now: () => time,
    setTimer: (fn, ms) => { const id = next++; timers.set(id, { fn, at: time + ms }); return id },
    clearTimer: (id) => { timers.delete(id) },
    pending: () => timers.size,
    async advance(ms) {
      time += ms
      for (const [id, t] of [...timers]) {
        if (t.at <= time) { timers.delete(id); await t.fn() }
      }
    },
  }
}

test('polling: pending, pending, then verified calls back once and stops scheduling', async () => {
  const clock = fakeClock()
  const answers = [{ status: 'pending' }, { status: 'pending' }, { status: 'verified', a_id: 7 }]
  let calls = 0
  const steps = []
  startConnectPolling({ connect: async () => answers[calls++], onStep: (step, account) => steps.push([step.action, account?.a_id]), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  await clock.advance(5000)
  await clock.advance(5000)
  assert.deepEqual(steps, [['continue', undefined], ['continue', undefined], ['done', 7]])
  assert.equal(clock.pending(), 0)
  await clock.advance(60000)
  assert.equal(calls, 3)
})

test('polling: a 4xx stops without scheduling another call', async () => {
  const clock = fakeClock()
  let calls = 0
  const steps = []
  startConnectPolling({ connect: async () => { calls++; throw failure(400, '틀렸습니다') }, onStep: (step) => steps.push(step), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  assert.deepEqual(steps, [{ action: 'stop', message: '틀렸습니다' }])
  assert.equal(clock.pending(), 0)
  await clock.advance(60000)
  assert.equal(calls, 1)
})

test('polling: 503 keeps polling and then times out after 5 minutes', async () => {
  const clock = fakeClock()
  let calls = 0
  const steps = []
  startConnectPolling({ connect: async () => { calls++; throw failure(503, '잠시 후') }, onStep: (step) => steps.push(step.action), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  for (let i = 0; i < 70; i++) await clock.advance(5000)
  assert.equal(steps.at(-1), 'timeout')
  assert.equal(steps.filter((a) => a === 'continue').length, 60)
  assert.equal(calls, 61)
  assert.equal(clock.pending(), 0)
})

test('polling: stop() clears the pending timer', async () => {
  const clock = fakeClock()
  const steps = []
  const stop = startConnectPolling({ connect: async () => ({ status: 'pending' }), onStep: (step) => steps.push(step.action), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(clock.pending(), 1)
  stop()
  assert.equal(clock.pending(), 0)
  await clock.advance(60000)
  assert.deepEqual(steps, ['continue'])
})

test('polling: a response that arrives after stop() is dropped (no callback, no new timer)', async () => {
  const clock = fakeClock()
  let resolveLate
  const steps = []
  const stop = startConnectPolling({ connect: () => new Promise((resolve) => { resolveLate = resolve }), onStep: (step) => steps.push(step.action), ...clock })
  stop()
  resolveLate({ status: 'verified' })
  await new Promise((resolve) => setImmediate(resolve))
  assert.deepEqual(steps, [])
  assert.equal(clock.pending(), 0)
})

test('polling: a hung request times out after 15 s as a status-0 error and polling goes on', async () => {
  const clock = fakeClock()
  let calls = 0
  const steps = []
  startConnectPolling({ connect: () => { calls++; return new Promise(() => {}) }, onStep: (step) => steps.push(step), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(calls, 1)
  assert.deepEqual(steps, [])
  await clock.advance(CONNECT_REQUEST_TIMEOUT_MS)
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(steps.length, 1)
  assert.equal(steps[0].action, 'continue')
  assert.match(steps[0].message, /서버 응답이 늦습니다/)
  // 다음 확인은 또 걸려 있으므로 기다리지 않는다 (가짜 시계는 그 요청의 제한 시간을 아직 흘리지 않았다)
  clock.advance(CONNECT_POLL_INTERVAL_MS)
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(calls, 2)
})

test('polling: a request that finishes in time leaves no request timer behind', async () => {
  const clock = fakeClock()
  startConnectPolling({ connect: async () => ({ status: 'verified', a_id: 1 }), onStep: () => {}, ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(clock.pending(), 0)
})

test('polling: an invalid row on a 200 keeps polling instead of stopping', async () => {
  const clock = fakeClock()
  const steps = []
  startConnectPolling({ connect: async () => ({ status: 'invalid', last_error: '예전 오류' }), onStep: (step) => steps.push(step.action), ...clock })
  await new Promise((resolve) => setImmediate(resolve))
  assert.deepEqual(steps, ['continue'])
  assert.equal(clock.pending(), 1)
})
