import { Platform } from 'react-native'
import * as Notifications from 'expo-notifications'
import { renderHook, act } from '@testing-library/react-native'
import { useNotificationRouting } from '../hooks/useNotificationRouting'

const mockPush = jest.fn()
jest.mock('expo-router', () => ({
  useRouter: () => ({ push: mockPush }),
}))

const DEFAULT_ACTION = 'expo.modules.notifications.actions.DEFAULT'
const tap = (link, id = 'n-1') => ({ actionIdentifier: DEFAULT_ACTION, notification: { request: { identifier: id, content: { data: { link } } } } })
// 등록된 리스너 - 알림을 누른 것처럼 부른다
const press = (link, id) => act(async () => { Notifications.addNotificationResponseReceivedListener.mock.calls[0][0](tap(link, id)) })
const setup = (initial) => renderHook(({ allowed, identity }) => useNotificationRouting(allowed, identity), { initialProps: initial })

let consoleSpies
beforeEach(() => {
  jest.replaceProperty(Platform, 'OS', 'android')
  mockPush.mockReset()
  Notifications.setNotificationHandler.mockReset()
  Notifications.addNotificationResponseReceivedListener.mockReset().mockImplementation(() => ({ remove: jest.fn() }))
  Notifications.getLastNotificationResponse.mockReset().mockReturnValue(null)
  consoleSpies = ['log', 'info', 'warn', 'error'].map((k) => jest.spyOn(console, k))
})

afterEach(() => {
  const noisy = consoleSpies.flatMap((spy) => spy.mock.calls)
  jest.restoreAllMocks()
  expect(noisy).toEqual([])
})

describe('알림 탭 기다리기 (useNotificationRouting)', () => {
  test('허용되기 전에 누른 알림은 허용된 뒤 한 번만 옮긴다', async () => {
    const { rerender } = await setup({ allowed: false, identity: null })
    await press('deploywizard://deploys/3')
    expect(mockPush).not.toHaveBeenCalled()
    await rerender({ allowed: true, identity: null })
    expect(mockPush).toHaveBeenCalledTimes(1)
    expect(mockPush).toHaveBeenCalledWith('/deploys/3')
  })

  test('기다리는 동안 또 누르면 마지막 하나만 옮긴다 (latest wins)', async () => {
    const { rerender } = await setup({ allowed: false, identity: null })
    await press('deploywizard://deploys/3', 'a')
    await press('deploywizard://incidents/9', 'b')
    await rerender({ allowed: true, identity: null })
    expect(mockPush).toHaveBeenCalledTimes(1)
    expect(mockPush).toHaveBeenCalledWith('/incidents/9')
  })

  test('로그인했던 사용자가 로그아웃하면(번호 -> null) 그 사람이 누른 기다리던 알림은 버린다', async () => {
    const { rerender } = await setup({ allowed: false, identity: 1 })
    await press('deploywizard://deploys/3')
    await rerender({ allowed: false, identity: null })
    await rerender({ allowed: true, identity: null })
    expect(mockPush).not.toHaveBeenCalled()
  })

  test('다른 사용자로 바뀌어도(1 -> 2) 이전 사용자의 기다리던 알림은 버린다', async () => {
    const { rerender } = await setup({ allowed: false, identity: 1 })
    await press('deploywizard://deploys/3')
    await rerender({ allowed: false, identity: 2 })
    await rerender({ allowed: true, identity: 2 })
    expect(mockPush).not.toHaveBeenCalled()
  })

  test('로그인하기 전에 누른 알림(null -> 번호)은 첫 로그인 뒤에 옮긴다', async () => {
    const { rerender } = await setup({ allowed: false, identity: null })
    await press('deploywizard://deploys/3')
    await rerender({ allowed: true, identity: 1 })
    expect(mockPush).toHaveBeenCalledTimes(1)
    expect(mockPush).toHaveBeenCalledWith('/deploys/3')
  })

  test('로그아웃 뒤 새로 누른 알림은 다음 로그인 때 옮긴다', async () => {
    const { rerender } = await setup({ allowed: false, identity: 1 })
    await press('deploywizard://deploys/3', 'old')
    await rerender({ allowed: false, identity: null })
    await press('deploywizard://incidents/9', 'new')
    await rerender({ allowed: true, identity: 2 })
    expect(mockPush).toHaveBeenCalledTimes(1)
    expect(mockPush).toHaveBeenCalledWith('/incidents/9')
  })
})
