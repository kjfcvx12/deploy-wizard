import { KeyboardAvoidingView, Modal, Platform, ScrollView, StyleSheet, View } from 'react-native'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { Text } from '../Text'
import { radius, spacing, useColors, wrapAnywhere } from '../../theme'
import { Button } from '../ui'

// 입력 팝업 창 틀 - 어두운 배경 위 가운데 상자에 제목과 오른쪽 위 닫기. 이름 하나를 받는 작은 폼용이다 (긴 안내는 GuideModal)
// 키보드가 입력칸·버튼을 가리지 않게 감싸고, 상태 표시줄·홈 막대 여백은 안전 영역만큼 띄운다. 뒤로 가기·닫기는 onClose
// closeDisabled(작업 중)이면 닫기 버튼과 뒤로 가기를 막는다 - 요청이 가는 동안 창이 사라져 오류를 놓치지 않게
export default function FormModal({ title, closeLabel, onClose, closeDisabled = false, children }) {
  const colors = useColors()
  const insets = useSafeAreaInsets()
  const top = Platform.OS === 'web' ? 0 : insets.top
  const bottom = Platform.OS === 'web' ? 0 : insets.bottom
  const behavior = Platform.OS === 'android' ? 'height' : Platform.OS === 'ios' ? 'padding' : undefined
  return (
    <Modal
      visible
      transparent
      animationType="fade"
      onRequestClose={() => { if (!closeDisabled) onClose() }}
      testID="form-modal"
    >
      <KeyboardAvoidingView
        behavior={behavior}
        style={[styles.overlay, { backgroundColor: colors.scrim, paddingTop: spacing.lg + top, paddingBottom: spacing.lg + bottom }]}
      >
        <View
          accessibilityViewIsModal
          style={[styles.sheet, { backgroundColor: colors.surface, borderColor: colors.border }]}
        >
          <View style={styles.head}>
            <Text accessibilityRole="header" style={[styles.title, wrapAnywhere, { color: colors.text }]}>{title}</Text>
            <Button label="닫기" accessibilityLabel={closeLabel} onPress={onClose} disabled={closeDisabled} style={styles.close} />
          </View>
          <ScrollView
            testID="form-scroll"
            style={styles.scroll}
            contentContainerStyle={styles.body}
            keyboardShouldPersistTaps="handled"
            keyboardDismissMode="on-drag"
          >
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  )
}

const styles = StyleSheet.create({
  overlay: { flex: 1, justifyContent: 'center', paddingHorizontal: spacing.lg },
  sheet: { borderWidth: 1, borderRadius: radius.lg, padding: spacing.lg, gap: spacing.md, flexShrink: 1 },
  head: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.md },
  title: { flex: 1, fontSize: 18, fontWeight: '700' },
  close: { minWidth: 64 },
  scroll: { flexGrow: 0 },
  body: { gap: spacing.md },
})
