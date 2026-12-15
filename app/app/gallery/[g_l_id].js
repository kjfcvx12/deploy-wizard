import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, KeyboardAvoidingView, Platform, RefreshControl, ScrollView, StyleSheet, View } from 'react-native'
import { Text } from '../../src/components/Text'
import { Stack, useLocalSearchParams, useRouter } from 'expo-router'
import { useAuth } from '../../src/auth/AuthProvider'
import HelpButton from '../../src/components/common/HelpButton'
import FitScreen from '../../src/components/FitScreen'
import FeedbackForm from '../../src/components/gallery/FeedbackForm'
import FeedbackItem from '../../src/components/gallery/FeedbackItem'
import ReportModal from '../../src/components/gallery/ReportModal'
import ScreenshotImage from '../../src/components/gallery/ScreenshotImage'
import StateBadge from '../../src/components/gallery/StateBadge'
import { Button, Card, Notice } from '../../src/components/ui'
import { confirmAction } from '../../src/confirm'
import { BASE_URL } from '../../src/api'
import { galleryApi } from '../../src/gallery/api'
import { shareText } from '../../src/gallery/share'
import PublishCard from '../../src/gallery/PublishCard'
import { HIDE_CONFIRM_TITLE, MIDDLE_MIN, RECAPTURE_POLL_MS, applyLikeResult, authorText, canLike, canOpen, canOwnerEdit, canReportListing, canWrite, errorText, feedbackCountText, hideConfirmText, isValidId, likeCountText, likeErrorText, listingUrl, middleBoxMax, optimisticLike, publishedText, recaptureErrorText, reportedText, screenshotChanged, shouldPollRecapture, showLoginButton, viewCountText } from '../../src/gallery/logic'
import { openListing } from '../../src/gallery/open'
import { GALLERY_DETAIL_HELP } from '../../src/helpTopics'
import { spacing, useColors, wrapAnywhere } from '../../src/theme'

const NOT_FOUND_TEXT = '공개된 서비스가 없습니다. 주인이 공개를 껐거나 신고로 가려졌을 수 있습니다.'
const OPEN_FAILED_TEXT = '주소를 열 수 없습니다'

// 목록으로 돌아간다 (아래 화면이 없으면 갤러리 목록으로)
function useLeave() {
  const router = useRouter()
  return () => { if (router.canGoBack()) router.back(); else router.replace('/gallery') }
}

// 못 찾았다는 안내와 [돌아가기] - 신고 직후라면 "신고했습니다" 안내(notice)를 함께 보인다
function NotFound({ notice = '' }) {
  const leave = useLeave()
  return (
    <FitScreen testID="gallery-not-found">
      <Stack.Screen options={{ title: '갤러리' }} />
      {!!notice && <Notice tone="info">{notice}</Notice>}
      <Notice>{NOT_FOUND_TEXT}</Notice>
      <Button label="돌아가기" onPress={leave} style={styles.self} />
    </FitScreen>
  )
}

// 갤러리 상세 (로그인 없이 열린다) - 주소의 번호가 바뀌면 안쪽 화면을 key 로 새로 만든다: 옛 번호를 붙든 요청(다시 받기·신고·숨기기)이
// 새 번호 화면에 옛 내용을 덮어쓰지 못하고, 쓰던 답글 글도 남지 않는다. 번호가 이상하면 요청 없이 안내
export default function GalleryDetailScreen() {
  const { g_l_id } = useLocalSearchParams()
  if (!isValidId(g_l_id)) return <NotFound />
  return <GalleryDetail key={g_l_id} g_l_id={g_l_id} />
}

