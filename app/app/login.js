import { useCallback, useEffect, useRef, useState } from 'react'
import { Platform, StyleSheet, View } from 'react-native'
import { Stack, useRouter } from 'expo-router'
import { Text } from '../src/components/Text'
import HelpButton from '../src/components/common/HelpButton'
import FitScreen from '../src/components/FitScreen'
import FooterSlot from '../src/components/FooterSlot'
import { Button, Card, Notice } from '../src/components/ui'
import { useAuth } from '../src/auth/AuthProvider'
import GoogleWebButton from '../src/auth/GoogleWebButton'
import { loginErrorText, loginViewState } from '../src/auth/logic'
import { resetTo } from '../src/auth/resetTo'
import { LOGIN_INTRO, LOGIN_OFF_NOTE, LOGIN_TOPIC } from '../src/helpTopics'
import { spacing, useColors } from '../src/theme'

const UNAVAILABLE_TEXT = '이 서버는 아직 로그인이 설정되지 않았습니다 (GOOGLE_CLIENT_ID_WEB·AUTH_JWT_KEY).'
const BUTTON_TEXT = 'Google 계정으로 로그인'
const BUSY_TEXT = '로그인하는 중…'

// 로그인 화면 (S-01) - 네이티브는 Google 계정 선택 창 버튼, 웹 번들은 GIS 버튼. 성공하면 경로 보호가 목록으로 보낸다
export default function LoginScreen() {
  const colors = useColors()
  const router = useRouter()
  const { config, configError, status, retryConfig, signIn } = useAuth()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  // 진행 중인 로그인 - 연타·GIS 콜백이 여러 번 와도 하나씩만
  const busyRef = useRef(false)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  const view = loginViewState({ config, configError, status })
  const clientId = config?.google_client_id_web ?? null

  // 로그인 한 번 - 웹 번들은 GIS 가 준 id_token 을 넘긴다. 취소는 아무 안내 없이 끝, 실패는 맨 아래 자리에 문구 (토큰은 화면에 넣지 않는다)
  const start = useCallback(async (webIdToken) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setMessage(null)
    try {
      // 성공하면 화면이 "이동하는 중…" (redirect) 으로 바뀌어 버튼이 보이지 않는다 - 그래도 이동이 안 되는 경우에 갇히지 않게 진행 표시는 늘 푼다
      await signIn(typeof webIdToken === 'string' ? webIdToken : undefined)
    } catch (e) {
      if (alive.current) setMessage({ tone: 'err', text: loginErrorText(e) })
    }
    busyRef.current = false
    if (alive.current) setBusy(false)
  }, [signIn])

  // 로그인하지 않고 목록으로 - 쌓인 화면을 걷어 목록이 둘이 되지 않게 한다
  const continueWithout = () => {
    try {
      resetTo(router, '/')
    } catch {
      // 아직 화면 이동을 받을 수 없는 순간 - 다시 누르면 된다
    }
  }

  // GIS 버튼을 불러오지 못했을 때의 안내
  const onWebButtonError = useCallback((text) => setMessage({ tone: 'err', text }), [])

  let body
  if (view.kind === 'loading' || view.kind === 'redirect') {
    body = <Text style={[styles.muted, { color: colors.muted }]}>{view.kind === 'loading' ? '불러오는 중…' : '이동하는 중…'}</Text>
  } else if (view.kind === 'error') {
    body = (
      <>
        <Notice tone="err">서버에 연결할 수 없습니다</Notice>
        <Button label="다시 시도" onPress={retryConfig} />
      </>
    )
  } else {
    body = (
      <>
        {view.kind === 'ready' && (
          <>
            {Platform.OS === 'web' && !busy
              ? <GoogleWebButton clientId={clientId} onCredential={start} onError={onWebButtonError} />
              : <Button variant="primary" label={busy ? BUSY_TEXT : BUTTON_TEXT} disabled={busy} onPress={() => { start() }} />}
          </>
        )}
        {view.kind === 'unavailable' && <Notice tone="warn">{UNAVAILABLE_TEXT}</Notice>}
        {view.offNote && <Button label="로그인하지 않고 계속" disabled={busy} onPress={continueWithout} />}
        <Button label="갤러리 둘러보기" disabled={busy} onPress={() => router.push('/gallery')} />
      </>
    )
  }

  // 소개 글은 제목 옆 "?" 팝업에 있다 - 로그인을 켠 서버(ready)는 소개, 로그인 없이도 되는 서버(offNote)는 안내 한 줄이 더해진다
  const helpLines = []
  if (view.kind === 'ready') helpLines.push(LOGIN_INTRO)
  if (view.offNote) helpLines.push(LOGIN_OFF_NOTE)

  return (
    <FitScreen testID="login-screen">
      <Stack.Screen options={{ title: '로그인' }} />
      <Card style={styles.card}>
        <View style={styles.titleRow}>
          <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>AWS 자동 배포 마법사</Text>
          {helpLines.length > 0 && <HelpButton topic={LOGIN_TOPIC} title={LOGIN_TOPIC} lines={helpLines} />}
        </View>
        <View style={styles.stack}>{body}</View>
      </Card>
      <View style={styles.spacer} />
      <FooterSlot message={message} note="" />
    </FitScreen>
  )
}

const styles = StyleSheet.create({
  card: { gap: spacing.md },
  titleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  title: { flex: 1, minWidth: 0, fontSize: 20, lineHeight: 28, fontWeight: '700' },
  stack: { gap: spacing.md },
  body: { fontSize: 15, lineHeight: 22 },
  muted: { fontSize: 14, lineHeight: 20 },
  spacer: { flexGrow: 1 },
})
