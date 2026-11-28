import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { radius, spacing, useColors, wrapAnywhere } from '../theme'

// 목록 머리 밑의 이름 줄 - 이름(누르면 내 정보)과 [로그아웃]. 긴 이름은 줄을 바꿔 다 보이고, 눌림 높이는 44pt 이상
export default function AccountBar({ name, busy = false, onOpenMe, onLogout }) {
  const colors = useColors()
  return (
    <View testID="account-bar" style={[styles.row, { backgroundColor: colors.bg }]}>
      <Pressable
        accessibilityRole="button"
        accessibilityHint="내 정보 화면을 엽니다"
        onPress={onOpenMe}
        style={({ pressed }) => [styles.name, { opacity: pressed ? 0.6 : 1 }]}
      >
        <Text style={[styles.nameText, wrapAnywhere, { color: colors.accent }]}>{name}</Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: busy }}
        disabled={busy}
        onPress={onLogout}
        style={({ pressed }) => [styles.logout, { backgroundColor: colors.surface, borderColor: colors.border, opacity: busy ? 0.5 : pressed ? 0.6 : 1 }]}
      >
        <Text style={[styles.logoutText, { color: colors.text }]}>{busy ? '로그아웃하는 중…' : '로그아웃'}</Text>
      </Pressable>
    </View>
  )
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingHorizontal: spacing.lg, paddingTop: spacing.sm },
  name: { flex: 1, minWidth: 0, minHeight: 44, justifyContent: 'center' },
  nameText: { fontSize: 15, lineHeight: 21, fontWeight: '700' },
  logout: {
    minHeight: 44,
    minWidth: 44,
    paddingHorizontal: spacing.lg,
    borderWidth: 1,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  logoutText: { fontSize: 14, fontWeight: '700', textAlign: 'center' },
})
