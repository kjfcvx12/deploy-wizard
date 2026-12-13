import { useState } from 'react'
import { StyleSheet, TextInput, View } from 'react-native'
import { Text } from '../Text'
import FormModal from '../common/FormModal'
import { Button, Notice } from '../ui'
import { REPORT_REASON_MAX, validateReportReason } from '../../gallery/logic'
import { radius, spacing, useColors } from '../../theme'

// 신고 사유 창 - 사유는 비워도 된다(보내지 않음). 요청 중에는 닫기·보내기가 막힌다. 열려 있는 동안만 그린다 (닫으면 입력이 사라진다)
export default function ReportModal({ title, busy, error, onSubmit, onClose }) {
  const colors = useColors()
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState('')

  // 보내기 - 글자 수가 넘으면 요청 없이 안내한다
  const submit = () => {
    if (busy) return
    const problem = validateReportReason(reason)
    setLocalError(problem || '')
    if (!problem) onSubmit(reason)
  }

  const shown = localError || error
  return (
    <FormModal title={title} closeLabel="신고 창 닫기" onClose={onClose} closeDisabled={busy}>
      <Text style={[styles.label, { color: colors.muted }]}>신고 사유 (선택)</Text>
      <TextInput
        style={[styles.input, { color: colors.text, backgroundColor: colors.bg, borderColor: colors.border }]}
        multiline
        value={reason}
        onChangeText={setReason}
        editable={!busy}
        autoFocus
        accessibilityLabel="신고 사유"
        textAlignVertical="top"
      />
      <Text testID="report-count" style={[styles.count, { color: [...reason].length > REPORT_REASON_MAX ? colors.err : colors.muted }]}>{`${[...reason].length}/${REPORT_REASON_MAX}`}</Text>
      {!!shown && <Notice>{shown}</Notice>}
      <View style={styles.actions}>
        <Button label="취소" onPress={onClose} disabled={busy} style={styles.action} />
        <Button variant="primary" label={busy ? '보내는 중…' : '신고하기'} onPress={submit} disabled={busy} style={styles.action} />
      </View>
    </FormModal>
  )
}

const styles = StyleSheet.create({
  label: { fontSize: 13, lineHeight: 18 },
  input: { minHeight: 96, paddingHorizontal: spacing.md, paddingVertical: spacing.sm, borderWidth: 1, borderRadius: radius.md, fontSize: 15 },
  count: { fontSize: 12, textAlign: 'right' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  action: { flex: 1 },
})
