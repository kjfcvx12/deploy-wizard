import { useEffect, useRef, useState } from 'react'
import { StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { deployApi, pricingApi } from '../api'
import { dbAnswerPayload } from '../databaseLogic'
import { spacing, useColors } from '../theme'
import DbCostLines from './DbCostLines'
import PolicyChoice from './PolicyChoice'
import { Button, Card, Notice } from './ui'

// 입력 대기(needs_input) 중 "DB를 만들까요?" 카드 - [DB 만들기] [DB 없이 계속] 두 버튼과 글 버튼 [취소] (웹 DatabaseQuestionCard 와 같다)
// onAnswered(deploy, message) 로 서버가 돌려준 배포와 안내 글을 넘긴다
export default function DatabaseQuestionCard({ deploy, onAnswered }) {
  const colors = useColors()
  const alive = useRef(true)
  const busyRef = useRef(false)
  const [policy, setPolicy] = useState('snapshot')
  const [busy, setBusy] = useState(false)
  // 답이 받아들여진 뒤에는 카드가 사라질 때까지 버튼을 다시 풀지 않는다 (같은 답을 두 번 보내지 않게)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  const [estimate, setEstimate] = useState(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 만들면 얼마가 드는지 - 못 받아도 고를 수는 있다
  useEffect(() => {
    pricingApi.estimate({ database: true }).then((data) => alive.current && setEstimate(data)).catch(() => {})
  }, [])

  const answer = async (mode) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError('')
    try {
      const result = await deployApi.answerDatabase(deploy.d_id, dbAnswerPayload(mode, policy))
      if (alive.current) {
        setDone(true)
        onAnswered?.(result.deploy, result.message)
      }
    } catch (e) {
      if (alive.current) setError(e.message)
    } finally {
      busyRef.current = false
      if (alive.current) setBusy(false)
    }
  }

  return (
    <Card testID="database-question" style={styles.stack}>
      <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>이 앱은 PostgreSQL을 쓰는 것 같아요</Text>
      <Text style={[styles.body, { color: colors.text }]}>
        DB를 만들면 RDS PostgreSQL(db.t4g.micro)이 함께 생기고, 접속 정보는 앱에 환경변수로 전달됩니다. DB 요금이 따로 나갑니다.
      </Text>

      <Text style={[styles.strong, { color: colors.text }]}>나중에 삭제할 때 DB는 어떻게 할까요?</Text>
      <PolicyChoice value={policy} onChange={setPolicy} disabled={busy || done} />

      <DbCostLines estimate={estimate} />

      {!!error && <Notice>{error}</Notice>}
      <Button variant="primary" label="DB 만들기" onPress={() => answer('create')} disabled={busy || done} />
      <Button label="DB 없이 계속" onPress={() => answer('none')} disabled={busy || done} />
      <Button label="취소" onPress={() => answer('cancel')} disabled={busy || done} />
      <Text style={[styles.small, { color: colors.muted }]}>[DB 없이 계속]은 DB 연결 없이 배포합니다(앱이 DB를 못 찾아 실패할 수 있어요). [취소]는 DB를 만들지 않고 배포를 멈춥니다.</Text>
    </Card>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  title: { fontSize: 16, fontWeight: '700' },
  body: { fontSize: 14, lineHeight: 20 },
  strong: { fontSize: 14, fontWeight: '700' },
  small: { fontSize: 13, lineHeight: 19 },
})
