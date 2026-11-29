import { useState } from 'react'
import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { monoFont, radius, spacing, useColors, wrapAnywhere } from '../../theme'
import { CONSOLE_ERRORS, CONSOLE_ERRORS_NOTE, CONSOLE_ERRORS_TITLE } from '../../accounts/consoleErrors'
import { Para } from './GuideParts'

// AWS 콘솔에 영어로 나오는 오류의 뜻과 할 일 (웹 AwsStackGuide 의 ConsoleErrorHelp) - 접었다 펼치는 도움말. 단계(Step)가 아니라서 단계 수에 들어가지 않는다
export default function ConsoleErrorHelp({ label }) {
  const colors = useColors()
  const [open, setOpen] = useState(false)

  return (
    <View testID="console-error-help" style={styles.box}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${label} 영어 오류 도움말`}
        accessibilityHint="AWS 콘솔에 나오는 영어 오류의 뜻과 할 일을 펼치거나 접습니다"
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((v) => !v)}
        style={[styles.toggle, { borderColor: colors.border }]}
      >
        <Text style={[styles.toggleText, { color: colors.text }]}>{open ? '▾' : '▸'} {CONSOLE_ERRORS_TITLE}</Text>
      </Pressable>
      {open && (
        <View style={styles.list}>
          <Para muted>{CONSOLE_ERRORS_NOTE}</Para>
          {CONSOLE_ERRORS.map((item) => (
            <View key={item.id} testID="console-error-item" style={[styles.item, { borderColor: colors.border }]}>
              {item.examples.map((text) => (
                <View key={text} style={[styles.example, { backgroundColor: colors.surface2 }]}>
                  <Text selectable style={[styles.exampleText, wrapAnywhere, { color: colors.text, fontFamily: monoFont }]}>{text}</Text>
                </View>
              ))}
              <Para>뜻: {item.meaning}</Para>
              <Para>할 일: {item.action}</Para>
            </View>
          ))}
        </View>
      )}
    </View>
  )
}

const styles = StyleSheet.create({
  box: { gap: spacing.sm },
  toggle: { minHeight: 44, justifyContent: 'center', paddingHorizontal: spacing.md, paddingVertical: spacing.sm, borderWidth: 1, borderRadius: radius.md },
  toggleText: { fontSize: 15, fontWeight: '600', lineHeight: 21 },
  list: { gap: spacing.sm },
  item: { gap: spacing.sm, paddingTop: spacing.sm, borderTopWidth: 1 },
  example: { borderRadius: radius.sm, paddingHorizontal: spacing.sm, paddingVertical: 4 },
  exampleText: { fontSize: 12, lineHeight: 17 },
})
