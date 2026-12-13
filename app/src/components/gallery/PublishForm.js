import { StyleSheet, TextInput, View } from 'react-native'
import { Text } from '../Text'
import FormModal from '../common/FormModal'
import { Button, Notice } from '../ui'
import { DESCRIPTION_MAX, TITLE_MAX } from '../../gallery/logic'
import { radius, spacing, useColors } from '../../theme'

// 글자 수 (앞뒤 공백 제외, 서버와 같은 글자 단위)
const countOf = (value) => [...value.trim()].length

// 공개 켜기·수정 창 - 제목·소개와 글자 수. 값과 전송은 부모(PublishCard)가 쥔다 (요청 중에는 입력·닫기·보내기가 막힌다)
export default function PublishForm({ editing, title, description, busy, error, canSubmit, onTitle, onDescription, onSubmit, onClose }) {
  const colors = useColors()
  const length = { title: countOf(title), description: countOf(description) }
  const submitLabel = editing ? (busy ? '저장하는 중…' : '저장') : (busy ? '공개하는 중…' : '갤러리에 공개')
  return (
    <FormModal title={editing ? '공개 내용 수정' : '갤러리에 공개'} closeLabel="공개 창 닫기" onClose={onClose} closeDisabled={busy}>
      <View style={styles.field}>
        <View style={styles.labelRow}>
          <Text style={[styles.label, { color: colors.muted }]}>제목</Text>
          <Text testID="publish-title-count" style={[styles.count, { color: length.title > TITLE_MAX ? colors.err : colors.muted }]}>{`${length.title}/${TITLE_MAX}`}</Text>
        </View>
        <TextInput
          style={[styles.input, { color: colors.text, backgroundColor: colors.bg, borderColor: colors.border }]}
          value={title}
          onChangeText={onTitle}
          editable={!busy}
          autoCorrect={false}
          accessibilityLabel="공개 제목"
        />
      </View>
      <View style={styles.field}>
        <View style={styles.labelRow}>
          <Text style={[styles.label, { color: colors.muted }]}>소개</Text>
          <Text testID="publish-description-count" style={[styles.count, { color: length.description > DESCRIPTION_MAX ? colors.err : colors.muted }]}>{`${length.description}/${DESCRIPTION_MAX}`}</Text>
        </View>
        <TextInput
          style={[styles.input, styles.area, { color: colors.text, backgroundColor: colors.bg, borderColor: colors.border }]}
          multiline
          value={description}
          onChangeText={onDescription}
          editable={!busy}
          accessibilityLabel="공개 소개"
          textAlignVertical="top"
        />
      </View>
      {!!error && <Notice>{error}</Notice>}
      <View style={styles.actions}>
        <Button label="취소" onPress={onClose} disabled={busy} style={styles.action} />
        <Button variant="primary" label={submitLabel} onPress={onSubmit} disabled={busy || !canSubmit} style={styles.action} />
      </View>
    </FormModal>
  )
}

const styles = StyleSheet.create({
  field: { gap: spacing.xs },
  labelRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  label: { fontSize: 13, lineHeight: 18 },
  count: { fontSize: 12, textAlign: 'right' },
  input: { minHeight: 44, paddingHorizontal: spacing.md, paddingVertical: spacing.sm, borderWidth: 1, borderRadius: radius.md, fontSize: 15 },
  area: { minHeight: 96, maxHeight: 160 },
  actions: { flexDirection: 'row', gap: spacing.sm },
  action: { flex: 1 },
})
