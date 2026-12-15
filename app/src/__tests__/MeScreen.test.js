import { Platform, StyleSheet } from 'react-native'
import AsyncStorage from '@react-native-async-storage/async-storage'
import * as SecureStore from 'expo-secure-store'
import * as Notifications from 'expo-notifications'
import { render, screen, fireEvent, waitFor } from '@testing-library/react-native'
import { authApi, deviceApi } from '../api'
import { resetSessionForTest, setSession } from '../auth/session'
import { installRefresher } from '../auth/AuthProvider'
import RootLayout from '../../app/_layout'

// 지금 경로의 세그먼트·주소 인자 - Stack 자리에 내 정보 화면을 그린다
let mockSegments = ['me']
let mockParams = {}
const mockReplace = jest.fn()
const mockPush = jest.fn()
const mockSetParams = jest.fn()
const mockCanDismiss = jest.fn()
const mockDismissAll = jest.fn()
const mockSegmentListeners = new Set()
jest.mock('expo-router', () => {
  const { View } = require('react-native')
  const Stack = () => {
    const Me = require('../../app/me').default
    return mockSegments[0] === 'me' ? <Me /> : <View testID="elsewhere" />
  }
  Stack.Screen = () => null
  return {
    DarkTheme: { colors: {} },
    DefaultTheme: { colors: {} },
    ThemeProvider: ({ children }) => children,
    Stack,
    useRouter: () => ({ push: mockPush, replace: mockReplace, setParams: mockSetParams, canDismiss: mockCanDismiss, dismissAll: mockDismissAll }),
    useLocalSearchParams: () => mockParams,
    useSegments: () => require('react').useSyncExternalStore(
      (fn) => { mockSegmentListeners.add(fn); return () => mockSegmentListeners.delete(fn) },
      () => mockSegments,
    ),
  }
})
jest.mock('expo-status-bar', () => ({ StatusBar: () => null }))
jest.mock('../api', () => ({
  ...jest.requireActual('../api'),
  authApi: { getConfig: jest.fn(), loginGoogle: jest.fn(), refresh: jest.fn(), logout: jest.fn(), getMe: jest.fn(), deleteMe: jest.fn() },
  deviceApi: { register: jest.fn(), remove: jest.fn() },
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
const LOGOUT_FAILED = '서버에서 로그아웃하지 못했습니다. 연결되면 다시 로그아웃해 주세요.'
const MCP_NOTE = 'MCP 개인 토큰은 웹의 내 정보에서 만듭니다.'
const httpError = (status, message) => Object.assign(new Error(message), { status })

let consoleSpies
beforeEach(async () => {
  resetSessionForTest()
  installRefresher()
  SecureStore.__reset()
  await AsyncStorage.clear()
  jest.replaceProperty(Platform, 'OS', 'android')
  mockSegments = ['me']
  mockParams = {}
  mockReplace.mockReset()
  mockPush.mockReset()
  mockSetParams.mockReset()
  mockCanDismiss.mockReset().mockReturnValue(false)
  mockDismissAll.mockReset()
  authApi.getConfig.mockReset().mockResolvedValue(ON)
  authApi.refresh.mockReset().mockRejectedValue(httpError(401, '다시 로그인해 주세요'))
  authApi.logout.mockReset().mockResolvedValue({ message: 'ok' })
  deviceApi.remove.mockReset().mockResolvedValue(null)
  Notifications.addNotificationResponseReceivedListener.mockReset().mockImplementation(() => ({ remove: jest.fn() }))
  Notifications.getLastNotificationResponse.mockReset().mockReturnValue(null)
  consoleSpies = ['log', 'info', 'warn', 'error', 'debug'].map((k) => jest.spyOn(console, k))
})

afterEach(() => {
  const noisy = consoleSpies.flatMap((spy) => spy.mock.calls)
  jest.restoreAllMocks()
  expect(noisy).toEqual([])
})

// 로그인한 상태로 시작한다
async function signedInStart(config = ON, user = USER) {
  authApi.getConfig.mockResolvedValue(config)
  await setSession({ ...TOKEN, user })
  await render(<RootLayout />)
}

// 화면 트리에서 조건에 맞는 첫 노드
function findHost(node, test) {
  if (!node || typeof node !== 'object') return null
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = findHost(child, test)
      if (found) return found
    }
    return null
  }
  if (test(node)) return node
  return findHost(node.children, test)
}

describe('내 정보 화면 - 짧은 메뉴', () => {
  test('프로필(https 사진은 장식·이름·이메일)과 메뉴 두 줄, MCP 안내가 있고 로그아웃 버튼은 없다', async () => {
    await signedInStart()
    expect(await screen.findByText('김마법')).toBeTruthy()
    expect(screen.getByText('me@example.com')).toBeTruthy()
    // MCP 안내는 화면에 없고 ? 팝업 안에 있다
    expect(screen.queryByText(MCP_NOTE)).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 개인 토큰 (MCP)' }))
    expect(screen.getByText(MCP_NOTE)).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '도움말 닫기: 개인 토큰 (MCP)' }))
    const json = JSON.stringify(screen.toJSON())
    expect(json).toContain('https://lh3.example.com/photo.png')
    // 사진은 장식 - 접근성 라벨이 없다
    const photo = findHost(screen.toJSON(), (node) => node.props?.source?.uri === 'https://lh3.example.com/photo.png')
    expect(photo).toBeTruthy()
    expect(photo.props.accessibilityLabel).toBeUndefined()
    expect(photo.props.alt).toBeUndefined()
    expect(photo.props.accessible).toBe(false)
    expect(screen.getByRole('button', { name: '알림 설정' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '계정 삭제' })).toBeTruthy()
    // 로그아웃은 목록 화면의 이름 줄로 옮겼다
    expect(screen.queryByRole('button', { name: /로그아웃/ })).toBeNull()
    for (const secret of ['SECRET', 'dwr_']) expect(json).not.toContain(secret)
  })

  test('메뉴 줄은 44pt 이상이고, 우리 화면 안에는 되돌아가기 버튼이 없다', async () => {
    await signedInStart()
    await screen.findByText('김마법')
    for (const name of ['알림 설정', '계정 삭제']) {
      expect(StyleSheet.flatten(screen.getByRole('button', { name }).props.style).minHeight).toBeGreaterThanOrEqual(44)
    }
    expect(screen.queryByText(/돌아가기|← |‹ 내 정보/)).toBeNull()
  })

  test('이름이 없으면 이메일만, https 가 아닌 사진 주소는 그리지 않는다', async () => {
    await signedInStart(ON, { u_id: 1, email: 'me@example.com', name: null, picture_url: 'http://insecure.example.com/p.png' })
    expect(await screen.findByText('me@example.com')).toBeTruthy()
    expect(screen.queryByText('김마법')).toBeNull()
    expect(JSON.stringify(screen.toJSON())).not.toContain('insecure.example.com')
  })

  test('아주 긴 이름·이메일도 줄을 바꿔 다 보인다 (줄 수를 자르지 않는다)', async () => {
    const longName = '가나다라마바사아자차카타파하'.repeat(6)
    const longEmail = `${'a'.repeat(60)}@${'b'.repeat(40)}.example.com`
    await signedInStart(ON, { u_id: 1, email: longEmail, name: longName, picture_url: null })
    const name = await screen.findByText(longName)
    const email = screen.getByText(longEmail)
    for (const node of [name, email]) expect(node.props.numberOfLines).toBeUndefined()
  })

  test('알림 설정 → /notification-settings, 계정 삭제 → /delete-account', async () => {
    await signedInStart()
    await fireEvent.press(await screen.findByRole('button', { name: '알림 설정' }))
    expect(mockPush).toHaveBeenLastCalledWith('/notification-settings')
    await fireEvent.press(screen.getByRole('button', { name: '계정 삭제' }))
    expect(mockPush).toHaveBeenLastCalledWith('/delete-account')
  })

  test('내 갤러리 글·갤러리 통계·로그인 기기 줄이 해당 화면으로 가고 내 데이터 내려받기 줄이 있다', async () => {
    await signedInStart()
    await fireEvent.press(await screen.findByRole('button', { name: '내 갤러리 글' }))
    expect(mockPush).toHaveBeenLastCalledWith('/gallery?scope=mine')
    await fireEvent.press(screen.getByRole('button', { name: '갤러리 통계' }))
    expect(mockPush).toHaveBeenLastCalledWith('/gallery-stats')
    await fireEvent.press(screen.getByRole('button', { name: '로그인 기기' }))
    expect(mockPush).toHaveBeenLastCalledWith('/login-devices')
    expect(screen.getByRole('button', { name: '내 데이터 내려받기' })).toBeTruthy()
  })

  test('로그인한 상태에서 열면 로그아웃 실패 인자가 있어도 메뉴를 보이고 인자는 지운다', async () => {
    mockParams = { logout: 'failed' }
    await signedInStart()
    expect(await screen.findByText('김마법')).toBeTruthy()
    expect(screen.queryByText(LOGOUT_FAILED)).toBeNull()
    await waitFor(() => expect(mockSetParams).toHaveBeenCalledWith({ logout: undefined }))
  })

  test('로그인하지 않은 끔 모드에서 열면 내용을 그리지 않고 처음 화면으로 보낸다', async () => {
    authApi.getConfig.mockResolvedValue(OFF)
    await render(<RootLayout />)
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/'))
    expect(screen.queryByText('알림 설정')).toBeNull()
  })
})

