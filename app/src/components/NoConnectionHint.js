import { StyleSheet, View } from 'react-native'
import { Text } from './Text'
import { useRouter } from 'expo-router'
import { NO_CONNECTION_HELP } from '../helpTopics'
import { spacing, useColors } from '../theme'
import HelpButton from './common/HelpButton'
import { Button, Card } from './ui'

// 쓸 수 있는 연결 블록이 없을 때의 안내 (앱 전용 문구 - 웹은 이때 연결 선택을 아무것도 그리지 않는다). 한 줄 상태만 보이고 설명은 "?" 뒤에 있으며, 계정 연결 화면으로 가는 버튼이 있다
export default function NoConnectionHint() {
  const colors = useColors()
  const router = useRouter()
  return (
    <Card style={styles.card}>
      <View style={styles.row}>
        <Text style={[styles.text, { color: colors.muted }]}>연결된 계정이 없습니다.</Text>
        <HelpButton {...NO_CONNECTION_HELP} />
      </View>
      <Button label="계정 열기" onPress={() => router.push('/accounts')} style={styles.self} />
    </Card>
  )
}

const styles = StyleSheet.create({
  card: { gap: spacing.md },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  text: { flexShrink: 1, fontSize: 14, lineHeight: 20 },
  self: { alignSelf: 'flex-start' },
})
