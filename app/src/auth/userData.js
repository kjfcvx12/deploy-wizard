import AsyncStorage from '@react-native-async-storage/async-storage'
import { PICKED_BLOCK_KEY } from '../accounts/pickedBlock'

// 사용자가 바뀌면 남으면 안 되는 이 기기의 저장값 - 알림 안내 카드 닫음(dw-push-card-dismissed)은 기기 단위라 남긴다
const USER_SCOPED_KEYS = [PICKED_BLOCK_KEY]

// 로그아웃·계정 삭제 뒤 사용자별 저장값을 지운다 - 하나가 막혀도 나머지는 지우고, 던지지 않는다
export async function clearUserScopedData() {
  for (const key of USER_SCOPED_KEYS) {
    try {
      await AsyncStorage.removeItem(key)
    } catch {
      // 저장소가 막힌 기기 - 지울 수 없으면 둔다
    }
  }
}

// 마지막으로 로그인한 사용자 번호 - 숫자만 적고 비밀이 아니다 (사용자가 바뀌었는지 보려고)
export const LAST_USER_KEY = 'dw-last-user'

// 로그인한 사용자가 지난번과 다르면 사용자별 저장값을 먼저 지우고 지금 번호를 적는다 (만료 뒤 다른 사람이 로그인한 경우) - 던지지 않는다
export async function switchUserScope(uId) {
  if (!Number.isInteger(uId) || uId < 1) return
  const mine = String(uId)
  try {
    const last = await AsyncStorage.getItem(LAST_USER_KEY)
    if (last === mine) return
    if (last !== null) await clearUserScopedData()
    await AsyncStorage.setItem(LAST_USER_KEY, mine)
  } catch {
    // 저장소가 막힌 기기 - 고른 블록도 기억하지 못한다
  }
}
