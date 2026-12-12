import { useEffect, useRef, useState } from 'react'
import { Pressable, StyleSheet, TextInput, View } from 'react-native'
import { Text } from '../Text'
import { Button, Notice } from '../ui'
import { FEEDBACK_KINDS, FEEDBACK_MAX, KIND_LABEL, errorText, validateFeedback } from '../../gallery/logic'
import { radius, spacing, useColors } from '../../theme'

// 의견 쓰기 폼 - 종류(댓글·개선 제안)와 본문. 답글(fixedKind)에는 종류 선택이 없다. 보내는 중에는 다시 보낼 수 없다
// onSubmit({kind, body}) 는 Promise - 실패하면 이 폼이 오류를 보이고 내용을 남긴다
export default function FeedbackForm({ idPrefix, fixedKind = null, submitLabel = '의견 남기기', onSubmit, onCancel = null }) {
  const colors = useColors()
  const [kind, setKind] = useState(fixedKind || 'comment')
  const [body, setBody] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 보내기 - 검사에 걸리면 요청 없이 안내, 성공하면 본문을 비운다
  const submit = async () => {
    if (sending.current) return
    const problem = validateFeedback({ kind, body })
    if (problem) {
      setError(problem)
      return
    }
    sending.current = true
    setBusy(true)
    setError('')
    try {
      await onSubmit({ kind, body: body.trim() })
      if (alive.current) setBody('')
    } catch (err) {
      if (alive.current) setError(errorText(err))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  const length = [...body.trim()].length
  const count = (
    <Text testID={`${idPrefix}-count`} style={[styles.count, { color: length > FEEDBACK_MAX ? colors.err : colors.muted }]}>{`${length}/${FEEDBACK_MAX}`}</Text>
  )
  return (
    <View testID={`${idPrefix}-form`} style={styles.form}>
      {/* 종류 고르기와 글자 수를 한 줄에 둔다 (답글은 종류가 없어 글자 수만) */}
      <View style={styles.topRow}>
        {!fixedKind && (
          <View accessibilityRole="radiogroup" accessibilityLabel="의견 종류" style={styles.kinds}>
            {FEEDBACK_KINDS.map((value) => {
              const selected = kind === value
              return (
                <Pressable
                  key={value}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: selected, disabled: busy }}
                  disabled={busy}
                  onPress={() => setKind(value)}
                  style={[styles.kind, { borderColor: selected ? colors.accent : colors.border, backgroundColor: selected ? colors.infoBg : colors.surface }]}
                >
                  <Text style={[styles.kindText, { color: selected ? colors.accent : colors.text }]}>{KIND_LABEL[value]}</Text>
                </Pressable>
              )
            })}
          </View>
        )}
        {fixedKind && <View style={styles.kinds} />}
        {count}
      </View>
      {/* 입력칸은 3줄까지만 커지고 그 안에서 스크롤한다 (화면을 밀어내지 않게) */}
      <TextInput
        style={[styles.input, { color: colors.text, backgroundColor: colors.bg, borderColor: colors.border }]}
        multiline
        value={body}
        onChangeText={setBody}
        editable={!busy}
        placeholder={fixedKind ? '답글을 적어 주세요' : '의견을 적어 주세요'}
        placeholderTextColor={colors.muted}
        accessibilityLabel={fixedKind ? '답글 내용' : '의견 내용'}
        textAlignVertical="top"
      />
      {!!error && <Notice>{error}</Notice>}
      <View style={styles.actions}>
        <Button variant="primary" label={busy ? '보내는 중…' : submitLabel} onPress={submit} disabled={busy} style={styles.action} />
        {onCancel && <Button label="취소" onPress={onCancel} disabled={busy} style={styles.action} />}
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  form: { gap: spacing.sm },
  topRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  kinds: { flex: 1, flexDirection: 'row', gap: spacing.sm },
  kind: { flex: 1, minHeight: 44, borderWidth: 1, borderRadius: radius.md, alignItems: 'center', justifyContent: 'center', paddingHorizontal: spacing.sm },
  kindText: { fontSize: 14, fontWeight: '700' },
  input: { minHeight: 60, maxHeight: 76, paddingHorizontal: spacing.md, paddingVertical: spacing.sm, borderWidth: 1, borderRadius: radius.md, fontSize: 15, lineHeight: 20 },
  count: { fontSize: 12, minWidth: 56, textAlign: 'right' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  action: { flex: 1 },
})
