import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { radius, useColors } from '../../theme'

// 배지에 보일 글 - 99 를 넘으면 99+ (0 이하는 배지를 그리지 않는다)
export const badgeText = (count) => (count > 99 ? '99+' : String(count))

// 단색 선 종 아이콘 - 이모지 대신 화면 요소로 그린다 (아이콘 패키지·재빌드 없이 글자색을 따른다). 버튼 라벨이 읽히므로 아이콘은 숨긴다
export function BellIcon({ color }) {
  return (
    <View testID="bell-icon" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={styles.iconBox}>
      <View style={[styles.stem, { backgroundColor: color }]} />
      <View style={[styles.dome, { borderColor: color }]} />
      <View style={[styles.rim, { backgroundColor: color }]} />
      <View style={[styles.clapper, { backgroundColor: color }]} />
    </View>
  )
}

// 목록 헤더의 알림 종 버튼 - 읽지 않은 수가 있으면 오른쪽 위에 배지. 눌림 크기는 44pt 이상
export default function BellButton({ count = 0, onPress }) {
  const colors = useColors()
  const label = count > 0 ? `알림 ${count}개 읽지 않음` : '알림'
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [styles.button, { opacity: pressed ? 0.6 : 1 }]}
    >
      <BellIcon color={colors.text} />
      {count > 0 && (
        <View testID="unread-badge" style={[styles.badge, { backgroundColor: colors.err }]}>
          <Text style={[styles.badgeText, { color: colors.accentText }]}>{badgeText(count)}</Text>
        </View>
      )}
    </Pressable>
  )
}

const styles = StyleSheet.create({
  button: { minHeight: 44, minWidth: 44, alignItems: 'center', justifyContent: 'center' },
  iconBox: { width: 22, height: 22, alignItems: 'center' },
  stem: { width: 2, height: 3, borderRadius: 1 },
  dome: { width: 14, height: 12, borderWidth: 2, borderBottomWidth: 0, borderTopLeftRadius: 7, borderTopRightRadius: 7 },
  rim: { width: 20, height: 2, borderRadius: 1 },
  clapper: { width: 6, height: 3, marginTop: 1, borderBottomLeftRadius: 3, borderBottomRightRadius: 3 },
  badge: {
    position: 'absolute',
    top: 0,
    right: -6,
    minWidth: 20,
    height: 20,
    paddingHorizontal: 5,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeText: { fontSize: 11, fontWeight: '700' },
})
