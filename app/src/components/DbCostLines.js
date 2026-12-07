import { StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { dbCostLines } from '../databaseLogic'
import { spacing, useColors, wrapAnywhere } from '../theme'
import { Notice } from './ui'

// DB 비용 줄 - 가격을 모르는 줄은 "가격 미확인", 멈춰 있는 동안만 나가는 줄은 따로 표시한다. DB 줄이 없으면 그리지 않는다 (웹 DbCostLines 와 같다)
// 표 대신 줄마다 이름 위·요금 아래로 쌓는다 (폰 폭에서 줄바꿈되고 잘리지 않게)
export default function DbCostLines({ estimate }) {
  const colors = useColors()
  const lines = dbCostLines(estimate)
  if (lines.rows.length === 0) return null
  return (
    <View testID="db-cost-lines" style={styles.stack}>
      <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>데이터베이스 비용</Text>
      {lines.rows.map((row, index) => (
        <View key={`${row.name}-${index}`} style={[styles.row, { borderColor: colors.border }]}>
          <Text style={[styles.name, wrapAnywhere, { color: colors.text }]}>{row.name}</Text>
          <Text style={[styles.price, wrapAnywhere, { color: colors.text }]}>{row.price}</Text>
          {!!row.note && <Text style={[styles.small, wrapAnywhere, { color: colors.muted }]}>{row.note}</Text>}
        </View>
      ))}
      {!!lines.partialText && <Notice tone="warn">{lines.partialText}</Notice>}
      {!!lines.stoppedText && <Text style={[styles.small, { color: colors.muted }]}>{lines.stoppedText}</Text>}
    </View>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  title: { fontSize: 14, fontWeight: '700' },
  row: { borderTopWidth: 1, paddingTop: spacing.sm, gap: 2 },
  name: { fontSize: 14, fontWeight: '600' },
  price: { fontSize: 14, lineHeight: 20 },
  small: { fontSize: 13, lineHeight: 19 },
})
