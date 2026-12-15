import { useCallback, useEffect, useRef, useState } from 'react'
import { Pressable, StyleSheet, TextInput, View } from 'react-native'
import { Text } from '../components/Text'
import { Button, Notice } from '../components/ui'
import { nickApi } from '../gallery/api'
import { radius, spacing, useColors, wrapAnywhere } from '../theme'
import { NICK_MAX, nickErrorText, nickToSend, validateNick } from './logic'

// 내 정보 메뉴의 첫 줄 `갤러리 별명` - 줄에는 지금 별명(자동이면 (자동))이 보이고, 누르면 같은 카드 안에서 저장·초기화 입력이 펼쳐진다. 별명은 여기서만 고친다 (갤러리 화면에는 입력이 없다)
export default function NickRow() {
  const colors = useColors()
  const [open, setOpen] = useState(false)
  const [nick, setNick] = useState(null)
  const [isCustom, setIsCustom] = useState(false)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 서버가 준 별명을 화면에 반영한다 - 자동 별명이면 입력칸은 비워 둔다
  const apply = (data) => {
    setNick(data.nick)
    setIsCustom(data.is_custom === true)
    setValue(data.is_custom === true ? data.nick : '')
  }

  // 내 별명을 받는다
  const load = useCallback(async () => {
    setLoadFailed(false)
    try {
      const data = await nickApi.get()
      if (alive.current) apply(data)
    } catch (e) {
      if (alive.current) setLoadFailed(true)
    }
  }, [])

  useEffect(() => { load() }, [load])

  // 저장·초기화 - 한 번에 하나만. reset 이면 null 을 보내 자동 별명으로 되돌린다
  const send = async (reset) => {
    if (sending.current) return
    const problem = reset ? null : validateNick(value)
    if (problem) {
      setNotice('')
      setError(problem)
      return
    }
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const data = await nickApi.put(reset ? null : nickToSend(value))
      if (!alive.current) return
      apply(data)
      setNotice(data.is_custom ? '별명을 저장했습니다.' : '자동 별명으로 되돌렸습니다.')
    } catch (e) {
      if (alive.current) setError(nickErrorText(e))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  const current = nick === null ? '' : `${nick}${isCustom ? '' : ' (자동)'}`
  return (
    <View testID="nick-row" style={{ borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.border }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="갤러리 별명"
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((v) => !v)}
        style={({ pressed }) => [styles.row, { opacity: pressed ? 0.6 : 1 }]}
      >
        <Text style={[styles.label, { color: colors.text }]}>갤러리 별명</Text>
        <Text style={[styles.current, wrapAnywhere, { color: colors.muted }]}>{current}</Text>
        <Text accessible={false} importantForAccessibility="no" accessibilityElementsHidden style={[styles.arrow, { color: colors.muted }]}>{open ? '⌄' : '›'}</Text>
      </Pressable>
      {open && (
        <View style={[styles.panel, { borderTopColor: colors.border }]}>
          {loadFailed && (
            <>
              <Notice>별명을 불러오지 못했습니다.</Notice>
              <Button label="다시 시도" onPress={() => { load() }} />
            </>
          )}
          {!loadFailed && nick === null && <Text style={[styles.hint, { color: colors.muted }]}>불러오는 중…</Text>}
          {!loadFailed && nick !== null && (
            <>
              <Text style={[styles.hint, { color: colors.muted }]}>갤러리에 게시자로 보이는 이름 (2~20자, 비우면 자동 별명)</Text>
              <TextInput
                style={[styles.input, { color: colors.text, backgroundColor: colors.bg, borderColor: colors.border }]}
                value={value}
                onChangeText={setValue}
                maxLength={NICK_MAX}
                editable={!busy}
                autoCorrect={false}
                autoCapitalize="none"
                accessibilityLabel="갤러리 별명 입력"
              />
              <View style={styles.actions}>
                <Button variant="primary" label={busy ? '저장하는 중…' : '저장'} onPress={() => { send(false) }} disabled={busy} style={styles.action} />
                <Button label="초기화" onPress={() => { send(true) }} disabled={busy || !isCustom} style={styles.action} />
              </View>
            </>
          )}
          {!!notice && <Notice tone="info">{notice}</Notice>}
          {!!error && <Notice>{error}</Notice>}
        </View>
      )}
    </View>
  )
}

const styles = StyleSheet.create({
  row: { minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  label: { fontSize: 16, lineHeight: 22, fontWeight: '600' },
  current: { flex: 1, minWidth: 0, fontSize: 13, lineHeight: 19, textAlign: 'right' },
  arrow: { fontSize: 22, lineHeight: 26 },
  panel: { gap: spacing.sm, paddingVertical: spacing.md, borderTopWidth: StyleSheet.hairlineWidth },
  hint: { fontSize: 13, lineHeight: 19 },
  input: { borderWidth: 1, borderRadius: radius.sm, paddingHorizontal: spacing.md, paddingVertical: spacing.sm, fontSize: 15, minHeight: 44 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  action: { flexGrow: 1 },
})
