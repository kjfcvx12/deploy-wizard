import AsyncStorage from '@react-native-async-storage/async-storage'
import { clearUserScopedData, switchUserScope, LAST_USER_KEY } from '../auth/userData'
import { PICKED_BLOCK_KEY } from '../accounts/pickedBlock'

beforeEach(async () => {
  await AsyncStorage.clear()
})

afterEach(() => {
  jest.restoreAllMocks()
})

describe('clearUserScopedData', () => {
  test('고른 블록은 지우고 기기 단위 값(안내 카드 닫음)은 남긴다', async () => {
    expect(PICKED_BLOCK_KEY).toBe('dw-picked-block')
    await AsyncStorage.setItem('dw-picked-block', '3')
    await AsyncStorage.setItem('dw-push-card-dismissed', '1')
    await expect(clearUserScopedData()).resolves.toBeUndefined()
    expect(await AsyncStorage.getItem('dw-picked-block')).toBeNull()
    expect(await AsyncStorage.getItem('dw-push-card-dismissed')).toBe('1')
  })

  test('저장소가 막혀도 던지지 않는다', async () => {
    AsyncStorage.removeItem.mockRejectedValueOnce(new Error('blocked'))
    await expect(clearUserScopedData()).resolves.toBeUndefined()
  })
})

// 로그인한 사용자가 지난번과 다르면(만료 뒤 다른 사람이 로그인) 고른 블록을 지운다 - 번호만 적는다
describe('switchUserScope', () => {
  test('사용자가 바뀔 때만 고른 블록을 지운다', async () => {
    expect(LAST_USER_KEY).toBe('dw-last-user')
    await AsyncStorage.setItem('dw-picked-block', '3')
    await switchUserScope(1)
    expect(await AsyncStorage.getItem('dw-picked-block')).toBe('3')
    expect(await AsyncStorage.getItem('dw-last-user')).toBe('1')
    await switchUserScope(1)
    expect(await AsyncStorage.getItem('dw-picked-block')).toBe('3')
    await switchUserScope(2)
    expect(await AsyncStorage.getItem('dw-picked-block')).toBeNull()
    expect(await AsyncStorage.getItem('dw-last-user')).toBe('2')
  })

  test('번호가 이상하거나 저장소가 막혀도 던지지 않는다', async () => {
    await expect(switchUserScope(undefined)).resolves.toBeUndefined()
    AsyncStorage.getItem.mockRejectedValueOnce(new Error('blocked'))
    await expect(switchUserScope(1)).resolves.toBeUndefined()
  })
})
