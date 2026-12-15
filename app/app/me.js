import { useEffect, useRef, useState } from 'react'
import { Image, Pressable, StyleSheet, View } from 'react-native'
import { Stack, useLocalSearchParams, useRouter } from 'expo-router'
import { Text } from '../src/components/Text'
import HelpButton from '../src/components/common/HelpButton'
import FitScreen from '../src/components/FitScreen'
import { Button, Card, Notice } from '../src/components/ui'
import { useAuth } from '../src/auth/AuthProvider'
import { afterLogoutPath, logoutFailedFromParams, meViewState, safePictureUrl } from '../src/auth/logic'
import ExportRow from '../src/auth/ExportRow'
import NickRow from '../src/auth/NickRow'
import { resetTo } from '../src/auth/resetTo'
import { ME_HELP } from '../src/helpTopics'
import { radius, spacing, useColors, wrapAnywhere } from '../src/theme'

const LOGOUT_FAILED_TEXT = '서버에서 로그아웃하지 못했습니다. 연결되면 다시 로그아웃해 주세요.'
// 이 화면의 경로 이름 - 로그아웃 실패 안내를 보이는 동안 경로 보호가 건드리지 않게 붙들어 둔다
const SEGMENT = 'me'
const PHOTO_SIZE = 48

// 내 정보의 메뉴 - 누르면 그 화면으로 간다 (웹과 달리 개인 토큰 화면은 없다 - 결정 D-S4)
const ME_MENU = [
  { to: '/gallery?scope=mine', label: '내 갤러리 글', danger: false },
  { to: '/gallery-stats', label: '갤러리 통계', danger: false },
  { exportRow: true },
  { to: '/notification-settings', label: '알림 설정', danger: false },
  { to: '/login-devices', label: '로그인 기기', danger: false },
  { to: '/errors', label: '배포 오류 모음', danger: false },
  { to: '/delete-account', label: '계정 삭제', danger: true },
]

// 메뉴 한 줄 - 이름과 오른쪽 화살표(장식). 눌림 높이는 48pt
function MenuRow({ label, danger, last, onPress }) {
  const colors = useColors()
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [
        styles.menuRow,
        !last && { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.border },
        { opacity: pressed ? 0.6 : 1 },
      ]}
    >
      <Text style={[styles.menuLabel, { color: danger ? colors.err : colors.text }]}>{label}</Text>
      <Text accessible={false} importantForAccessibility="no" accessibilityElementsHidden style={[styles.menuArrow, { color: colors.muted }]}>›</Text>
    </Pressable>
  )
}

