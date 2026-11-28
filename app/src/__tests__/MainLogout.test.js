import { Alert, Platform, StyleSheet } from 'react-native'
import AsyncStorage from '@react-native-async-storage/async-storage'
import * as SecureStore from 'expo-secure-store'
import * as Notifications from 'expo-notifications'
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react-native'
import { authApi, deployApi, deviceApi, notificationApi } from '../api'
import { googleSignOut } from '../auth/google'
import { getSessionStatus, resetSessionForTest, setSession } from '../auth/session'
import { installRefresher } from '../auth/AuthProvider'
import RootLayout from '../../app/_layout'

// 목록 화면(경로 비어 있음)에서 로그아웃하는 흐름 - 이동하면 경로·주소 인자가 실제로 바뀌는 간단한 라우터 목
let mockSegments = []
let mockParams = {}
// 웹 번들은 화면 조각을 이동한 뒤에 받아 온다 - false 면 /me 화면이 아직 없다
let mockMeReady = true
const mockListeners = new Set()
const mockNotify = () => mockListeners.forEach((fn) => fn())
const mockGo = (target) => {
  const path = typeof target === 'string' ? target : target.pathname
  mockSegments = path === '/' ? [] : path.split('/').filter(Boolean)
  mockParams = typeof target === 'string' ? {} : (target.params ?? {})
  mockNotify()
}
const mockReplace = jest.fn()
const mockPush = jest.fn()
const mockSetParams = jest.fn()
const mockCanDismiss = jest.fn()
const mockDismissAll = jest.fn()
jest.mock('expo-router', () => {
  const React = require('react')
  const { View } = require('react-native')
  const Stack = () => {
    const first = mockSegments[0]
    if (!first) return React.createElement(require('../../app/index').default)
    if (first === 'me') return mockMeReady ? React.createElement(require('../../app/me').default) : null
    return <View testID={`elsewhere-${first}`} />
  }
  Stack.Screen = () => null
  const subscribe = (fn) => { mockListeners.add(fn); return () => mockListeners.delete(fn) }
  return {
    DarkTheme: { colors: {} },
    DefaultTheme: { colors: {} },
    ThemeProvider: ({ children }) => children,
    Stack,
    useRouter: () => ({ push: mockPush, replace: mockReplace, setParams: mockSetParams, canDismiss: mockCanDismiss, dismissAll: mockDismissAll }),
    useFocusEffect: (effect) => { React.useEffect(() => effect(), [effect]) },
    useLocalSearchParams: () => React.useSyncExternalStore(subscribe, () => mockParams),
    useSegments: () => React.useSyncExternalStore(subscribe, () => mockSegments),
  }
})
jest.mock('expo-status-bar', () => ({ StatusBar: () => null }))
jest.mock('../api', () => ({
  ...jest.requireActual('../api'),
  authApi: { getConfig: jest.fn(), loginGoogle: jest.fn(), refresh: jest.fn(), logout: jest.fn(), getMe: jest.fn(), deleteMe: jest.fn() },
  deviceApi: { register: jest.fn(), remove: jest.fn() },
  deployApi: { getAll: jest.fn() },
  notificationApi: { getUnreadCount: jest.fn() },
}))
jest.mock('../auth/google', () => ({
  ...jest.requireActual('../auth/googleError'),
  googleSignIn: jest.fn(),
  googleSignOut: jest.fn(),
}))

