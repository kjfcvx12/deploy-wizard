import { act, renderHook } from '@testing-library/react-native'
import { useLogout } from '../auth/useLogout'

// 목록 화면의 로그아웃 훅 - 붙들기(holdRoute)를 넘겨 주는 순서를 본다. 실제 라우터는 이동을 부른 그 자리에서 옛 화면을 지우므로, 이동 목은 훅을 바로 사라지게 한다
const mockReplace = jest.fn()
const mockCanDismiss = jest.fn()
const mockDismissAll = jest.fn()
jest.mock('expo-router', () => ({
  useRouter: () => ({ replace: mockReplace, canDismiss: mockCanDismiss, dismissAll: mockDismissAll }),
}))
jest.mock('../confirm', () => ({ confirmAction: ({ onConfirm }) => onConfirm() }))
const mockAuth = {}
jest.mock('../auth/AuthProvider', () => ({ useAuth: () => mockAuth }))

const USER = { u_id: 1, name: '김마법', email: 'me@example.com' }
// 붙들기 기록 - holdRoute(경로 이름) 마다 해제 함수를 하나씩 만든다
let holds
let unmountHook

beforeEach(() => {
  holds = []
  mockReplace.mockReset()
  mockCanDismiss.mockReset().mockReturnValue(false)
  mockDismissAll.mockReset()
  Object.assign(mockAuth, {
    config: { auth_required: true },
    status: 'signed_in',
    user: USER,
    signOut: jest.fn(async () => ({ serverLoggedOut: true })),
    holdRoute: jest.fn((segment) => {
      const release = jest.fn()
      holds.push({ segment, release })
      return release
    }),
    // 시간 붙들기 - 해제 함수만 기록한다 (시간 제한은 AuthProvider 가 맡는다)
    holdRouteFor: jest.fn((segment, ms) => {
      const release = jest.fn()
      holds.push({ segment, release, ms })
      return release
    }),
  })
})

const hold = (segment) => holds.find((h) => h.segment === segment)

async function start() {
  const view = await renderHook(() => useLogout())
  unmountHook = view.unmount
  return view
}

describe('useLogout', () => {
  test('로그인했으면 사용자를 돌려주고, 아니면 null', async () => {
    const view = await start()
    expect(view.result.current.user).toEqual(USER)
    expect(view.result.current.busy).toBe(false)
    mockAuth.status = 'signed_out'
    mockAuth.user = null
    await view.rerender({})
    expect(view.result.current.user).toBeNull()
  })

  test('/me 로 가는 이동이 던지면 붙들기를 모두 풀고 진행 표시를 거둔다', async () => {
    mockAuth.signOut = jest.fn(async () => ({ serverLoggedOut: false }))
    mockReplace.mockImplementationOnce(() => { throw new Error('아직 이동할 수 없음') })
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    expect(hold('me').release).toHaveBeenCalledTimes(1)
    expect(hold('index').release).toHaveBeenCalledTimes(1)
    expect(view.result.current.busy).toBe(false)
    // 다시 누를 수 있다
    mockReplace.mockReset()
    await act(async () => { view.result.current.askLogout() })
    expect(mockAuth.signOut).toHaveBeenCalledTimes(2)
  })

  test('로그인이 필요한 서버: 성공하면 /login 으로 한 번, 붙들기는 이 화면이 사라질 때 풀린다', async () => {
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    expect(mockAuth.signOut).toHaveBeenCalledWith({ navigate: false })
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(mockReplace).toHaveBeenCalledWith('/login')
    expect(hold('index').release).not.toHaveBeenCalled()
    await act(async () => { unmountHook() })
    expect(hold('index').release).toHaveBeenCalledTimes(1)
  })

  test('끔 모드: 성공하면 / 로 한 번 보내고 이 화면이 남으므로 붙들기와 진행 표시를 바로 푼다', async () => {
    mockAuth.config = { auth_required: false }
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    expect(mockReplace).toHaveBeenCalledWith('/')
    expect(hold('index').release).toHaveBeenCalledTimes(1)
    expect(view.result.current.busy).toBe(false)
  })

  test('로그아웃 중에 화면이 사라지면 이동하지 않는다', async () => {
    let finish
    mockAuth.signOut = jest.fn(() => new Promise((resolve) => { finish = resolve }))
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    await act(async () => { unmountHook() })
    await act(async () => { finish({ serverLoggedOut: true }) })
    expect(mockReplace).not.toHaveBeenCalled()
    expect(hold('index').release).toHaveBeenCalledTimes(1)
  })

  test('로그아웃하는 동안은 세션이 지워져도 마지막 사용자를 돌려주고 두 번째 누름은 무시한다', async () => {
    let finish
    mockAuth.signOut = jest.fn(() => new Promise((resolve) => { finish = resolve }))
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    mockAuth.status = 'signed_out'
    mockAuth.user = null
    await view.rerender({})
    expect(view.result.current.busy).toBe(true)
    expect(view.result.current.user).toEqual(USER)
    await act(async () => { view.result.current.askLogout() })
    expect(mockAuth.signOut).toHaveBeenCalledTimes(1)
    await act(async () => { finish({ serverLoggedOut: true }) })
  })

  test('서버 로그아웃 실패: /me 를 이동 전에 시간을 정해 붙들고, 이 화면이 사라져도 /me 의 붙들기는 풀지 않는다 (목록 것만 풀린다)', async () => {
    mockAuth.signOut = jest.fn(async () => ({ serverLoggedOut: false }))
    let atReplace
    mockReplace.mockImplementation(() => { atReplace = holds.map((h) => [h.segment, h.release.mock.calls.length]) })
    const view = await start()
    await act(async () => { view.result.current.askLogout() })
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(mockReplace).toHaveBeenCalledWith({ pathname: '/me', params: { logout: 'failed' } })
    expect(atReplace).toEqual([['index', 0], ['me', 0]])
    expect(hold('me').ms).toBeGreaterThan(0)
    await act(async () => { unmountHook() })
    expect(hold('index').release).toHaveBeenCalledTimes(1)
    // /me 의 화면 조각이 아직 안 왔을 수 있다 - 시간이 지나 저절로 풀릴 때까지 둔다
    expect(hold('me').release).not.toHaveBeenCalled()
  })
})
