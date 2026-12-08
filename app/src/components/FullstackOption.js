import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { fullstackAppsLine, fullstackChoiceLabel, fullstackRewriteText } from '../fullstackLogic'
import { monoFont, radius, spacing, useColors, wrapAnywhere } from '../theme'

// 글머리표 목록 - 긴 경로·경고는 줄바꿈하고 자르지 않는다
function List({ items, color, mono }) {
  return items.map((item, i) => (
    <View key={i} style={styles.item}>
      <Text style={[styles.text, { color }]}>•</Text>
      <Text style={[styles.text, styles.itemText, mono && styles.mono, wrapAnywhere, { color }]}>{item}</Text>
    </View>
  ))
}

// 분석 화면의 "화면 + API" 영역 - 함께 배포할 수 있으면 바꿀 곳을 보여 주고 둘 중 하나를 고른다. 못 하면 이유 한 줄만 (웹 FullstackOption 과 같다)
// 레포에서 온 글(경로·주소·변수 이름·경고)은 글자 그대로만 그린다
export default function FullstackOption({ summary, value, onChange, disabled }) {
  const colors = useColors()
  if (!summary) return null

  const rewrites = summary.rewrites || []
  const buildVars = summary.build_vars || []
  const warnings = summary.warnings || []
  const body = [styles.text, wrapAnywhere, { color: colors.text }]

  return (
    <View style={styles.block}>
      <Text accessibilityRole="header" style={[styles.heading, { color: colors.text }]}>화면 + API</Text>

      {!summary.available ? <Text style={body}>{summary.reason}</Text> : (
        <>
          <Text style={body}>{fullstackAppsLine(summary)}</Text>

          {rewrites.length > 0 && (
            <>
              <Text style={body}>바꿀 곳 {rewrites.length}곳</Text>
              <List items={rewrites.map(fullstackRewriteText)} color={colors.text} mono />
            </>
          )}

          {buildVars.length > 0 && (
            <>
              <Text style={body}>/api 를 넣는 빌드 변수</Text>
              <List items={buildVars} color={colors.text} mono />
            </>
          )}

          <List items={warnings} color={colors.warn} />

          <View accessibilityRole="radiogroup" accessibilityLabel="화면 + API" style={styles.choices}>
            {['fullstack', 'single'].map((mode) => {
              const checked = value === mode
              const label = fullstackChoiceLabel(summary, mode)
              return (
                <Pressable
                  key={mode}
                  accessibilityRole="radio"
                  accessibilityLabel={label}
                  accessibilityState={{ checked, disabled: !!disabled }}
                  disabled={disabled}
                  onPress={() => onChange(mode)}
                  style={[styles.option, { borderColor: checked ? colors.accent : colors.border, backgroundColor: checked ? colors.infoBg : 'transparent', opacity: disabled ? 0.5 : 1 }]}
                >
                  <View style={[styles.dot, { borderColor: checked ? colors.accent : colors.muted }]}>
                    {checked && <View style={[styles.dotFill, { backgroundColor: colors.accent }]} />}
                  </View>
                  <Text style={[styles.label, wrapAnywhere, { color: colors.text }]}>{label}</Text>
                </Pressable>
              )
            })}
          </View>
        </>
      )}
    </View>
  )
}

const styles = StyleSheet.create({
  block: { gap: spacing.xs },
  heading: { fontSize: 15, fontWeight: '700' },
  text: { fontSize: 14, lineHeight: 20 },
  item: { flexDirection: 'row', gap: spacing.sm },
  itemText: { flex: 1, minWidth: 0 },
  mono: { fontFamily: monoFont, fontSize: 13 },
  choices: { gap: spacing.sm, marginTop: spacing.xs },
  option: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, padding: spacing.md, minHeight: 44, borderWidth: 1, borderRadius: radius.md },
  dot: { width: 18, height: 18, borderRadius: 9, borderWidth: 2, alignItems: 'center', justifyContent: 'center' },
  dotFill: { width: 8, height: 8, borderRadius: 4 },
  label: { flex: 1, minWidth: 0, fontSize: 14, fontWeight: '700', lineHeight: 20 },
})