// 내 정보 화면 (S-15) - 프로필과 메뉴(갤러리 글·통계·데이터 내려받기·알림 설정·로그인 기기·계정 삭제). 로그아웃은 목록 화면의 이름 줄로 옮겼고, 서버 로그아웃을 못 끝냈을 때의 안내만 여기서 보인다
export default function MeScreen() {
  const colors = useColors()
  const router = useRouter()
  const params = useLocalSearchParams()
  const { config, configError, status, user, holdRoute } = useAuth()
  // 처음 열 때 받은 로그아웃 실패 인자 - 로그인한 사람이 주소로 열었으면 (진짜 실패 뒤에는 세션이 없다) 무시한다
  const failedParam = logoutFailedFromParams(params)
  // 서버 로그아웃을 못 끝냈을 때의 안내 화면 - 인자를 받은 즉시 화면 상태로 옮기고 주소에서는 지운다
  const [ended, setEnded] = useState(() => failedParam && status !== 'signed_in')
  const release = useRef(null)
  // 주소 인자를 지웠는지 - 한 번만 지운다
  const cleared = useRef(false)

  useEffect(() => () => {
    release.current?.()
    release.current = null
  }, [])

  // 인자를 화면 상태로 옮겼으니 주소에서 지운다 (새로고침하면 다시 뜨지 않게). 안내 동안은 세션이 없어도 이 경로를 붙들어 둔다
  useEffect(() => {
    if (!failedParam) return
    if (ended && !release.current) release.current = holdRoute(SEGMENT)
    if (cleared.current) return
    cleared.current = true
    try {
      router.setParams({ logout: undefined })
    } catch {
      // 아직 화면 이동을 받을 수 없는 순간 - 안내는 화면 상태로 이미 보이고 있다
    }
  }, [failedParam, ended, holdRoute, router])

  const view = meViewState({ config, configError, status, ended })

  // 로그인이 필요 없는 서버에서 로그인 없이 열렸으면 처음 화면으로 (로그인이 필요한 서버는 경로 보호가 맡는다)
  useEffect(() => {
    if (view.kind !== 'redirect') return
    try {
      router.replace(view.to)
    } catch {
      // 아직 화면 이동을 받을 수 없는 순간 - 다음 렌더에서 다시 정한다
    }
  }, [view.kind, view.to, router])

  // 로그아웃 실패 안내에서 떠나기 - 쌓인 화면을 걷은 뒤 로그인(끔 모드는 처음) 화면으로
  const leaveEnded = () => {
    try {
      resetTo(router, afterLogoutPath(config))
    } catch {
      // 아직 화면 이동을 받을 수 없는 순간 - 다시 누르면 된다
    }
  }

  if (view.kind === 'ended') {
    return (
      <FitScreen testID="me-screen">
        <Stack.Screen options={{ title: '내 정보' }} />
        <Card style={styles.stack}>
          <Text accessibilityRole="header" style={[styles.title, { color: colors.text }]}>이 기기 로그아웃 완료</Text>
          <Notice tone="warn">{LOGOUT_FAILED_TEXT}</Notice>
          <Button variant="primary" label={config?.auth_required ? '로그인 화면으로' : '처음으로'} onPress={leaveEnded} />
        </Card>
      </FitScreen>
    )
  }
  if (view.kind !== 'ready') {
    return (
      <FitScreen testID="me-screen">
        <Stack.Screen options={{ title: '내 정보' }} />
        <Text style={[styles.muted, { color: colors.muted }]}>불러오는 중…</Text>
      </FitScreen>
    )
  }

  const picture = safePictureUrl(user?.picture_url)
  return (
    <FitScreen testID="me-screen">
      <Stack.Screen options={{ title: '내 정보' }} />
      <Card style={styles.who}>
        {picture && (
          <Image
            source={{ uri: picture }}
            style={[styles.photo, { backgroundColor: colors.surface2 }]}
            accessible={false}
            importantForAccessibility="no"
            accessibilityElementsHidden
          />
        )}
        <View style={styles.id}>
          {!!user?.name && <Text style={[styles.name, wrapAnywhere, { color: colors.text }]}>{user.name}</Text>}
          {!!user?.email && <Text style={[styles.email, wrapAnywhere, { color: colors.muted }]}>{user.email}</Text>}
        </View>
        <HelpButton {...ME_HELP} />
      </Card>

      <Card style={styles.menu}>
        <NickRow />
        {ME_MENU.map((item, index) => (item.exportRow ? <ExportRow key="export" /> : (
          <MenuRow key={item.to} label={item.label} danger={item.danger} last={index === ME_MENU.length - 1} onPress={() => router.push(item.to)} />
        )))}
      </Card>

    </FitScreen>
  )
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  who: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  photo: { width: PHOTO_SIZE, height: PHOTO_SIZE, borderRadius: radius.pill },
  id: { flex: 1, minWidth: 0 },
  name: { fontSize: 17, lineHeight: 24, fontWeight: '700' },
  email: { fontSize: 14, lineHeight: 20 },
  menu: { paddingVertical: 0 },
  menuRow: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.md },
  menuLabel: { flex: 1, fontSize: 16, lineHeight: 22, fontWeight: '600' },
  menuArrow: { fontSize: 22, lineHeight: 26 },
  title: { fontSize: 18, lineHeight: 26, fontWeight: '700' },
  muted: { fontSize: 14, lineHeight: 20 },
})