describe('내 정보 화면 - 서버 로그아웃 실패 안내 (목록 화면의 로그아웃이 넘긴다)', () => {
  test('끔 모드: 실패 인자로 열리면 안내를 보이고 인자를 지운다, [처음으로] 는 쌓인 화면을 걷은 뒤 /', async () => {
    mockParams = { logout: 'failed' }
    mockCanDismiss.mockReturnValue(true)
    authApi.getConfig.mockResolvedValue(OFF)
    await render(<RootLayout />)
    expect(await screen.findByText('이 기기 로그아웃 완료')).toBeTruthy()
    expect(screen.getByText(LOGOUT_FAILED)).toBeTruthy()
    await waitFor(() => expect(mockSetParams).toHaveBeenCalledWith({ logout: undefined }))
    // 메뉴·로그아웃 버튼은 없다
    expect(screen.queryByRole('button', { name: '알림 설정' })).toBeNull()
    expect(mockReplace).not.toHaveBeenCalled()
    await fireEvent.press(screen.getByRole('button', { name: '처음으로' }))
    expect(mockReplace).toHaveBeenCalledTimes(1)
    expect(mockReplace).toHaveBeenCalledWith('/')
    expect(mockDismissAll).toHaveBeenCalledTimes(1)
    expect(mockDismissAll.mock.invocationCallOrder[0]).toBeLessThan(mockReplace.mock.invocationCallOrder[0])
  })

  test('인자를 지워도 안내는 남는다 (화면 상태로 옮겨 두었다)', async () => {
    mockParams = { logout: 'failed' }
    authApi.getConfig.mockResolvedValue(OFF)
    const view = await render(<RootLayout />)
    await screen.findByText(LOGOUT_FAILED)
    await waitFor(() => expect(mockSetParams).toHaveBeenCalled())
    mockParams = {}
    await view.rerender(<RootLayout />)
    expect(screen.getByText(LOGOUT_FAILED)).toBeTruthy()
  })

  test('안내를 보일 뿐 서버 로그아웃·기기 해제를 다시 부르지 않는다', async () => {
    mockParams = { logout: 'failed' }
    authApi.getConfig.mockResolvedValue(OFF)
    await render(<RootLayout />)
    await screen.findByText(LOGOUT_FAILED)
    expect(authApi.logout).not.toHaveBeenCalled()
    expect(deviceApi.remove).not.toHaveBeenCalled()
  })
})
