import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, StyleSheet, View } from 'react-native'
import { useRouter } from 'expo-router'
import { Text } from '../components/Text'
import HelpButton from '../components/common/HelpButton'
import PublishForm from '../components/gallery/PublishForm'
import StateBadge from '../components/gallery/StateBadge'
import { Button, Card, Notice } from '../components/ui'
import { useAuth } from '../auth/AuthProvider'
import { confirmAction } from '../confirm'
import { PUBLISH_HELP } from '../helpTopics'
import { spacing, useColors, wrapAnywhere } from '../theme'
import { galleryApi } from './api'
import ScreenshotImage from '../components/gallery/ScreenshotImage'
import { SCREENSHOT_POLL_MS, errorText, feedbackCountText, listingPath, prefillToForm, publishCardState, publishFormChanged, shouldApplyPrefill, shouldPollScreenshot, showLoginButton, unpublishConfirmText, validatePublish } from './logic'

// 배포 상세의 갤러리 공개 카드 - 공개 켜기·수정·끄기. 로그인하지 않았으면 서버를 부르지 않는다
// 카드는 한 줄 요약과 버튼만 두고, 제목·소개 입력은 팝업(PublishForm)으로 연다. 부모가 배포 번호를 key 로 걸어 번호가 바뀌면 새로 만든다
// 내 공개 상태는 열릴 때와 로그인 상태·배포 상태가 바뀔 때 한 번만 받는다 (폴링 없음)
export default function PublishCard({ deploy, onChanged }) {
  const d_id = deploy.d_id
  const colors = useColors()
  const router = useRouter()
  const { config, status } = useAuth()
  const signedIn = status === 'signed_in'
  // 가장 최근 로그인 여부 - 요청이 끝났을 때 이미 로그아웃했으면 다시 받지 않는다
  const signedInRef = useRef(signedIn)
  signedInRef.current = signedIn
  const [mine, setMine] = useState(null)
  const [loadError, setLoadError] = useState('')
  // 팝업이 열려 있는지 - 공개 전에는 켜기 폼, 공개 중에는 수정 폼
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  // 게시 직후 자동 캡처를 기다리며 다시 받은 횟수 - null 이면 기다리지 않는다
  const [pollTries, setPollTries] = useState(null)
  // 폼에 지금 적힌 글과 초안을 이미 받았는지 - 늦게 온 초안이 적던 글을 덮지 않게
  const typed = useRef({ title: '', description: '' })
  typed.current = { title, description }
  const prefilled = useRef(false)
  const alive = useRef(true)
  const sending = useRef(false)
  // 가장 최근에 시작한 읽기 번호 - 늦게 도착한 옛 응답이 새 상태를 덮어쓰지 않게
  const loadSeq = useRef(0)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 내 공개 상태를 받는다 - 늦게 끝난 옛 읽기와 사라진 카드의 응답은 버린다
  const load = useCallback(async () => {
    loadSeq.current += 1
    const seq = loadSeq.current
    try {
      const data = await galleryApi.mine(d_id)
      if (!alive.current || seq !== loadSeq.current) return
      setMine(data)
      setLoadError('')
    } catch (e) {
      if (!alive.current || seq !== loadSeq.current) return
      setLoadError(errorText(e))
    }
  }, [d_id])

  // 로그인했을 때만 받고, 로그인 상태가 바뀌거나 카드가 사라지면 진행 중인 읽기를 버린다
  useEffect(() => {
    setMine(null)
    setLoadError('')
    setOpen(false)
    if (!signedIn) return undefined
    load()
    return () => { loadSeq.current += 1 }
  }, [signedIn, load])

  // 배포 상태가 바뀌면(멈춤·다시 켜기 등) 카드의 상태 배지가 달라지므로 한 번 다시 받는다 - 처음 그릴 때는 위 효과가 이미 받는다
  // 다시 받아도 팝업에 적던 글은 그대로 둔다 (mine 만 바뀐다)
  const lastStatus = useRef(deploy.status)
  useEffect(() => {
    if (lastStatus.current === deploy.status) return
    lastStatus.current = deploy.status
    if (signedIn) load()
  }, [deploy.status, signedIn, load])

  const view = publishCardState({ deployStatus: deploy.status, mine, signedIn })

  // 공개 폼이 처음 열릴 수 있게 되면 README 초안을 받아 채운다 - 받지 못하면 빈 채로 두고 오류도 띄우지 않는다
  useEffect(() => {
    if (!view.canPublish || prefilled.current) return
    prefilled.current = true
    Promise.resolve().then(() => galleryApi.prefill(d_id)).then((draft) => {
      if (!draft || !alive.current || !shouldApplyPrefill(typed.current)) return
      const values = prefillToForm(draft)
      setTitle(values.title)
      setDescription(values.description)
    }).catch(() => {})
  }, [view.canPublish, d_id])

  // 게시 뒤 자동 캡처가 끝났는지 몇 번 다시 받아 본다 (약 30초) - 화면이 오거나 횟수를 넘기면 멈춘다
  useEffect(() => {
    if (pollTries === null || !shouldPollScreenshot(mine, pollTries)) return undefined
    const timer = setTimeout(() => {
      setPollTries((n) => (n === null ? n : n + 1))
      if (signedInRef.current) load()
    }, SCREENSHOT_POLL_MS)
    return () => clearTimeout(timer)
  }, [pollTries, mine, load])
  // 팝업은 지금 상태에서 쓸 수 있을 때만 그린다 (숨김·삭제로 바뀌면 열려 있어도 사라진다)
  const formOpen = open && (view.canPublish || view.canEdit)

  // 수정 시작 - 공개 중인 값을 폼에 채운다
  const startEdit = () => {
    setTitle(mine?.title ?? '')
    setDescription(mine?.description ?? '')
    setError('')
    setNotice('')
    setOpen(true)
  }

  // 켜기 시작 - 적던 글이 있으면 그대로 둔다
  const startPublish = () => {
    setError('')
    setNotice('')
    setOpen(true)
  }

  const closeForm = () => {
    if (sending.current) return
    setOpen(false)
    setError('')
  }

  // 서버를 부르는 일을 한 번에 하나만 - 끝나면 상태를 다시 받는다 (409·404 는 숨김·삭제로 상태가 달라졌을 수 있어 다시 받는다)
  const run = async (action, done) => {
    if (sending.current) return false
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      if (alive.current) done()
      if (signedInRef.current) await load()
      onChanged?.()
      return true
    } catch (e) {
      if (alive.current) setError(errorText(e))
      if ((e?.status === 409 || e?.status === 404) && signedInRef.current) await load()
      return false
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  // 켜기·수정 저장 - 검사에 걸리면 요청 없이 안내한다
  const save = async () => {
    if (sending.current) return
    const problem = validatePublish({ title, description })
    if (problem) {
      setError(problem)
      return
    }
    const wasPublic = mine?.is_public === true
    await run(
      () => galleryApi.publish(d_id, { title: title.trim(), description: description.trim() }),
      () => {
        setOpen(false)
        setTitle('')
        setDescription('')
        setNotice(wasPublic ? '수정했습니다.' : '갤러리에 공개했습니다.')
        if (!wasPublic) setPollTries(0)
      },
    )
  }

  // [공개 끄기] - 의견·신고가 함께 지워진다고 확인한 뒤에만 보낸다
  const askUnpublish = () => {
    if (sending.current) return
    confirmAction({
      title: '갤러리 공개를 끌까요?',
      message: unpublishConfirmText(mine?.feedback_count),
      cancelText: '그대로 두기',
      confirmText: '공개 끄기',
      onConfirm: () => {
        run(() => galleryApi.unpublish(d_id), () => {
          setOpen(false)
          prefilled.current = false
          setNotice('공개를 껐습니다.')
        })
      },
    })
  }

  const head = (
    <View style={styles.head}>
      <Text accessibilityRole="header" style={[styles.heading, { color: colors.text }]}>갤러리 공개</Text>
      <HelpButton {...PUBLISH_HELP} />
    </View>
  )

  let content
  if (status === 'unknown' || (view.mode === 'loading' && !loadError && signedIn)) {
    content = <ActivityIndicator accessibilityLabel="불러오는 중" color={colors.accent} style={styles.spinner} />
  } else if (view.mode === 'login') {
    content = (
      <>
        <Text style={[styles.small, { color: colors.muted }]}>{view.reason}</Text>
        {showLoginButton({ config, status }) && <Button label="로그인" onPress={() => router.push('/login')} />}
      </>
    )
  } else if (view.mode === 'loading') {
    // 내 공개 상태를 받지 못했다 - 켜기 버튼을 보이면 이미 공개 중인 배포를 잘못 다룰 수 있어 다시 받기만 둔다
    content = (
      <>
        <Notice>{loadError}</Notice>
        <Button label="다시 시도" onPress={() => { load() }} style={styles.self} />
      </>
    )
  } else {
    content = (
      <>
        {view.mode === 'cannot' && <Text style={[styles.small, { color: colors.muted }]}>{view.reason}</Text>}
        {view.mode === 'hidden' && <Notice tone="warn">{view.reason}</Notice>}

        {(view.mode === 'published' || view.mode === 'hidden') && mine && (
          <View style={styles.state}>
            <View style={styles.meta}>
              <StateBadge state={mine.state} />
              <Text style={[styles.small, { color: colors.muted }]}>{feedbackCountText(mine.feedback_count)}</Text>
            </View>
            <Text style={[styles.title, wrapAnywhere, { color: colors.text }]}>{mine.title}</Text>
            <Text style={[styles.desc, wrapAnywhere, { color: colors.text }]}>{mine.description}</Text>
            <ScreenshotImage url={mine.screenshot_url} title={mine.title} height={96} />
          </View>
        )}

        {view.mode === 'published' && (
          <View style={styles.actions}>
            <Button label="갤러리에서 보기" onPress={() => router.push(listingPath(mine))} style={styles.action} />
            {view.canEdit && <Button label="수정" onPress={startEdit} disabled={busy} style={styles.action} />}
            {view.canUnpublish && <Button variant="danger" label="공개 끄기" onPress={askUnpublish} disabled={busy} style={styles.action} />}
          </View>
        )}

        {view.canPublish && <Button variant="primary" label="갤러리에 공개" onPress={startPublish} disabled={busy} style={styles.self} />}

        {!!notice && <Notice tone="info">{notice}</Notice>}
        {!!error && !formOpen && <Notice>{error}</Notice>}
      </>
    )
  }

  return (
    <Card testID="publish-card" style={styles.card}>
      {head}
      {content}
      {formOpen && (
        <PublishForm
          editing={view.canEdit}
          title={title}
          description={description}
          busy={busy}
          error={error}
          canSubmit={view.canEdit ? publishFormChanged(mine, { title, description }) : true}
          onTitle={setTitle}
          onDescription={setDescription}
          onSubmit={() => { save() }}
          onClose={closeForm}
        />
      )}
    </Card>
  )
}

const styles = StyleSheet.create({
  card: { gap: spacing.sm, padding: spacing.md },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 44 },
  heading: { fontSize: 16, fontWeight: '700', flexShrink: 1 },
  spinner: { alignSelf: 'flex-start' },
  small: { fontSize: 13, lineHeight: 19 },
  self: { alignSelf: 'flex-start' },
  state: { gap: spacing.xs },
  meta: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  title: { fontSize: 15, fontWeight: '700', lineHeight: 21 },
  desc: { fontSize: 14, lineHeight: 20 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  action: { flexGrow: 1 },
})