const ON = { auth_required: true, login_available: true, platforms: ['web', 'android'], google_client_id_web: 'web-client-id', pat_default_days: 30, pat_max_days: 90 }
const OFF = { ...ON, auth_required: false }
const USER = { u_id: 1, email: 'me@example.com', name: '김마법', picture_url: 'https://lh3.example.com/photo.png' }
const TOKEN = { access_token: 'acc_SECRET_1', refresh_token: 'dwr_SECRET_1', token_type: 'bearer', expires_in: 900, user: USER }
const LOGOUT_TEXT = '로그아웃할까요? 이 기기의 푸시 알림 등록도 해제됩니다.'
const LOGOUT_FAILED = '서버에서 로그아웃하지 못했습니다. 연결되면 다시 로그아웃해 주세요.'
const FAILED_TARGET = { pathname: '/me', params: { logout: 'failed' } }
const httpError = (status, message) => Object.assign(new Error(message), { status })
const deferred = () => {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

// 호출 순서를 적는다 (목의 호출 순서 기록)
let order
// Google 로그아웃을 부른 순간의 저장소 상태
let atGoogle
let consoleSpies
beforeEach(async () => {
  resetSessionForTest()
  installRefresher()
  SecureStore.__reset()
  await AsyncStorage.clear()
  jest.replaceProperty(Platform, 'OS', 'android')
  mockSegments = []
  mockParams = {}
  mockMeReady = true
  mockReplace.mockReset().mockImplementation(mockGo)
  mockPush.mockReset()
  mockSetParams.mockReset().mockImplementation(() => { mockParams = {}; mockNotify() })
  mockCanDismiss.mockReset().mockReturnValue(false)
  mockDismissAll.mockReset()
  order = []
  authApi.getConfig.mockReset().mockResolvedValue(ON)
  authApi.refresh.mockReset().mockRejectedValue(httpError(401, '다시 로그인해 주세요'))
  authApi.logout.mockReset().mockImplementation(async () => { order.push('logout'); return { message: 'ok' } })
  deviceApi.remove.mockReset().mockImplementation(async () => { order.push('unregister'); return null })
  deployApi.getAll.mockReset().mockResolvedValue([])
  notificationApi.getUnreadCount.mockReset().mockResolvedValue({ count: 0 })
  atGoogle = null
  googleSignOut.mockReset().mockImplementation(async () => {
    order.push('google')
    atGoogle = {
      secure: SecureStore.__items().has('dw-refresh'),
      picked: await AsyncStorage.getItem('dw-picked-block'),
      device: await AsyncStorage.getItem('dw-push-device'),
    }
    // 세션은 이미 지워졌다 - 화면이 이 사이에 다시 그려질 틈을 준다 (실제 Google 로그아웃은 오래 걸린다. 붙들기가 없으면 여기서 로그인 화면으로 튕긴다)
    await new Promise((resolve) => setTimeout(resolve, 30))
  })
  SecureStore.deleteItemAsync.mockImplementation(async (key) => { order.push('secure-clear'); SecureStore.__items().delete(key) })
  Notifications.addNotificationResponseReceivedListener.mockReset().mockImplementation(() => ({ remove: jest.fn() }))
  Notifications.getLastNotificationResponse.mockReset().mockReturnValue(null)
  consoleSpies = ['log', 'info', 'warn', 'error', 'debug'].map((k) => jest.spyOn(console, k))
})

afterEach(() => {
  const noisy = consoleSpies.flatMap((spy) => spy.mock.calls)
  jest.restoreAllMocks()
  expect(noisy).toEqual([])
})

// 로그인한 상태로 시작한다 - 보안 저장소에 리프레시, 기기 번호·고른 블록을 저장해 둔다
async function signedInStart(config = ON, user = USER) {
  authApi.getConfig.mockResolvedValue(config)
  await setSession({ ...TOKEN, user })
  await AsyncStorage.setItem('dw-push-device', '5')
  await AsyncStorage.setItem('dw-picked-block', '3')
  await AsyncStorage.setItem('dw-push-card-dismissed', '1')
  await render(<RootLayout />)
}

// 확인 창의 버튼을 누른다
const alertButtons = () => Alert.alert.mock.calls[0][2]
const pressAlert = async (text) => act(async () => { alertButtons().find((b) => b.text === text).onPress?.() })
// 목록 화면의 [로그아웃] 을 누르고 확인 창에서 [로그아웃]
async function logoutConfirmed() {
  await fireEvent.press(await screen.findByRole('button', { name: '로그아웃' }))
  await pressAlert('로그아웃')
}

describe('목록 화면 - 이름과 로그아웃', () => {
  test('로그인했으면 이름과 [로그아웃] 이 보이고, 이름을 누르면 /me 로 간다', async () => {
    await signedInStart()
    const name = await screen.findByRole('button', { name: '김마법' })
    expect(screen.getByRole('button', { name: '로그아웃' })).toBeTruthy()
    expect(StyleSheet.flatten(name.props.style).minHeight).toBeGreaterThanOrEqual(44)
    await fireEvent.press(name)
    expect(mockPush).toHaveBeenCalledWith('/me')
  })

  test('로그아웃: 확인 창은 취소가 먼저이고 취소하면 아무것도 하지 않는다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await signedInStart()
    await fireEvent.press(await screen.findByRole('button', { name: '로그아웃' }))
    const [title, message, buttons] = Alert.alert.mock.calls[0]
    expect(`${title} ${message}`).toContain(LOGOUT_TEXT)
    expect(buttons[0].text).toBe('취소')
    expect(buttons[0].style).toBe('cancel')
    await pressAlert('취소')
    expect(deviceApi.remove).not.toHaveBeenCalled()
    expect(authApi.logout).not.toHaveBeenCalled()
    expect(getSessionStatus()).toBe('signed_in')
    expect(mockReplace).not.toHaveBeenCalled()
  })

  test('확인 뒤 순서: 기기 해제 → 서버 로그아웃 → 보안 저장소 비움 → 저장값 지움 → Google, 그리고 로그인 화면으로 한 번 (튕겨 가지 않는다)', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(order).toContain('google'))
    expect(order).toEqual(['unregister', 'logout', 'secure-clear', 'google'])
    // Google 을 부를 때는 보안 저장소의 리프레시·고른 블록·기기 번호가 이미 없다
    expect(atGoogle).toEqual({ secure: false, picked: null, device: null })
    expect(getSessionStatus()).toBe('signed_out')
    // 기기 단위인 알림 안내 카드 닫음은 남는다
    expect(await AsyncStorage.getItem('dw-push-card-dismissed')).toBe('1')
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/login'))
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(await screen.findByTestId('elsewhere-login')).toBeTruthy()
  })

  test('기기 해제가 연결 실패로 끝나면 기기 번호를 남긴다 (다음 로그인이 이 기기를 새 사용자로 옮기게)', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    deviceApi.remove.mockImplementation(async () => { order.push('unregister'); throw httpError(0, '서버에 연결할 수 없습니다') })
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(order).toContain('google'))
    expect(atGoogle.device).toBe('5')
    expect(getSessionStatus()).toBe('signed_out')
    expect(atGoogle.picked).toBeNull()
  })

  test('서버 로그아웃이 실패해도 나머지는 하고, 내 정보의 실패 안내로 간다 (로그인 화면으로 튕기지 않는다)', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    authApi.logout.mockImplementation(async () => { order.push('logout'); throw httpError(503, '일시적으로 사용할 수 없습니다') })
    await signedInStart()
    await logoutConfirmed()
    expect(await screen.findByText(LOGOUT_FAILED)).toBeTruthy()
    expect(screen.getByText('이 기기에서 로그아웃했습니다')).toBeTruthy()
    expect(order).toEqual(['unregister', 'logout', 'secure-clear', 'google'])
    expect(getSessionStatus()).toBe('signed_out')
    // 이동은 /me 로 한 번뿐 - 안내가 보이는 동안 로그인 화면으로 가지 않는다
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(mockReplace).toHaveBeenCalledWith(FAILED_TARGET)
    await waitFor(() => expect(mockSetParams).toHaveBeenCalledWith({ logout: undefined }))
    expect(screen.getByText(LOGOUT_FAILED)).toBeTruthy()
    expect(mockReplace).toHaveBeenCalledTimes(1)
    await fireEvent.press(screen.getByRole('button', { name: '로그인 화면으로' }))
    expect(mockReplace).toHaveBeenCalledTimes(2)
    expect(mockReplace).toHaveBeenLastCalledWith('/login')
  })

  test('/me 화면 조각이 늦게 와도(웹 번들) 그동안 로그인 화면으로 튕기지 않고, 도착하면 실패 안내를 보인다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    authApi.logout.mockImplementation(async () => { throw httpError(503, '일시적으로 사용할 수 없습니다') })
    mockMeReady = false
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith(FAILED_TARGET))
    // 목록 화면은 사라졌고 /me 는 아직 없다 - 이 틈에도 경로 보호가 /login 으로 보내지 않는다
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 300)) })
    expect(mockReplace).toHaveBeenCalledTimes(1)
    mockMeReady = true
    // 경로 배열을 새로 만들어 알려야 목 Stack 이 다시 그려진다
    await act(async () => { mockSegments = [...mockSegments]; mockNotify() })
    expect(await screen.findByText(LOGOUT_FAILED)).toBeTruthy()
    expect(mockReplace).toHaveBeenCalledTimes(1)
  })

  test('실패 안내를 떠나면 붙들어 둔 것이 풀려 경로 보호가 다시 지킨다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    authApi.logout.mockImplementation(async () => { throw httpError(503, '일시적으로 사용할 수 없습니다') })
    await signedInStart()
    await logoutConfirmed()
    await screen.findByText(LOGOUT_FAILED)
    await fireEvent.press(screen.getByRole('button', { name: '로그인 화면으로' }))
    await screen.findByTestId('elsewhere-login')
    // 로그인 화면을 떠나 내 정보를 열면 (세션 없음) 다시 로그인 화면으로 보낸다
    await act(async () => { mockGo('/me') })
    await waitFor(() => expect(mockReplace).toHaveBeenLastCalledWith('/login'))
  })

  test('로그아웃하는 동안 버튼이 비활성이고 두 번 눌러도 한 번만 한다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    const pending = deferred()
    deviceApi.remove.mockImplementation(() => pending.promise)
    await signedInStart()
    await logoutConfirmed()
    const busy = await screen.findByRole('button', { name: '로그아웃하는 중…' })
    expect(busy.props.accessibilityState).toEqual(expect.objectContaining({ disabled: true }))
    // 이름 줄은 그대로 남아 있다 (세션이 지워져도)
    expect(screen.getByRole('button', { name: '김마법' })).toBeTruthy()
    // 이미 열려 있던 확인 창의 버튼을 한 번 더 눌러도 새 로그아웃은 없다
    await act(async () => { alertButtons().find((b) => b.text === '로그아웃').onPress() })
    await act(async () => { pending.resolve(null) })
    await waitFor(() => expect(order).toContain('google'))
    expect(authApi.logout).toHaveBeenCalledTimes(1)
    expect(deviceApi.remove).toHaveBeenCalledTimes(1)
  })

  test('로그아웃 뒤 화면 이동이 던지면 붙들어 둔 것을 풀어 경로 보호가 로그인 화면으로 보낸다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    // 처음 한 번(로그아웃 뒤 이동)만 던지고, 경로 보호의 이동은 받는다
    mockReplace.mockImplementationOnce(() => { throw new Error('아직 이동할 수 없음') })
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(mockReplace).toHaveBeenCalledTimes(2))
    expect(mockReplace).toHaveBeenNthCalledWith(1, '/login')
    expect(mockReplace).toHaveBeenNthCalledWith(2, '/login')
    expect(getSessionStatus()).toBe('signed_out')
  })

  test('서버 로그아웃 실패 뒤 /me 로 가는 이동이 던져도 경로 보호가 로그인 화면으로 보낸다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    authApi.logout.mockImplementation(async () => { throw httpError(503, '일시적으로 사용할 수 없습니다') })
    mockReplace.mockImplementationOnce(() => { throw new Error('아직 이동할 수 없음') })
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(mockReplace).toHaveBeenCalledTimes(2))
    expect(mockReplace).toHaveBeenNthCalledWith(1, FAILED_TARGET)
    expect(mockReplace).toHaveBeenNthCalledWith(2, '/login')
  })

  test('로그아웃 뒤 이동은 쌓인 화면을 먼저 걷는다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    mockCanDismiss.mockReturnValue(true)
    await signedInStart()
    await logoutConfirmed()
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/login'))
    expect(mockDismissAll).toHaveBeenCalled()
    expect(mockDismissAll.mock.invocationCallOrder[0]).toBeLessThan(mockReplace.mock.invocationCallOrder[0])
  })
})

