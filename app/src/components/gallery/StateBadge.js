import { StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { stateBadgeClass, stateLabel } from '../../gallery/logic'
import { radius, spacing, toneColors, useColors } from '../../theme'

// 갤러리 상태 배지 - 운영 중 초록, 응답 없음 빨강, 멈춤·모름 회색 (색만으로 알리지 않고 글자를 함께 보인다)
export default function StateBadge({ state }) {
  const colors = useColors()
  const tone = toneColors(colors, stateBadgeClass(state))
  return (
    <View testID="gallery-state" style={[styles.badge, { backgroundColor: tone.bg }]}>
      <Text style={[styles.label, { color: tone.fg }]}>{stateLabel(state)}</Text>
    </View>
  )
}

const styles = StyleSheet.create({
  badge: { alignSelf: 'flex-start', flexShrink: 0, paddingHorizontal: 10, paddingVertical: spacing.xs / 2, borderRadius: radius.pill },
  label: { fontSize: 12, fontWeight: '700' },
})
