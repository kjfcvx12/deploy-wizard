import {
  accountNumberHint, CONNECT_POLL_INTERVAL_MS, CONNECT_POLL_TIMEOUT_MS, CONNECT_TIMEOUT_TEXT, CONNECT_WAITING_TEXT,
  decideConnectPoll, hasQuickCreate, isValidAccountNumber, normalizeAccountNumber, startConnectPolling,
} from '../accounts/quickConnect'

describe('계정 번호 정규화·검증', () => {
  test.each([
    ['123456789012', '123456789012'],
    ['1234-5678-9012', '123456789012'],
    [' 1234 5678 9012 ', '123456789012'],
    ['1234 5678-9012\n', '123456789012'],
    [undefined, ''],
    [null, ''],
    [123456789012, '123456789012'],
  ])('normalizeAccountNumber(%j) = %j', (raw, out) => {
    expect(normalizeAccountNumber(raw)).toBe(out)
  })

  test.each([
    ['123456789012', true],
    ['1234-5678-9012', true],
    ['12345678901', false],
    ['1234567890123', false],
    ['12345678901a', false],
    ['arn:aws:iam::123456789012:role/x', false],
    ['', false],
  ])('isValidAccountNumber(%j) = %s', (raw, ok) => {
    expect(isValidAccountNumber(raw)).toBe(ok)
  })

  test('안내 글: 비었거나 올바르면 없고, 모자라면 자릿수, 숫자가 아니면 숫자 안내', () => {
    expect(accountNumberHint('')).toBe('')
    expect(accountNumberHint('1234-5678-9012')).toBe('')
    expect(accountNumberHint('1234-5678')).toBe('숫자 12자리여야 합니다 (지금 8자리)')
    expect(accountNumberHint('1234abcd5678')).toBe('계정 번호는 숫자 12자리입니다 (공백·하이픈은 알아서 뺍니다)')
  })
})

describe('hasQuickCreate', () => {
  test('https 주소가 있을 때만 참', () => {
    expect(hasQuickCreate({ quick_create_url: 'https://ap-northeast-2.console.aws.amazon.com/x' })).toBe(true)
    expect(hasQuickCreate({ quick_create_url: null })).toBe(false)
    expect(hasQuickCreate({})).toBe(false)
    expect(hasQuickCreate(undefined)).toBe(false)
    expect(hasQuickCreate({ quick_create_url: 'http://evil.example/x' })).toBe(false)
    expect(hasQuickCreate({ quick_create_url: 'javascript:alert(1)' })).toBe(false)
  })
})

