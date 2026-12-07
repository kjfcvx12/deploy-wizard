import { useEffect, useRef, useState } from 'react'
import { StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { deployApi } from '../api'
import { dbCanRetryStop, dbCardSummary } from '../databaseLogic'
import { monoFont, radius, spacing, useColors, wrapAnywhere } from '../theme'
import { Button, Card, Notice } from './ui'

// 상태 톤 -> 배지 색 (웹 .badge 의 ok·run·err·exp 와 같은 뜻)
function toneColors(tone, colors) {
  if (tone === 'ok') return { bg: colors.okBg, fg: colors.ok }
  if (tone === 'err') return { bg: colors.errBg, fg: colors.err }
  if (tone === 'run') return { bg: colors.infoBg, fg: colors.accent }
  return { bg: colors.surface2, fg: colors.muted }
}

// 이름 | 값 한 줄 - 값이 길어도(호스트 이름) 줄바꿈되고 말줄임이 없다
function Fact({ name, value, mono }) {
  const colors = useColors()
  return (
    <View style={styles.fact}>
      <Text style={[styles.factName, { color: colors.muted }]}>{name}</Text>
      <Text selectable style={[styles.factValue, mono && styles.mono, wrapAnywhere, { color: colors.text }]}>{value}</Text>
    </View>
  )
}

// 상세 화면의 DB 카드 - 상태·접속 호스트(비밀번호·주소 전체는 서버가 주지 않는다)·삭제할 때의 방식 (웹 DatabaseCard 와 같다). 삭제 방식은 [삭제]를 누를 때 고른다
// onChanged() 는 다시 읽기를 부탁한다
export default function DatabaseCard({ deploy, onChanged }) {
  const colors = useColors()
  const alive = useRef(true)
  const busyRef = useRef(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const summary = dbCardSummary(deploy.database)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  if (!summary || summary.state === 'detected') return null
  const badge = toneColors(summary.tone, colors)

  // 멈춘 배포인데 DB 가 아직 켜져 있을 때 - 스냅샷을 남기고 내린다
  const retryStop = async () => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await deployApi.stopDatabase(deploy.d_id)
      if (!alive.current) return
      setMessage(result?.message || 'DB 멈춤을 요청했습니다.')
      onChanged?.()
    } catch (e) {
      if (alive.current) setError(e.message)
    } finally {
      busyRef.current = false
      if (alive.current) setBusy(false)
    }
  }

  return (
    <Card testID="database-card" style={styles.stack}>
      <View style={styles.head}>
        <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>{`데이터베이스 (${summary.engine})`}</Text>
        <View style={[styles.badge, { backgroundColor: badge.bg }]}>
          <Text style={[styles.badgeText, { color: badge.fg }]}>{summary.stateLabel}</Text>
        </View>
      </View>
      {!!summary.hostPort && <Fact name="접속 주소" value={summary.hostPort} mono />}
      {!!summary.snapshotId && <Fact name="스냅샷" value={summary.snapshotId} mono />}
      <Fact name="삭제할 때" value={summary.policyLabel} />
      <Text style={[styles.small, { color: colors.muted }]}>삭제 방식은 [삭제]를 누를 때 고릅니다. 비밀번호는 화면에 보이지 않고 앱에 환경변수로만 전달됩니다.</Text>

      {dbCanRetryStop(deploy) && (
        <View style={styles.stack}>
          <Notice tone="warn">배포는 멈췄지만 DB가 아직 켜져 있어 DB 요금이 계속 나옵니다. 스냅샷을 남기고 DB를 내립니다.</Notice>
          <Button label="DB 멈춤 다시 시도" onPress={retryStop} disabled={busy} />
        </View>
      )}
      {!!message && <Notice tone="info">{message}</Notice>}
      {!!error && <Notice>{error}</Notice>}
    </Card>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  head: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.md },
  title: { flex: 1, minWidth: 0, fontSize: 15, fontWeight: '700' },
  badge: { paddingHorizontal: 10, paddingVertical: 2, borderRadius: radius.pill, flexShrink: 1 },
  badgeText: { fontSize: 12, fontWeight: '700' },
  fact: { gap: 2 },
  factName: { fontSize: 12 },
  factValue: { fontSize: 14, lineHeight: 20 },
  mono: { fontFamily: monoFont, fontSize: 13 },
  small: { fontSize: 13, lineHeight: 19 },
})
