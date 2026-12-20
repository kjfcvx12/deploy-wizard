import { useEffect, useRef, useState } from 'react'
import { StyleSheet, TextInput, View } from 'react-native'
import { radius, spacing, useColors, wrapAnywhere } from '../../theme'
import { Button, Notice } from '../ui'
import { Text } from '../Text'
import {
  accountNumberHint, CONNECT_WAITING_TEXT, createAccountLookup, existingAccountNotice, isValidAccountNumber, normalizeAccountNumber, startConnectPolling,
} from '../../accounts/quickConnect'
import { accountApi } from '../../api'
import { CONSOLE_ERRORS_TITLE } from '../../accounts/consoleErrors'
import { GuideError, Para, Step, useGuideActions } from './GuideParts'
import { EXISTING_STACK_TITLE, STACK_NAME } from './ExistingStackHelp'

// 빠른 방법 (웹 AwsStackGuide 의 QuickConnect) - 퀵 생성 링크로 스택을 만들고, 계정 번호만 알려 주면 서버가 역할을 찾아 연결한다
// 5초마다 5분까지 확인하고, 안내 창이 닫히거나(언마운트) [그만 기다리기]를 누르면 멈춘다. 멈춘 뒤 늦게 온 응답은 버린다
// 번호가 12자리가 되면 같은 번호로 이미 연결한 내 계정이 있는지 조용히 묻고, 있으면 막지 않는 안내를 보인다 (조회 오류는 안내 없음, 번호는 글·접근성 이름에 넣지 않는다)
export default function QuickConnect({ setup, onConnected }) {
  const colors = useColors()
  const actions = useGuideActions()
  const [number, setNumber] = useState('')
  const [state, setState] = useState({ phase: 'idle', message: '' })
  const [existing, setExisting] = useState(null)
  const stopRef = useRef(null)
  const lookupRef = useRef(null)
  const connectedRef = useRef(onConnected)
  const label = setup.label
  const existingText = existingAccountNotice(existing, setup.a_id)
  const waiting = state.phase === 'waiting'
  const valid = isValidAccountNumber(number)
  const hint = accountNumberHint(number)
  // 서버가 스택의 알림으로 번호를 저절로 받는 설정이면 번호 칸은 예비다 - 비워 두고 시작해도 된다
  const auto = setup.auto_connect === true
  const canStart = valid || (auto && number.trim() === '')

  useEffect(() => { connectedRef.current = onConnected })

  // 반복 확인 멈추기
  const halt = () => {
    stopRef.current?.()
    stopRef.current = null
  }

  useEffect(() => halt, [])

  if (!lookupRef.current) {
    lookupRef.current = createAccountLookup({ lookup: (aws_account_id) => accountApi.lookupAws(aws_account_id), onResult: setExisting })
  }

  // 번호 조회 - 입력이 바뀔 때마다 예약하고, 화면이 사라지면 예약과 늦게 온 응답을 버린다
  useEffect(() => () => lookupRef.current.cancel(), [])
  useEffect(() => { lookupRef.current.schedule(number) }, [number])

  // 연결 확인 - 바로 한 번 부르고 기다려야 하면 5초마다 이어서 부른다
  const start = () => {
    if (!canStart || stopRef.current) return
    const aws_account_id = number.trim() === '' ? null : normalizeAccountNumber(number)
    setState({ phase: 'waiting', message: CONNECT_WAITING_TEXT })
    stopRef.current = startConnectPolling({
      connect: () => accountApi.connectAws(setup.a_id, aws_account_id),
      onStep: (step, account) => {
        if (step.action === 'continue') {
          setState({ phase: 'waiting', message: step.message })
          return
        }
        stopRef.current = null
        if (step.action === 'done') {
          setState({ phase: 'done', message: '연결을 확인했습니다' })
          connectedRef.current?.(account)
        } else {
          setState({ phase: 'error', message: step.message })
        }
      },
    })
  }

  // 그만 기다리기
  const cancel = () => {
    halt()
    setState({ phase: 'idle', message: '' })
  }

  return (
    <View testID="quick-connect" style={styles.box}>
      <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>빠른 방법</Text>
      <Para muted>AWS 콘솔의 스택 생성 화면이 값이 채워진 채로 열립니다. 파일을 올리거나 값을 복사할 필요가 없습니다.</Para>

      <Step num={1} title={auto ? 'AWS 계정 번호 (비워 둬도 됩니다)' : 'AWS 계정 번호 넣기'}>
        <Para>{auto
          ? '스택이 만들어지면 서버가 번호를 알아서 받으니 비워 두세요. 자동으로 안 될 때만 AWS 콘솔 오른쪽 위 내 이름 밑의 12자리 숫자를 넣습니다.'
          : 'AWS 콘솔 오른쪽 위 내 이름을 누르면 보이는 12자리 숫자입니다. 공백이나 하이픈이 있어도 됩니다.'}</Para>
        <TextInput
          style={[styles.input, { color: colors.text, backgroundColor: colors.surface, borderColor: colors.border }]}
          placeholder="1234-5678-9012"
          placeholderTextColor={colors.muted}
          value={number}
          onChangeText={setNumber}
          onSubmitEditing={start}
          editable={!waiting}
          keyboardType="numeric"
          returnKeyType="done"
          autoCapitalize="none"
          autoCorrect={false}
          accessibilityLabel={`${label} AWS 계정 번호`}
        />
        {!!hint && <Text style={[styles.hint, wrapAnywhere, { color: colors.warn }]}>{hint}</Text>}
        <View accessibilityLiveRegion="polite">
          {!!existingText && <Notice tone="warn" testID="existing-account-notice">{existingText}</Notice>}
        </View>
      </Step>

      <Step num={2} title="AWS에서 스택 만들기">
        <Button label="AWS에서 만들기" accessibilityLabel={`${label} AWS에서 만들기`} variant="primary" onPress={() => { actions.open(setup.quick_create_url); start() }} />
        <Para muted>{auto ? '누르는 순간 연결 확인도 저절로 시작됩니다.' : '위에 번호를 넣었다면 누르는 순간 연결 확인도 저절로 시작됩니다.'}</Para>
        <GuideError>{actions.error}</GuideError>
        <Para>열린 화면 맨 아래에서 IAM 리소스 생성 승인을 체크하고 [스택 생성]을 누릅니다. 이 승인은 링크로 미리 체크할 수 없어 직접 눌러야 합니다.</Para>
        <Para muted>이미 만든 {STACK_NAME} 스택이 있어서 "이미 존재합니다" 오류가 나면 아래 "{EXISTING_STACK_TITLE}" 안내를 따르세요.</Para>
        <Para muted>AWS 콘솔에 영어 오류가 나오면 아래 "{CONSOLE_ERRORS_TITLE}" 도움말에서 뜻과 할 일을 찾아보세요.</Para>
      </Step>

      <Step num={3} title="연결 확인">
        <View style={styles.row}>
          <Button label="연결 확인" accessibilityLabel={`${label} 연결 확인`} variant="primary" disabled={waiting || !canStart} onPress={start} style={styles.flex} />
          {waiting && <Button label="그만 기다리기" accessibilityLabel={`${label} 그만 기다리기`} onPress={cancel} style={styles.flex} />}
        </View>
        <Para muted>스택이 만들어지는 데 1~2분 걸립니다. 위에서 [AWS에서 만들기]를 누르면 이 확인이 저절로 시작되어 5초마다 최대 5분까지 기다립니다. 멈췄거나 번호를 나중에 넣었다면 여기서 직접 누르세요.</Para>
        <View accessibilityLiveRegion="polite">
          {state.phase === 'waiting' && <Para muted>{state.message}</Para>}
          {state.phase === 'error' && <Notice>{state.message}</Notice>}
          {state.phase === 'done' && <Notice tone="info">{state.message}</Notice>}
        </View>
      </Step>
    </View>
  )
}

const styles = StyleSheet.create({
  box: { gap: spacing.md },
  title: { fontSize: 18, fontWeight: '700' },
  input: { minHeight: 48, paddingHorizontal: spacing.md, borderWidth: 1, borderRadius: radius.md, fontSize: 16 },
  hint: { fontSize: 13, lineHeight: 18 },
  row: { flexDirection: 'row', gap: spacing.sm },
  flex: { flex: 1 },
})