describe('목록 화면 - 끔 모드', () => {
  test('로그아웃은 처음 화면(/)으로 한 번 보내고, 진행 표시가 풀려 이름 줄 대신 로그인이 보인다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await signedInStart(OFF)
    await logoutConfirmed()
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/'))
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('button', { name: '로그인' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: '로그아웃하는 중…' })).toBeNull()
    expect(screen.queryByRole('button', { name: '김마법' })).toBeNull()
  })

  test('이동이 던지면 진행 표시도 풀려 비활성 버튼에 갇히지 않는다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    mockReplace.mockImplementationOnce(() => { throw new Error('아직 이동할 수 없음') })
    await signedInStart(OFF)
    await logoutConfirmed()
    await waitFor(() => expect(getSessionStatus()).toBe('signed_out'))
    await waitFor(() => expect(screen.queryByRole('button', { name: '로그아웃하는 중…' })).toBeNull())
    expect(screen.getByRole('button', { name: '로그인' })).toBeTruthy()
  })

  test('서버 로그아웃 실패는 /me 의 안내로 알리고, [처음으로] 는 / 로 간다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    authApi.logout.mockImplementation(async () => { throw httpError(503, '일시적으로 사용할 수 없습니다') })
    await signedInStart(OFF)
    await logoutConfirmed()
    expect(await screen.findByText(LOGOUT_FAILED)).toBeTruthy()
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(mockReplace).toHaveBeenCalledWith(FAILED_TARGET)
    await fireEvent.press(screen.getByRole('button', { name: '처음으로' }))
    expect(mockReplace).toHaveBeenLastCalledWith('/')
  })

  test('로그인하지 않았고 로그인을 쓰지 않는 서버이면 이름 줄도 로그아웃도 없다', async () => {
    authApi.getConfig.mockResolvedValue({ ...OFF, login_available: false })
    await render(<RootLayout />)
    expect(await screen.findByRole('button', { name: '계정 연결' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /로그아웃/ })).toBeNull()
    expect(screen.queryByRole('button', { name: '로그인' })).toBeNull()
  })
})
