import { useState } from 'react'
import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { spacing, useColors, wrapAnywhere } from '../../theme'
import FormModal from './FormModal'

// 둥근 "?" 도움말 버튼 - 누르면 작은 팝업(FormModal)에 설명을 보인다. 설명(lines)은 한 줄이 한 문단이다
// 눌림 영역은 44pt(보이는 동그라미는 28pt)이고, 접근성 이름은 "도움말: <topic>". 안드로이드 뒤로 가기와 닫기는 팝업만 닫는다
export default function HelpButton({ topic, title, lines, style }) {
  const colors = useColors()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`도움말: ${topic}`}
        onPress={() => setOpen(true)}
        style={[styles.hit, style]}
      >
        <View style={[styles.circle, { borderColor: colors.muted, backgroundColor: colors.surface2 }]}>
          <Text style={[styles.mark, { color: colors.muted }]}>?</Text>
        </View>
      </Pressable>
      {open && (
        <FormModal title={title || topic} closeLabel={`도움말 닫기: ${topic}`} onClose={() => setOpen(false)}>
          {lines.map((line) => (
            <Text key={line} style={[styles.line, wrapAnywhere, { color: colors.text }]}>{line}</Text>
          ))}
        </FormModal>
      )}
    </>
  )
}

const styles = StyleSheet.create({
  hit: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  circle: { width: 28, height: 28, borderRadius: 14, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  mark: { fontSize: 15, fontWeight: '700', lineHeight: 20 },
  line: { fontSize: 14, lineHeight: 20, paddingBottom: spacing.xs },
})
