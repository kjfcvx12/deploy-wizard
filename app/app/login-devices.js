import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, StyleSheet, View } from 'react-native'
import { Stack } from 'expo-router'
import { Text } from '../src/components/Text'
import FitScreen from '../src/components/FitScreen'
import { Button, Card, Notice } from '../src/components/ui'
import { meDataApi } from '../src/gallery/api'
import { readSessions, sessionDetail, sessionRevokeResult, sessionTitle } from '../src/auth/logic'
import { formatTime } from '../src/ops/format'
import { spacing, useColors, wrapAnywhere } from '../src/theme'

// 내 정보 > 로그인 기기 - 기기 이름·플랫폼·마지막 사용 시각 줄마다 [끊기] → 줄 안에서 [그대로 두기]/[끊기] 확인. 서버가 지금 기기를 알려 주지 않아 머리에 안내를 둔다. 웹 `/me/sessions` 와 같다
export default function LoginDevicesScreen() {
  const colors = useColors()
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmId, setConfirmId] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const alive = useRef(true)
  const seq = useRef(0)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 목록을 받는다
  const load = useCallback(async () => {
    const id = ++seq.current
    setError('')
    try {
      const data = await meDataApi.listSessions()
      if (alive.current && id === seq.current) setItems(readSessions(data))
    } catch (e) {
      if (alive.current && id === seq.current) setError(e?.status === 0 ? e.message : '기기 목록을 불러오지 못했습니다.')
    }
  }, [])

  useEffect(() => { load() }, [load])

  // 한 기기를 끊는다 - 404 는 목록을 새로 받는다
  const revoke = async (id) => {
    if (sending.current) return
    sending.current = true
    setBusyId(id)
    setNotice('')
    try {
      await meDataApi.deleteSession(id)
      if (!alive.current) return
      setConfirmId(null)
      setNotice('기기를 끊었습니다.')
      await load()
    } catch (e) {
      if (!alive.current) return
      const result = sessionRevokeResult(e)
      setConfirmId(null)
      setNotice(result.text)
      if (result.refresh) await load()
    } finally {
      sending.current = false
      if (alive.current) setBusyId(null)
    }
  }

  return (
    <FitScreen testID="login-devices-screen">
      <Stack.Screen options={{ title: '로그인 기기' }} />
      <Text style={[styles.hint, { color: colors.muted }]}>이 계정으로 로그인한 기기입니다. 끊으면 그 기기는 다시 로그인해야 합니다. 지금 쓰는 기기를 끊으면 로그아웃됩니다.</Text>
      {!!notice && <Notice tone="info">{notice}</Notice>}
      {!items && !error && <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} />}
      {!items && !!error && (
        <View style={styles.gap}>
          <Notice>{error}</Notice>
          <Button label="다시 시도" onPress={() => { load() }} />
        </View>
      )}
      {!!items && items.length === 0 && <Text style={[styles.empty, { color: colors.muted }]}>로그인한 기기가 없습니다.</Text>}
      {!!items && items.map((item) => (
        <Card key={item.id} style={styles.gap}>
          <Text style={[styles.title, wrapAnywhere, { color: colors.text }]}>{sessionTitle(item)}</Text>
          <Text style={[styles.detail, wrapAnywhere, { color: colors.muted }]}>{sessionDetail(item, formatTime)}</Text>
          {confirmId === item.id ? (
            <View style={styles.actions}>
              <Button label="그대로 두기" onPress={() => setConfirmId(null)} disabled={busyId === item.id} style={styles.action} />
              <Button variant="danger" label={busyId === item.id ? '끊는 중…' : '끊기'} accessibilityLabel={`${sessionTitle(item)} 끊기 확인`} onPress={() => { revoke(item.id) }} disabled={busyId === item.id} style={styles.action} />
            </View>
          ) : (
            <Button label="끊기" accessibilityLabel={`${sessionTitle(item)} 끊기`} onPress={() => setConfirmId(item.id)} disabled={busyId !== null} style={styles.self} />
          )}
        </Card>
      ))}
    </FitScreen>
  )
}

const styles = StyleSheet.create({
  gap: { gap: spacing.sm },
  hint: { fontSize: 13, lineHeight: 19 },
  empty: { fontSize: 15, textAlign: 'center', paddingVertical: spacing.xl },
  title: { fontSize: 16, fontWeight: '700', lineHeight: 22 },
  detail: { fontSize: 13, lineHeight: 19 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  action: { flexGrow: 1 },
  self: { alignSelf: 'flex-start', minWidth: 88 },
})
