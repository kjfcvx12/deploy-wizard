import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { DB_POLICIES, dbPolicyHelp, dbPolicyLabel } from '../databaseLogic'
import { radius, spacing, useColors, wrapAnywhere } from '../theme'

// DB 삭제 방식 세 가지 중 하나 고르기 - 한 줄이 이름 + 설명이라 폰 폭에서도 줄바꿈되고 잘리지 않는다 (웹의 라디오 목록과 같다)
// showHelp 가 'selected' 이면 고른 것의 설명만, 'all' 이면 셋 모두 보인다
export default function PolicyChoice({ value, onChange, disabled, showHelp = 'selected' }) {
  const colors = useColors()
  return (
    <View accessibilityRole="radiogroup" style={styles.stack}>
      {DB_POLICIES.map((policy) => {
        const checked = value === policy
        return (
          <Pressable
            key={policy}
            accessibilityRole="radio"
            accessibilityLabel={dbPolicyLabel(policy)}
            accessibilityState={{ checked, disabled: !!disabled }}
            disabled={disabled}
            onPress={() => onChange(policy)}
            style={[styles.option, { borderColor: checked ? colors.accent : colors.border, backgroundColor: checked ? colors.infoBg : 'transparent', opacity: disabled ? 0.5 : 1 }]}
          >
            <View style={[styles.dot, { borderColor: checked ? colors.accent : colors.muted }]}>
              {checked && <View style={[styles.dotFill, { backgroundColor: colors.accent }]} />}
            </View>
            <View style={styles.body}>
              <Text style={[styles.label, wrapAnywhere, { color: colors.text }]}>{dbPolicyLabel(policy)}</Text>
              {(showHelp === 'all' || checked) && <Text style={[styles.help, wrapAnywhere, { color: colors.muted }]}>{dbPolicyHelp(policy)}</Text>}
            </View>
          </Pressable>
        )
      })}
    </View>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  option: { flexDirection: 'row', gap: spacing.md, padding: spacing.md, minHeight: 44, borderWidth: 1, borderRadius: radius.md },
  dot: { width: 18, height: 18, borderRadius: 9, borderWidth: 2, alignItems: 'center', justifyContent: 'center', marginTop: 1 },
  dotFill: { width: 8, height: 8, borderRadius: 4 },
  body: { flex: 1, minWidth: 0, gap: 2 },
  label: { fontSize: 14, fontWeight: '700', lineHeight: 20 },
  help: { fontSize: 13, lineHeight: 19 },
})
