import { useEffect, useRef, useState } from 'react'
import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from '../components/Text'
import { Notice } from '../components/ui'
import { meDataApi } from '../gallery/api'
import { shareText } from '../gallery/share'
import { spacing, useColors, wrapAnywhere } from '../theme'
import { exportErrorText, exportFileName, exportShareText } from './logic'

// 내 정보 메뉴 줄 `내 데이터 내려받기` - 누르면 JSON 을 받아 공유 시트로 넘긴다 (웹은 파일로 저장). 분당 1회 제한의 429 는 서버 문구 그대로 줄 아래에 보인다
export default function ExportRow() {
  const colors = useColors()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 받아서 공유 시트로 - 한 번에 하나만
  const send = async () => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const data = await meDataApi.exportData()
      const result = await shareText(exportShareText(data), exportFileName())
      if (!alive.current) return
      if (result === 'failed') setError('이 기기에서는 공유를 쓸 수 없어 내려받지 못했습니다.')
      else if (result === 'shared') setNotice('내 데이터를 공유 시트로 보냈습니다.')
    } catch (e) {
      if (alive.current) setError(exportErrorText(e))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  return (
    <View testID="export-row" style={{ borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.border }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="내 데이터 내려받기"
        accessibilityState={{ disabled: busy }}
        disabled={busy}
        onPress={() => { send() }}
        style={({ pressed }) => [styles.row, { opacity: pressed ? 0.6 : 1 }]}
      >
        <Text style={[styles.label, { color: colors.text }]}>내 데이터 내려받기</Text>
        <Text style={[styles.current, wrapAnywhere, { color: colors.muted }]}>{busy ? '받는 중…' : 'JSON 공유'}</Text>
      </Pressable>
      {!!notice && <View style={styles.panel}><Notice tone="info">{notice}</Notice></View>}
      {!!error && <View style={styles.panel}><Notice>{error}</Notice></View>}
    </View>
  )
}

const styles = StyleSheet.create({
  row: { minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  label: { fontSize: 16, lineHeight: 22, fontWeight: '600' },
  current: { flex: 1, minWidth: 0, fontSize: 13, lineHeight: 19, textAlign: 'right' },
  panel: { paddingBottom: spacing.md },
})
