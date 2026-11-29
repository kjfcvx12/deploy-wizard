import { StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { Button, Card } from '../ui'
import { spacing, useColors, wrapAnywhere } from '../../theme'
import HelpButton from '../common/HelpButton'

// 선택 버튼의 설명 - 도움말(?) 안에만 둔다
export const PICK_HELP = '선택한 블록이 새 배포에서 미리 골라집니다.'

// 연결 블록 카드 - 이름(showTitle), 안쪽 상자(children), 한 줄에 선택(+도움말)·삭제 버튼. 작업 중이면 버튼을 잠근다
// 탭이 이름을 보이고 있으면(showTitle=false) 카드는 이름을 다시 쓰지 않는다
export default function BlockCard({ block, picked, busy, onPick, onDelete, showTitle = true, children }) {
  const colors = useColors()
  return (
    <Card testID={`block-${block.c_id}`} style={styles.card}>
      {showTitle && <Text accessibilityRole="header" style={[styles.title, wrapAnywhere, { color: colors.text }]}>{block.label}</Text>}
      {children}
      <View style={styles.foot}>
        <View style={styles.pick}>
          <Button
            label={picked ? '선택됨' : '선택'}
            accessibilityLabel={`${block.label} ${picked ? '선택됨' : '선택'}`}
            variant={picked ? 'default' : 'primary'}
            disabled={busy || picked}
            onPress={() => onPick(block)}
            style={styles.grow}
          />
          <HelpButton topic={`${block.label} 블록 선택`} title="블록 선택" lines={[PICK_HELP]} />
        </View>
        <Button label="블록 삭제" accessibilityLabel={`${block.label} 블록 삭제`} variant="danger" disabled={busy} onPress={() => onDelete(block)} style={styles.del} />
      </View>
    </Card>
  )
}

const styles = StyleSheet.create({
  card: { gap: spacing.sm, padding: spacing.md },
  title: { fontSize: 18, fontWeight: '700' },
  foot: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  pick: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  grow: { flex: 1 },
  del: { flexShrink: 0 },
})