// 한 서비스의 상세 - 위 고정(소개·상태·[열기]·[이 서비스 신고]), 가운데 의견 상자(안에서만 스크롤), 아래 고정(의견 쓰기 또는 로그인). 화면이 사라지면(alive=false) 늦게 온 응답은 버린다
function GalleryDetail({ g_l_id }) {
  const colors = useColors()
  const router = useRouter()
  const { config, status } = useAuth()
  const signedIn = status === 'signed_in'

  const [detail, setDetail] = useState(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [linkText, setLinkText] = useState('')
  const [busy, setBusy] = useState(false)
  const [target, setTarget] = useState(null)
  const [reportError, setReportError] = useState('')
  const [pulling, setPulling] = useState(false)
  // 가운데 상자의 최대 높이를 정하는 측정값 - 화면 내용 영역·위 고정 묶음·아래 고정 묶음의 높이 (아직 못 쟀으면 null)
  const [available, setAvailable] = useState(null)
  const [topH, setTopH] = useState(null)
  const [bottomH, setBottomH] = useState(null)
  const alive = useRef(true)
  const loadSeq = useRef(0)
  const busyRef = useRef(false)
  const likeRef = useRef(false)
  const recapBusy = useRef(false)
  // 화면 다시 찍기를 기다리는 중이면 { before(처음 화면 주소), tries } - 아니면 null
  const [recap, setRecap] = useState(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 상세를 받는다 - 늦게 온 응답은 버리고, 이미 받은 것은 그대로 둔 채 갈아 끼운다. 없는 목록(404)이면 안내 화면
  const load = useCallback(async () => {
    const id = ++loadSeq.current
    try {
      const data = await galleryApi.detail(g_l_id)
      if (!alive.current || id !== loadSeq.current) return
      setDetail(data)
      setNotFound(false)
      setError('')
    } catch (e) {
      if (!alive.current || id !== loadSeq.current) return
      if (e?.status === 404) {
        setNotFound(true)
        setDetail(null)
      } else {
        setError(errorText(e))
      }
    }
  }, [g_l_id])

  // 처음 열 때와 로그인 상태가 바뀔 때 받는다 (내 의견·주인 표시가 달라진다)
  useEffect(() => { load() }, [load, signedIn])

  // 다시 찍은 화면이 왔는지 3초 간격으로 몇 번 다시 받아 본다 (약 30초) - 오면 안내하고 멈춘다
  useEffect(() => {
    if (!recap || !detail) return undefined
    if (screenshotChanged(recap.before, detail.screenshot_url)) {
      setRecap(null)
      setNotice('새 화면이 올라왔습니다.')
      return undefined
    }
    if (!shouldPollRecapture(recap.before, detail.screenshot_url, recap.tries)) {
      setRecap(null)
      setNotice('아직 새 화면이 오지 않았습니다. 잠시 뒤 새로고침해 주세요.')
      return undefined
    }
    const timer = setTimeout(() => {
      setRecap((r) => (r ? { ...r, tries: r.tries + 1 } : r))
      load()
    }, RECAPTURE_POLL_MS)
    return () => clearTimeout(timer)
  }, [recap, detail, load])

  // 좋아요 - 먼저 화면에 반영하고 서버가 거절하면 되돌린다. 연타는 한 번만
  const like = async () => {
    if (likeRef.current || !detail) return
    likeRef.current = true
    setActionError('')
    const before = detail
    setDetail(optimisticLike(before))
    try {
      const result = await galleryApi.like(g_l_id)
      if (alive.current) setDetail((d) => (d ? applyLikeResult(d, result) : d))
    } catch (e) {
      if (alive.current) {
        setDetail((d) => (d ? { ...d, liked_by_me: before.liked_by_me, like_count: before.like_count } : d))
        setActionError(likeErrorText(e))
      }
    } finally {
      likeRef.current = false
    }
  }

  // [화면 다시 찍기] - 서버는 바로 202 를 주고 캡처는 뒤에서 돈다. 429·409 는 한국어 문구로
  const recapture = async () => {
    if (recapBusy.current || !detail) return
    recapBusy.current = true
    setActionError('')
    setNotice('')
    try {
      await galleryApi.recapture(g_l_id)
      if (!alive.current) return
      setNotice('화면을 다시 찍고 있습니다. 잠시 뒤 새 화면이 보입니다.')
      setRecap({ before: detail.screenshot_url, tries: 0 })
    } catch (e) {
      if (alive.current) setActionError(recaptureErrorText(e))
    } finally {
      recapBusy.current = false
    }
  }

  // 끌어당겨 새로고침
  const onPull = async () => {
    setPulling(true)
    try {
      await load()
    } finally {
      if (alive.current) setPulling(false)
    }
  }

  // 한 번에 하나만 보내는 요청 틀
  const run = async (action) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setActionError('')
    setNotice('')
    try {
      await action()
    } finally {
      busyRef.current = false
      if (alive.current) setBusy(false)
    }
  }

  // 의견·답글 쓰기 - 실패하면 던져 폼이 오류를 보이게 한다
  const create = async ({ kind, body }, parentId = null) => {
    await galleryApi.feedbackCreate(g_l_id, { kind, body, parent_id: parentId })
    await load()
  }

  // 신고 창을 연다 - 대상은 의견 또는 서비스
  const askReport = (next) => {
    if (busyRef.current) return
    setReportError('')
    setTarget(next)
  }

  // 신고 창을 닫는다 - 요청 중에는 닫지 않는다
  const closeReport = () => {
    if (!busyRef.current) setTarget(null)
  }

  // 신고를 보낸다 - 성공하면 창을 닫고 안내, 실패하면 창 안에 오류
  const sendReport = async (reason) => {
    if (!target) return
    await run(async () => {
      setReportError('')
      try {
        const result = target.kind === 'listing' ? await galleryApi.listingReport(g_l_id, reason) : await galleryApi.feedbackReport(target.f_id, reason)
        if (!alive.current) return
        setTarget(null)
        setNotice(reportedText(result?.counted))
        await load()
      } catch (e) {
        if (alive.current) setReportError(errorText(e))
      }
    })
  }

  // [숨기기] - 되돌릴 수 없는 일이라 확인한 뒤에만 보낸다 (그대로 두기가 먼저)
  const askHide = (item) => {
    if (busyRef.current) return
    confirmAction({
      title: HIDE_CONFIRM_TITLE,
      message: hideConfirmText(),
      cancelText: '그대로 두기',
      confirmText: '숨기기',
      onConfirm: () => { hide(item) },
    })
  }

  // 의견을 숨긴다 - 성공하면 다시 받는다
  const hide = async (item) => {
    await run(async () => {
      try {
        await galleryApi.feedbackHide(item.f_id)
        if (!alive.current) return
        setNotice('의견을 숨겼습니다.')
        await load()
      } catch (e) {
        if (alive.current) setActionError(errorText(e))
      }
    })
  }

  // 주인의 답글 - 폼이 오류를 보이도록 던진다
  const reply = async (item, values) => {
    await create(values, item.f_id)
  }

  // [링크 복사] - 공유 시트로 상세의 절대 주소를 보낸다. 이 기기에서 공유를 못 쓰면 주소를 글로 보여 직접 복사하게 한다
  const copyLink = async () => {
    const url = listingUrl(BASE_URL, g_l_id)
    if (!url) return
    setLinkText('')
    const result = await shareText(url)
    if (alive.current && result === 'failed') setLinkText(url)
  }

  // [열기] - 브라우저로 연다, 못 열면 안내
  const open = async () => {
    setActionError('')
    const ok = await openListing(detail)
    if (!ok && alive.current) setActionError(OPEN_FAILED_TEXT)
  }

  // 3번째 신고로 목록이 가려지면 다시 받기가 404 가 된다 - 신고했다는 안내는 그대로 보인다
  if (notFound) return <NotFound notice={notice} />

  // 위·아래 고정 묶음의 높이를 잰다 (같은 값이면 state 가 바뀌지 않아 다시 그리지 않는다)
  const onTopLayout = (event) => { setTopH(Math.round(event.nativeEvent.layout.height)) }
  const onBottomLayout = (event) => { setBottomH(Math.round(event.nativeEvent.layout.height)) }
  // 의견 상자가 쓸 수 있는 최대 높이 (계산과 예는 logic.js 의 middleBoxMax) - 측정이 하나라도 없으면 제한하지 않는다
  const middleMax = middleBoxMax({ available, topH, bottomH })
  // 아래 고정 묶음에 들어갈 것 - 로그인했으면 쓰기 폼, 로그아웃이고 서버가 로그인을 열었으면 [로그인], 그 밖은 안내 한 줄
  let writeArea = null

  let body
  if (!detail) {
    body = error
      ? (
        <View style={styles.stack}>
          <Notice>{error}</Notice>
          <Button label="다시 시도" onPress={() => { load() }} />
        </View>
      )
      : <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} style={styles.spinner} />
  } else {
    if (canWrite({ signedIn })) {
      writeArea = <FeedbackForm idPrefix="new" onSubmit={(values) => create(values)} />
    } else if (showLoginButton({ config, status })) {
      writeArea = (
        <>
          <Text style={[styles.metaText, { color: colors.muted }]}>로그인하면 의견을 쓸 수 있습니다.</Text>
          <Button label="로그인" onPress={() => router.push('/login')} />
        </>
      )
    } else if (status === 'signed_out') {
      writeArea = <Text style={[styles.metaText, { color: colors.muted }]}>이 서버에서는 로그인할 수 없어 의견을 쓸 수 없습니다.</Text>
    }
    const feedbacks = Array.isArray(detail.feedbacks) ? detail.feedbacks : []
    body = (
      <View style={[styles.stack, styles.fill]}>
        <View testID="gallery-top" onLayout={onTopLayout} style={styles.stack}>
          <Card style={styles.tight}>
            <Text accessibilityRole="header" style={[styles.title, wrapAnywhere, { color: colors.text }]}>{detail.title}</Text>
            <Text style={[styles.desc, wrapAnywhere, { color: colors.text }]}>{detail.description}</Text>
            <ScreenshotImage url={detail.screenshot_url} title={detail.title} height={96} />
            <View style={styles.meta}>
              <StateBadge state={detail.state} />
              {!!detail.language && <Text style={[styles.metaText, { color: colors.muted }]}>{detail.language}</Text>}
              <Text style={[styles.metaText, { color: colors.muted }]}>{feedbackCountText(detail.feedback_count)}</Text>
            </View>
            <View style={styles.meta}>
              <Text style={[styles.metaText, wrapAnywhere, { color: colors.text }]}>{authorText(detail.author_nick)}</Text>
              {!!publishedText(detail.published_at) && <Text style={[styles.metaText, { color: colors.muted }]}>{publishedText(detail.published_at)}</Text>}
              <Text style={[styles.metaText, { color: colors.muted }]}>{viewCountText(detail.view_count)}</Text>
              {!signedIn && <Text style={[styles.metaText, { color: colors.muted }]}>{likeCountText(detail.like_count)}</Text>}
            </View>
            {signedIn && (
              <View style={styles.row}>
                <Button
                  label={`${detail.liked_by_me ? '♥' : '♡'} ${detail.like_count ?? 0}`}
                  accessibilityLabel={`좋아요 ${detail.like_count ?? 0}${detail.liked_by_me ? ', 누름' : ''}`}
                  onPress={() => { like() }} disabled={!canLike(detail, signedIn)}
                />
                {detail.is_owner === true && <Text style={[styles.metaText, { color: colors.muted }]}>내 서비스에는 좋아요를 누를 수 없습니다</Text>}
              </View>
            )}
            <View style={styles.row}>
              <Button label="링크 복사" onPress={() => { copyLink() }} />
              {canOpen(detail) && <Button label="열기" accessibilityLabel={`${detail.title} 열기`} onPress={() => { open() }} disabled={busy} />}
              {canReportListing(detail, signedIn) && <Button label="이 서비스 신고" onPress={() => askReport({ kind: 'listing' })} disabled={busy} />}
            </View>
          </Card>
          {canOwnerEdit(detail, signedIn) && (
            <>
              <Button
                label={recap ? '화면 찍는 중…' : '화면 다시 찍기'}
                onPress={() => { recapture() }} disabled={busy || recap !== null} style={styles.self}
              />
              <PublishCard key={detail.owner_deploy_id} deploy={{ d_id: detail.owner_deploy_id, status: detail.state === 'running' ? 'running' : 'stopped' }} onChanged={() => { load() }} />
            </>
          )}
          {!!error && <Notice>{`새로 받지 못했습니다: ${error}`}</Notice>}
          {!!actionError && <Notice>{actionError}</Notice>}
          {!!notice && <Notice tone="info">{notice}</Notice>}
          {!!linkText && <Notice tone="info"><Text selectable>{`공유를 쓸 수 없어 주소를 보여 드립니다. 직접 복사해 주세요: ${linkText}`}</Text></Notice>}
        </View>

        <Card testID="gallery-middle" style={[styles.middle, middleMax != null && { maxHeight: middleMax }]}>
          <View style={styles.titleRow}>
            <Text accessibilityRole="header" style={[styles.section, { color: colors.text }]}>의견</Text>
            <HelpButton {...GALLERY_DETAIL_HELP} />
          </View>
          <ScrollView testID="gallery-feedbacks" nestedScrollEnabled keyboardShouldPersistTaps="handled" style={styles.grow} contentContainerStyle={styles.stack}>
            {feedbacks.length === 0
              ? <Text style={[styles.metaText, { color: colors.muted }]}>아직 의견이 없습니다.</Text>
              : feedbacks.map((item) => (
                <FeedbackItem
                  key={item.f_id}
                  item={item}
                  detail={detail}
                  signedIn={signedIn}
                  isTop
                  busy={busy}
                  onReport={(it) => askReport({ kind: 'feedback', f_id: it.f_id })}
                  onHide={askHide}
                  onReply={reply}
                />
              ))}
          </ScrollView>
        </Card>

        <View testID="gallery-bottom" onLayout={onBottomLayout}>
          <Card style={styles.tight}>
            <Text accessibilityRole="header" style={[styles.section, { color: colors.text }]}>의견 쓰기</Text>
            {writeArea}
          </Card>
        </View>
      </View>
    )
  }

  return (
    <>
      <Stack.Screen options={{ title: '서비스 상세' }} />
      {/* 키보드가 올라오면 쓰기 폼이 가려지지 않게 한다 (안드로이드는 화면 끝까지 그려서 기본 크기 조절이 안 먹을 수 있다 - 배포 상세와 같은 방식) */}
      <KeyboardAvoidingView testID="keyboard-avoiding" behavior={Platform.OS === 'android' ? 'height' : undefined} style={styles.flex}>
        <FitScreen
          testID="gallery-detail-scroll"
          onAvailableHeight={setAvailable}
          keyboardShouldPersistTaps="handled"
          refreshControl={<RefreshControl refreshing={pulling} onRefresh={onPull} tintColor={colors.accent} colors={[colors.accent]} />}
        >
          {body}
        </FitScreen>
      </KeyboardAvoidingView>
      {target && (
        <ReportModal title={target.kind === 'listing' ? '서비스 신고' : '의견 신고'} busy={busy} error={reportError} onSubmit={sendReport} onClose={closeReport} />
      )}
    </>
  )
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  stack: { gap: spacing.md },
  // 위·아래 고정 카드 - 안쪽 여백과 줄 간격을 줄여 360x740 에서도 한 화면에 맞춘다 (높이 계산은 logic.js 의 middleBoxMax)
  tight: { gap: spacing.sm, padding: spacing.md },
  fill: { flexGrow: 1 },
  self: { alignSelf: 'flex-start' },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  titleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  title: { fontSize: 18, fontWeight: '700', lineHeight: 26 },
  desc: { fontSize: 15, lineHeight: 22 },
  section: { fontSize: 16, fontWeight: '700' },
  meta: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  metaText: { fontSize: 13, lineHeight: 19 },
  // 의견 상자와 그 안의 스크롤은 웹 번들에서 flexBasis: 0 이 필요하고, 네이티브는 위 측정값으로 만든 maxHeight 가 높이를 정한다 (인시던트 상세와 같은 방식)
  middle: { flexGrow: 1, flexShrink: 1, flexBasis: 0, minHeight: MIDDLE_MIN, gap: spacing.sm },
  grow: { flexGrow: 1, flexShrink: 1, flexBasis: 0 },
  spinner: { marginTop: spacing.xl * 2 },
})
