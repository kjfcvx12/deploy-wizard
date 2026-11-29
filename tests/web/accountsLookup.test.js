import test from 'node:test'
import assert from 'node:assert/strict'
import { createAccountLookup, existingAccountNotice, LOOKUP_DEBOUNCE_MS } from '../../features/accounts/ui/logic.js'

// 가짜 시계 - 시간을 직접 흘려 보낸다
function fakeClock() {
  let time = 0
  let next = 1
  const timers = new Map()
  return {
    setTimer: (fn, ms) => { const id = next++; timers.set(id, { fn, at: time + ms }); return id },
    clearTimer: (id) => { timers.delete(id) },
    pending: () => timers.size,
    async advance(ms) {
      time += ms
      for (const [id, t] of [...timers]) {
        if (t.at <= time) { timers.delete(id); t.fn() }
      }
    },
  }
}

const settle = () => new Promise((resolve) => setImmediate(resolve))
const EXISTING = { a_id: 4, label: '운영 계정', status: 'verified' }

// 조회기 한 벌 - lookup 호출과 onResult 를 기록한다. answers: 번호 -> 응답(함수면 호출)
function setup(answers = {}) {
  const clock = fakeClock()
  const calls = []
  const results = []
  const ctl = createAccountLookup({
    lookup: async (number) => {
      calls.push(number)
      const answer = answers[number]
      if (typeof answer === 'function') return answer()
      return answer ?? { existing: null }
    },
    onResult: (value) => results.push(value),
    ...clock,
  })
  return { clock, calls, results, ctl }
}

test('notice: names the label and status, explains the ExternalId break, never contains the number', () => {
  const text = existingAccountNotice({ a_id: 4, label: '운영 계정', status: 'verified' })
  assert.match(text, /^이 AWS 계정은 이미 '운영 계정' 으로 연결되어 있습니다 \(연결됨\)\./)
  assert.match(text, /새 ExternalId 로 바뀌어 기존 연결이 끊어집니다/)
  assert.match(text, /이 창을 닫고 계정 화면에서 \[선택\]하세요/)
  assert.match(text, /그래도 새로 연결하려면 계속하세요\.$/)
  assert.match(existingAccountNotice({ ...EXISTING, status: 'invalid' }), /\(확인 실패\)/)
  assert.doesNotMatch(existingAccountNotice({ ...EXISTING, status: 'weird' }), /\(/)
})

test('notice: suppressed when the found account is the one being connected right now', () => {
  assert.equal(existingAccountNotice(EXISTING, 4), '')
  assert.match(existingAccountNotice(EXISTING, 5), /이미 '운영 계정' 으로 연결/)
  assert.match(existingAccountNotice(EXISTING, undefined), /이미 '운영 계정' 으로 연결/)
  assert.match(existingAccountNotice(EXISTING, null), /이미 '운영 계정' 으로 연결/)
})

test('notice: nothing to show without an existing account', () => {
  for (const bad of [null, undefined, {}, { label: 5 }, 'x']) assert.equal(existingAccountNotice(bad), '')
})

test('lookup: waits for the debounce, then asks once with the normalized number', async () => {
  const { clock, calls, results, ctl } = setup({ '123456789012': { existing: EXISTING } })
  assert.equal(LOOKUP_DEBOUNCE_MS, 400)
  ctl.schedule('1234-5678-9012')
  await clock.advance(LOOKUP_DEBOUNCE_MS - 1)
  assert.deepEqual(calls, [])
  await clock.advance(1)
  await settle()
  assert.deepEqual(calls, ['123456789012'])
  assert.deepEqual(results.at(-1), EXISTING)
})

test('lookup: an invalid or partial number never asks and clears the old notice', async () => {
  const { clock, calls, results, ctl } = setup({ '123456789012': { existing: EXISTING } })
  ctl.schedule('12345678901')
  ctl.schedule('')
  ctl.schedule('1234abcd5678')
  await clock.advance(5000)
  assert.deepEqual(calls, [])
  assert.equal(clock.pending(), 0)

  ctl.schedule('123456789012')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  assert.deepEqual(results.at(-1), EXISTING)
  ctl.schedule('12345678901')
  assert.equal(results.at(-1), null)
})

test('lookup: typing on resets the debounce, only the final number is asked', async () => {
  const { clock, calls, ctl } = setup()
  ctl.schedule('123456789012')
  await clock.advance(300)
  ctl.schedule('123456789013')
  await clock.advance(300)
  assert.deepEqual(calls, [])
  await clock.advance(100)
  await settle()
  assert.deepEqual(calls, ['123456789013'])
})

test('lookup: the same number (even with other spaces or hyphens) is not asked twice', async () => {
  const { clock, calls, results, ctl } = setup({ '123456789012': { existing: EXISTING } })
  ctl.schedule('123456789012')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  const before = results.length
  ctl.schedule('1234-5678-9012')
  await clock.advance(5000)
  await settle()
  assert.deepEqual(calls, ['123456789012'])
  assert.equal(results.length, before)
  assert.deepEqual(results.at(-1), EXISTING)
})

test('lookup: a stale response for an older number is ignored', async () => {
  let resolveOld
  const { clock, results, ctl } = setup({
    '111111111111': () => new Promise((resolve) => { resolveOld = resolve }),
    '222222222222': { existing: null },
  })
  ctl.schedule('111111111111')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  ctl.schedule('222222222222')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  resolveOld({ existing: EXISTING })
  await settle()
  assert.equal(results.at(-1), null)
  assert.ok(!results.some((value) => value === EXISTING))
})

test('lookup: cancel() drops the pending timer and a response that arrives later', async () => {
  let resolveLate
  const { clock, calls, results, ctl } = setup({ '111111111111': () => new Promise((resolve) => { resolveLate = resolve }) })
  ctl.schedule('111111111111')
  ctl.cancel()
  assert.equal(clock.pending(), 0)
  await clock.advance(5000)
  assert.deepEqual(calls, [])

  ctl.schedule('111111111111')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  assert.deepEqual(calls, ['111111111111'])
  ctl.cancel()
  const before = results.length
  resolveLate({ existing: EXISTING })
  await settle()
  assert.equal(results.length, before)
})

test('lookup: after cancel() the same number can be asked again (dialog reopened, StrictMode remount)', async () => {
  const { clock, calls, ctl } = setup()
  ctl.schedule('123456789012')
  ctl.cancel()
  ctl.schedule('123456789012')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  assert.deepEqual(calls, ['123456789012'])
})

test('lookup: errors are silent - no existing account, no throw', async () => {
  const { clock, results, ctl } = setup({
    '111111111111': () => { throw Object.assign(new Error('서버 오류'), { status: 500 }) },
    '222222222222': () => Promise.reject(Object.assign(new Error('끊김'), { status: 0 })),
  })
  ctl.schedule('111111111111')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  assert.equal(results.at(-1), null)
  ctl.schedule('222222222222')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  assert.equal(results.at(-1), null)
  assert.ok(results.every((value) => value === null))
})

test('lookup: a malformed response (no existing, null) is no account', async () => {
  const { clock, results, ctl } = setup({ '111111111111': () => null })
  ctl.schedule('111111111111')
  await clock.advance(LOOKUP_DEBOUNCE_MS)
  await settle()
  assert.equal(results.at(-1), null)
})
