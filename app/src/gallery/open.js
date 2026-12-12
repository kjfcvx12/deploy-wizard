import { Linking } from 'react-native'
import { canOpen } from './logic'

// 서비스를 브라우저로 연다 - 운영 중이고 https 주소일 때만, 열지 못하면 false (http·javascript 등은 열지 않는다)
export async function openListing(card) {
  if (!canOpen(card)) return false
  try {
    await Linking.openURL(card.url)
    return true
  } catch {
    return false
  }
}
