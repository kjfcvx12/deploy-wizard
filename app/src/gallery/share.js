import { Share } from 'react-native'

// 공유 시트를 연다 - 'shared'(보냄) · 'dismissed'(닫음) · 'failed'(이 기기에서 공유를 못 씀). 글은 읽기만 하고 서버로 보내지 않는다
export async function shareText(message, title) {
  if (typeof message !== 'string' || !message) return 'failed'
  try {
    const result = await Share.share(title ? { message, title } : { message })
    return result?.action === Share.dismissedAction ? 'dismissed' : 'shared'
  } catch {
    return 'failed'
  }
}
