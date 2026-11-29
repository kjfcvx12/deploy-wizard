import { createAccountLookup, existingAccountNotice, LOOKUP_DEBOUNCE_MS } from '../accounts/quickConnect'

const EXISTING = { a_id: 4, label: '운영 계정', status: 'verified' }

beforeEach(() => jest.useFakeTimers())
afterEach(() => jest.useRealTimers())

const tick = (ms) => jest.advanceTimersByTimeAsync(ms)

// 조회기 한 벌 - lookup 은 jest.fn, onResult 는 결과를 모은다
function setup(lookup) {
  const results = []
  const ctl = createAccountLookup({ lookup, onResult: (value) => results.push(value) })
  return { ctl, results }
}

describe('existingAccountNotice', () => {
  test('이름과 상태, ExternalId 가 바뀌어 기존 연결이 끊어진다는 설명, 닫고 [선택]하라는 안내가 있다', () => {
    const text = existingAccountNotice(EXISTING)
    expect(text).toMatch(/^이 AWS 계정은 이미 '운영 계정' 으로 연결되어 있습니다 \(연결됨\)\./)
    expect(text).toContain('새로 만들면 AWS 의 역할이 새 ExternalId 로 바뀌어 기존 연결이 끊어집니다.')
    expect(text).toContain('기존 연결을 쓰려면 이 창을 닫고 계정 화면에서 [선택]하세요.')
    expect(text.endsWith('그래도 새로 연결하려면 계속하세요.')).toBe(true)
    expect(existingAccountNotice({ ...EXISTING, status: 'invalid' })).toContain('(확인 실패)')
    expect(existingAccountNotice({ ...EXISTING, status: 'weird' })).not.toContain('(')
  })

  test('찾은 계정이 지금 연결 중인 바로 그 계정이면 안내하지 않는다', () => {
    expect(existingAccountNotice(EXISTING, 4)).toBe('')
    expect(existingAccountNotice(EXISTING, 5)).toContain("'운영 계정' 으로 연결")
    expect(existingAccountNotice(EXISTING, undefined)).toContain("'운영 계정' 으로 연결")
    expect(existingAccountNotice(EXISTING, null)).toContain("'운영 계정' 으로 연결")
  })

  test('없거나 모양이 틀리면 빈 글', () => {
    for (const bad of [null, undefined, {}, { label: 5 }, 'x']) expect(existingAccountNotice(bad)).toBe('')
  })
})

describe('createAccountLookup', () => {
  test('400ms 가만히 있으면 하이픈을 뺀 번호로 한 번 묻고 결과를 알린다', async () => {
    const lookup = jest.fn().mockResolvedValue({ existing: EXISTING })
    const { ctl, results } = setup(lookup)
    expect(LOOKUP_DEBOUNCE_MS).toBe(400)
    ctl.schedule('1234-5678-9012')
    await tick(399)
    expect(lookup).not.toHaveBeenCalled()
    await tick(1)
    expect(lookup).toHaveBeenCalledTimes(1)
    expect(lookup).toHaveBeenCalledWith('123456789012')
    expect(results.at(-1)).toEqual(EXISTING)
  })

  test('12자리가 아니면 묻지 않고, 떠 있던 안내는 바로 지운다', async () => {
    const lookup = jest.fn().mockResolvedValue({ existing: EXISTING })
    const { ctl, results } = setup(lookup)
    for (const raw of ['12345678901', '', '1234abcd5678']) ctl.schedule(raw)
    await tick(5000)
    expect(lookup).not.toHaveBeenCalled()
    ctl.schedule('123456789012')
    await tick(LOOKUP_DEBOUNCE_MS)
    expect(results.at(-1)).toEqual(EXISTING)
    ctl.schedule('12345678901')
    expect(results.at(-1)).toBeNull()
  })

  test('계속 입력하면 마지막 번호만 묻는다', async () => {
    const lookup = jest.fn().mockResolvedValue({ existing: null })
    const { ctl } = setup(lookup)
    ctl.schedule('123456789012')
    await tick(300)
    ctl.schedule('123456789013')
    await tick(300)
    expect(lookup).not.toHaveBeenCalled()
    await tick(100)
    expect(lookup).toHaveBeenCalledTimes(1)
    expect(lookup).toHaveBeenCalledWith('123456789013')
  })

  test('같은 번호(공백·하이픈만 다름)는 다시 묻지 않고 안내를 그대로 둔다', async () => {
    const lookup = jest.fn().mockResolvedValue({ existing: EXISTING })
    const { ctl, results } = setup(lookup)
    ctl.schedule('123456789012')
    await tick(LOOKUP_DEBOUNCE_MS)
    const before = results.length
    ctl.schedule('1234-5678-9012')
    await tick(5000)
    expect(lookup).toHaveBeenCalledTimes(1)
    expect(results).toHaveLength(before)
  })

  test('늦게 온 이전 번호의 응답은 버린다', async () => {
    let resolveOld
    const lookup = jest.fn()
      .mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve }))
      .mockResolvedValueOnce({ existing: null })
    const { ctl, results } = setup(lookup)
    ctl.schedule('111111111111')
    await tick(LOOKUP_DEBOUNCE_MS)
    ctl.schedule('222222222222')
    await tick(LOOKUP_DEBOUNCE_MS)
    resolveOld({ existing: EXISTING })
    await tick(0)
    expect(results.at(-1)).toBeNull()
    expect(results).not.toContainEqual(EXISTING)
  })

  test('cancel 하면 예약도 진행 중인 응답도 버리고, 같은 번호를 다시 물을 수 있다', async () => {
    let resolveLate
    const lookup = jest.fn()
      .mockReturnValueOnce(new Promise((resolve) => { resolveLate = resolve }))
      .mockResolvedValue({ existing: null })
    const { ctl, results } = setup(lookup)
    ctl.schedule('111111111111')
    ctl.cancel()
    await tick(5000)
    expect(lookup).not.toHaveBeenCalled()

    ctl.schedule('111111111111')
    await tick(LOOKUP_DEBOUNCE_MS)
    expect(lookup).toHaveBeenCalledTimes(1)
    ctl.cancel()
    const before = results.length
    resolveLate({ existing: EXISTING })
    await tick(0)
    expect(results).toHaveLength(before)

    ctl.schedule('111111111111')
    await tick(LOOKUP_DEBOUNCE_MS)
    expect(lookup).toHaveBeenCalledTimes(2)
  })

  test('조회 오류는 조용히 안내 없음이다', async () => {
    const lookup = jest.fn()
      .mockImplementationOnce(() => { throw Object.assign(new Error('서버 오류'), { status: 500 }) })
      .mockRejectedValueOnce(Object.assign(new Error('끊김'), { status: 0 }))
      .mockResolvedValueOnce(null)
    const { ctl, results } = setup(lookup)
    for (const raw of ['111111111111', '222222222222', '333333333333']) {
      ctl.schedule(raw)
      await tick(LOOKUP_DEBOUNCE_MS)
      expect(results.at(-1)).toBeNull()
    }
    expect(lookup).toHaveBeenCalledTimes(3)
    expect(results.every((value) => value === null)).toBe(true)
  })
})
