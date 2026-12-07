import { useState } from 'react'
import { StyleSheet, TextInput, View } from 'react-native'
import { Text } from './Text'
import { dbDeleteChoice, dbDropConfirmOk } from '../databaseLogic'
import { monoFont, radius, spacing, useColors, wrapAnywhere } from '../theme'
import PolicyChoice from './PolicyChoice'
import { Button, Card, Notice } from './ui'

// DB 가 있는 배포의 삭제 확인 - DB 를 어떻게 할지 세 가지 중에서 고른다. drop 은 레포 이름을 똑같이 쳐야 [삭제]가 열린다 (웹 DeleteDialog 와 같다)
// 한 화면에 다 보이게 창이 아니라 카드로 그린다 (Alert 는 고르기·입력칸을 못 담는다)
// onDelete(policy) - 고른 삭제 방식, onCancel() - 닫기, error - 삭제가 실패했을 때 서버 문구 (패널 안에 보여 화면 밖으로 밀리지 않게), onPolicyChange(policy) - 방식을 바꿨을 때 (낡은 오류를 지우도록)
export default function DeleteDbPanel({ deploy, name, busy, error, onDelete, onCancel, onPolicyChange }) {
  const colors = useColors()
  const [picked, setPicked] = useState(null)
  const [typed, setTyped] = useState('')
  const policy = picked ?? dbDeleteChoice(deploy.database)
  const dropBlocked = policy === 'drop' && !dbDropConfirmOk(typed, name)

  // 방식을 바꾸면 쳐 둔 이름은 지운다
  const choose = (value) => {
    setPicked(value)
    setTyped('')
    onPolicyChange?.(value)
  }

  return (
    <Card testID="delete-db-panel" style={[styles.stack, { borderColor: colors.err }]}>
      <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>이 배포를 삭제할까요?</Text>
      <Text style={[styles.body, { color: colors.text }]}>AWS에 만든 ECS 서비스와 ECR 이미지가 함께 지워져 이 배포의 요금이 모두 멈춥니다. 되돌릴 수 없습니다.</Text>

      <Text style={[styles.strong, { color: colors.text }]}>데이터베이스는 어떻게 할까요?</Text>
      <PolicyChoice value={policy} onChange={choose} disabled={busy} showHelp="all" />

      {policy === 'drop' && (
        <View style={[styles.confirm, { backgroundColor: colors.errBg }]}>
          <Text style={[styles.body, { color: colors.err }]}>DB와 데이터가 영구 삭제됩니다. 계속하려면 아래 이름을 그대로 입력하세요.</Text>
          <Text selectable style={[styles.mono, wrapAnywhere, { color: colors.err }]}>{name}</Text>
          <TextInput
            accessibilityLabel="삭제 확인 이름"
            value={typed}
            onChangeText={setTyped}
            editable={!busy}
            autoCapitalize="none"
            autoCorrect={false}
            spellCheck={false}
            placeholderTextColor={colors.muted}
            style={[styles.input, { color: colors.text, borderColor: colors.err, backgroundColor: colors.surface }]}
          />
        </View>
      )}

      {!!error && <Notice>{error}</Notice>}
      <Button variant="danger" label="삭제" onPress={() => onDelete(policy)} disabled={busy || dropBlocked} />
      <Button label="그대로 두기" onPress={onCancel} disabled={busy} />
    </Card>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  title: { fontSize: 16, fontWeight: '700' },
  body: { fontSize: 14, lineHeight: 20 },
  strong: { fontSize: 14, fontWeight: '700' },
  confirm: { padding: spacing.md, borderRadius: radius.md, gap: spacing.sm },
  mono: { fontFamily: monoFont, fontSize: 14, fontWeight: '700' },
  input: { minHeight: 44, paddingHorizontal: spacing.md, borderWidth: 1, borderRadius: radius.md, fontSize: 15 },
})