describe('decideConnectPoll', () => {
  test('verified 면 끝, pending 이면 계속', () => {
    expect(decideConnectPoll({ account: { status: 'verified' } })).toEqual({ action: 'done', message: '' })
    expect(decideConnectPoll({ account: { status: 'pending' } })).toEqual({ action: 'continue', message: CONNECT_WAITING_TEXT })
  })

  test('verified 는 제한 시간이 지나도 성공이다', () => {
    expect(decideConnectPoll({ account: { status: 'verified' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS + 1 }).action).toBe('done')
  })

  test('4xx 는 멈추고 서버 메시지를 보인다', () => {
    const error = Object.assign(new Error('계정 번호가 다릅니다'), { status: 400 })
    expect(decideConnectPoll({ error })).toEqual({ action: 'stop', message: '계정 번호가 다릅니다' })
    expect(decideConnectPoll({ error: Object.assign(new Error('없음'), { status: 404 }) }).action).toBe('stop')
  })

  test('503 과 연결 끊김(status 0)은 메시지를 보이고 계속한다', () => {
    const e503 = Object.assign(new Error('AWS 가 잠시 응답하지 않습니다'), { status: 503 })
    expect(decideConnectPoll({ error: e503 })).toEqual({ action: 'continue', message: 'AWS 가 잠시 응답하지 않습니다 — 5초 뒤 다시 확인합니다' })
    expect(decideConnectPoll({ error: Object.assign(new Error('연결 실패'), { status: 0 }) }).action).toBe('continue')
  })

  test('5분이 지나면 계속해야 할 때만 시간 초과', () => {
    expect(decideConnectPoll({ account: { status: 'pending' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS })).toEqual({ action: 'timeout', message: CONNECT_TIMEOUT_TEXT })
    expect(decideConnectPoll({ account: { status: 'pending' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS - 1 }).action).toBe('continue')
    const e503 = Object.assign(new Error('x'), { status: 503 })
    expect(decideConnectPoll({ error: e503, elapsedMs: CONNECT_POLL_TIMEOUT_MS }).action).toBe('timeout')
    // 고쳐야 할 오류는 시간과 상관없이 오류 그대로
    expect(decideConnectPoll({ error: Object.assign(new Error('x'), { status: 400 }), elapsedMs: CONNECT_POLL_TIMEOUT_MS }).action).toBe('stop')
  })

  test('200 으로 온 invalid 행은 예전 행일 뿐이라 계속 기다린다 (확정 실패는 400)', () => {
    expect(decideConnectPoll({ account: { status: 'invalid', last_error: '역할 거절' } })).toEqual({ action: 'continue', message: CONNECT_WAITING_TEXT })
    expect(decideConnectPoll({ account: { status: 'invalid' }, elapsedMs: CONNECT_POLL_TIMEOUT_MS }).action).toBe('timeout')
  })

  test('시간 초과 안내에 이미 있던 스택의 업데이트 길이 들어 있다', () => {
    expect(CONNECT_TIMEOUT_TEXT).toMatch(/직접 하기.*ExternalId/)
  })

  test('상수: 5초, 5분', () => {
    expect(CONNECT_POLL_INTERVAL_MS).toBe(5000)
    expect(CONNECT_POLL_TIMEOUT_MS).toBe(300000)
  })
})

describe('startConnectPolling (가짜 시계)', () => {
  beforeEach(() => jest.useFakeTimers())
  afterEach(() => jest.useRealTimers())

  // 응답 순서를 정해 두고 connect 를 부른 횟수를 센다
  const setup = (results) => {
    const connect = jest.fn(async () => {
      const next = results.shift()
      if (next instanceof Error) throw next
      return next
    })
    const steps = []
    const stop = startConnectPolling({ connect, onStep: (step, account) => steps.push([step.action, account && account.status]) })
    return { connect, steps, stop }
  }

  test('바로 한 번 부르고 pending 이면 5초마다 다시 불러 verified 에서 멈춘다', async () => {
    const { connect, steps } = setup([{ status: 'pending' }, { status: 'pending' }, { status: 'verified' }])
    await jest.advanceTimersByTimeAsync(0)
    expect(connect).toHaveBeenCalledTimes(1)
    await jest.advanceTimersByTimeAsync(4999)
    expect(connect).toHaveBeenCalledTimes(1)
    await jest.advanceTimersByTimeAsync(1)
    expect(connect).toHaveBeenCalledTimes(2)
    await jest.advanceTimersByTimeAsync(5000)
    expect(connect).toHaveBeenCalledTimes(3)
    expect(steps).toEqual([['continue', 'pending'], ['continue', 'pending'], ['done', 'verified']])
    await jest.advanceTimersByTimeAsync(60000)
    expect(connect).toHaveBeenCalledTimes(3)
    expect(jest.getTimerCount()).toBe(0)
  })

  test('400 이면 한 번으로 멈춘다', async () => {
    const { connect, steps } = setup([Object.assign(new Error('틀렸습니다'), { status: 400 })])
    await jest.advanceTimersByTimeAsync(60000)
    expect(connect).toHaveBeenCalledTimes(1)
    expect(steps).toEqual([['stop', null]])
  })

  test('503 이면 다음 틱에 다시 불러 본다', async () => {
    const { connect, steps } = setup([Object.assign(new Error('잠시'), { status: 503 }), { status: 'verified' }])
    await jest.advanceTimersByTimeAsync(5000)
    expect(connect).toHaveBeenCalledTimes(2)
    expect(steps).toEqual([['continue', null], ['done', 'verified']])
  })

  test('5분 동안 pending 이면 시간 초과로 멈춘다', async () => {
    const connect = jest.fn(async () => ({ status: 'pending' }))
    const steps = []
    startConnectPolling({ connect, onStep: (step) => steps.push(step.action) })
    await jest.advanceTimersByTimeAsync(CONNECT_POLL_TIMEOUT_MS + 10000)
    expect(steps[steps.length - 1]).toBe('timeout')
    const calls = connect.mock.calls.length
    expect(calls).toBe(CONNECT_POLL_TIMEOUT_MS / CONNECT_POLL_INTERVAL_MS + 1)
    await jest.advanceTimersByTimeAsync(60000)
    expect(connect).toHaveBeenCalledTimes(calls)
  })

  test('멈추면 예약된 타이머가 지워지고 더 부르지 않는다', async () => {
    const { connect, stop } = setup([{ status: 'pending' }, { status: 'pending' }])
    await jest.advanceTimersByTimeAsync(0)
    expect(jest.getTimerCount()).toBe(1)
    stop()
    expect(jest.getTimerCount()).toBe(0)
    await jest.advanceTimersByTimeAsync(60000)
    expect(connect).toHaveBeenCalledTimes(1)
  })

  test('멈춘 뒤에 도착한 응답은 알리지 않는다', async () => {
    let resolve
    const connect = jest.fn(() => new Promise((r) => { resolve = r }))
    const onStep = jest.fn()
    const stop = startConnectPolling({ connect, onStep })
    stop()
    resolve({ status: 'verified' })
    await jest.advanceTimersByTimeAsync(10000)
    expect(onStep).not.toHaveBeenCalled()
    expect(jest.getTimerCount()).toBe(0)
  })
})
